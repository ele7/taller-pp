from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from taller import facturacion
from taller.models import (Cliente, DocumentoTributario, EstadoDTE, EstadoOT, LineaOT, OT,
                           TipoDTE, TipoLinea)
from taller.tests import crear_item


class FacturacionTests(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_superuser("adm", "a@a.cl", "x")
        self.empresa = Cliente.objects.create(nombre="Forestal Sur", rut="76.086.428-5", giro="Forestal",
                                              direccion="Camino 1", comuna="Osorno")
        self.persona = Cliente.objects.create(nombre="Juan Pérez")

    def _ot(self, cliente, valores=(10000,), estado=EstadoOT.ENTREGADA, descuento=0):
        ot = OT.objects.create(cliente=cliente, fecha_recepcion=timezone.localdate(), estado=estado,
                               descuento=descuento)
        item = crear_item(ot)
        for valor in valores:
            LineaOT.objects.create(item=item, tipo=TipoLinea.REPUESTO, descripcion="Bujía", valor_unitario=valor)
        return ot

    def test_por_facturar_agrupa_por_cliente_y_solo_entregadas(self):
        self._ot(self.empresa)
        self._ot(self.empresa)
        self._ot(self.persona)
        self._ot(self.persona, estado=EstadoOT.LISTA)
        grupos = {g["cliente"].nombre: g for g in facturacion.por_facturar()}
        self.assertEqual(len(grupos["Forestal Sur"]["ots"]), 2)
        self.assertEqual(len(grupos["Juan Pérez"]["ots"]), 1)
        self.assertEqual(grupos["Forestal Sur"]["neto"], 20000)

    def test_borrador_junta_ots_y_calcula_iva_sobre_el_neto_total(self):
        a = self._ot(self.empresa, valores=(10001,))
        b = self._ot(self.empresa, valores=(10001, 5000), descuento=1000)
        doc = facturacion.crear_borrador([a.numero, b.numero], self.usuario)
        self.assertEqual(doc.tipo, TipoDTE.FACTURA)
        self.assertEqual(len(doc.detalle), 3)
        self.assertEqual((doc.descuento, doc.neto), (1000, 24002))
        self.assertEqual(doc.iva, 4560)  # 24002 * 0,19 = 4560,38
        self.assertEqual(doc.total, 28562)
        self.assertEqual(set(doc.ots.values_list("numero", flat=True)), {a.numero, b.numero})

    def test_persona_sin_giro_recibe_boleta(self):
        doc = facturacion.crear_borrador([self._ot(self.persona).numero], self.usuario)
        self.assertEqual(doc.tipo, TipoDTE.BOLETA)
        self.assertEqual(doc.faltantes_receptor(), [])

    def test_rechaza_clientes_distintos_pendientes_y_repetidas(self):
        with self.assertRaises(ValidationError):
            facturacion.crear_borrador([self._ot(self.empresa).numero, self._ot(self.persona).numero], self.usuario)
        pendiente = self._ot(self.empresa)
        LineaOT.objects.create(item=pendiente.items.get(), tipo=TipoLinea.MANO_OBRA, descripcion="Revisión")
        with self.assertRaises(ValidationError):
            facturacion.crear_borrador([pendiente.numero], self.usuario)
        ot = self._ot(self.empresa)
        facturacion.crear_borrador([ot.numero], self.usuario)
        with self.assertRaises(ValidationError):
            facturacion.crear_borrador([ot.numero], self.usuario)

    def test_registrar_manual_factura_las_ots_y_folio_unico(self):
        ot = self._ot(self.empresa)
        doc = facturacion.crear_borrador([ot.numero], self.usuario)
        facturacion.registrar_manual(doc, 120, timezone.localdate(), self.usuario)
        ot.refresh_from_db()
        self.assertEqual((doc.estado, ot.estado), (EstadoDTE.REGISTRADO, EstadoOT.FACTURADA))
        self.assertEqual(ot.eventos_estado.last().usuario, self.usuario)
        otro = facturacion.crear_borrador([self._ot(self.empresa).numero], self.usuario)
        with self.assertRaises(ValidationError):
            facturacion.registrar_manual(otro, 120, timezone.localdate(), self.usuario)

    def test_factura_sin_giro_no_se_registra(self):
        doc = facturacion.crear_borrador([self._ot(self.empresa).numero], self.usuario)
        DocumentoTributario.objects.filter(pk=doc.pk).update(receptor_giro="")
        doc.refresh_from_db()
        with self.assertRaises(ValidationError):
            facturacion.registrar_manual(doc, 1, timezone.localdate(), self.usuario)

    def test_flujo_por_pantallas(self):
        self.client.force_login(self.usuario)
        ot = self._ot(self.persona)
        self.assertContains(self.client.get(reverse("taller:facturacion")), f"OT {ot.numero}")
        r = self.client.post(reverse("taller:facturacion_preparar"), {"ot": [ot.numero]})
        doc = DocumentoTributario.objects.get()
        self.assertRedirects(r, reverse("taller:documento_tributario", args=[doc.pk]))
        self.assertContains(self.client.get(r["Location"]), "Registrar folio")
        self.client.post(r["Location"], {"accion": "registrar", "folio": "55",
                                         "fecha_emision": timezone.localdate().isoformat()})
        ot.refresh_from_db()
        self.assertEqual(ot.estado, EstadoOT.FACTURADA)
        self.assertContains(self.client.get(ot.get_absolute_url()), "Boleta electrónica N° 55")

    def test_descartar_borrador_devuelve_ots(self):
        self.client.force_login(self.usuario)
        ot = self._ot(self.persona)
        doc = facturacion.crear_borrador([ot.numero], self.usuario)
        self.client.post(reverse("taller:documento_tributario", args=[doc.pk]), {"accion": "descartar"})
        self.assertFalse(DocumentoTributario.objects.exists())
        self.assertIsNone(facturacion.por_facturar()[0]["ots"][0].borrador)

    def test_ot_recibida_no_muestra_facturacion(self):
        self.client.force_login(self.usuario)
        ot = self._ot(self.persona, estado=EstadoOT.RECIBIDA)
        self.assertNotContains(self.client.get(ot.get_absolute_url()), 'id="facturacion"')
