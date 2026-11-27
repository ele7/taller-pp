import uuid
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.test import TestCase, TransactionTestCase, override_settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse

from .documentos import PDFNoDisponible, emitir_documento, preparar_documento, renderizar_pdf
from .models import DocumentoOT, LineaOT, PackAplicado, PackLinea, PackMantencion, TipoDocumento
from .tests import crear_item, crear_ot


TALLER_PRUEBA = {"nombre": "Taller de prueba", "rut": "12345678-5", "direccion": "Dirección de prueba", "telefono": "912345678", "correo": ""}


@override_settings(TALLER=TALLER_PRUEBA)
class DocumentosTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = User.objects.create_user("documentos")
        cls.ot = crear_ot()
        cls.item = crear_item(cls.ot)
        cls.otro_item = crear_item(cls.ot)
        cls.pack = PackMantencion.objects.create(nombre="Mantención de prueba", codigo="PACK-01")
        PackLinea.objects.create(pack=cls.pack, tipo="repuesto", codigo="BUJ-01", descripcion="Bujía", cantidad=1, valor_unitario=5000, procedencia="encargo")
        PackLinea.objects.create(pack=cls.pack, tipo="mano_obra", codigo="MO-01", descripcion="Mantención", cantidad=1, valor_unitario=12000)
        cls.pack.aplicar_a(cls.item, cantidad=2)
        cls.linea = LineaOT.objects.create(item=cls.otro_item, tipo="repuesto", descripcion="Filtro", cantidad=1, valor_unitario=1000, procedencia="stock")
        cls.ot.descuento = 1000
        cls.ot.abono = 10000
        cls.ot.observaciones = "Revisar el arranque.\nAvisar antes del retiro."
        cls.ot.save()

    def setUp(self):
        self.client.force_login(self.usuario)

    def emitir(self, tipo="presupuesto", codigo=None):
        return emitir_documento(self.ot.pk, tipo, codigo or uuid.uuid4())

    def test_pack_multiplica_componentes_y_conserva_identidad_y_procedencia(self):
        aplicado = self.item.packs_aplicados.get()
        self.assertEqual(aplicado.cantidad, Decimal("2"))
        self.assertEqual(aplicado.subtotal, 34000)
        self.assertEqual(list(aplicado.lineas.values_list("cantidad", flat=True)), [2, 2])
        self.assertEqual(aplicado.lineas.get(tipo="repuesto").procedencia, "encargo")
        self.pack.nombre = "Nombre nuevo del catálogo"
        self.pack.save()
        self.pack.lineas.update(valor_unitario=99999)
        aplicado.refresh_from_db()
        self.assertEqual(aplicado.nombre, "Mantención de prueba")
        self.assertEqual(aplicado.subtotal, 34000)

    def test_previa_agrupa_por_maquina_separa_mano_de_obra_y_no_duplica_pack(self):
        datos = preparar_documento(self.ot, "presupuesto")
        self.assertEqual(datos["errores"], [])
        self.assertEqual(len(datos["maquinas"]), 2)
        self.assertEqual(datos["maquinas"][0]["subtotal"], 34000)
        self.assertEqual(datos["totales"]["subtotal"], 35000)
        self.assertEqual(datos["totales"]["total"], 40460)
        self.assertEqual(datos["totales"]["saldo"], 30460)
        self.assertEqual(datos["maquinas"][0]["bloques"][0]["lineas"][0]["codigo"], "BUJ-01")

    def test_pdf_real_y_version_emitida_no_cambian_al_editar_catalogo_cliente_ot(self):
        doc = self.emitir()
        original = bytes(doc.pdf)
        self.assertTrue(original.startswith(b"%PDF-"))
        self.assertGreater(len(original), 1000)
        cliente = self.ot.cliente
        cliente.nombre = "Nombre actualizado"
        cliente.save()
        self.linea.valor_unitario = 2000
        self.linea.save()
        siguiente = self.emitir()
        doc.refresh_from_db()
        self.assertEqual(bytes(doc.pdf), original)
        self.assertEqual(doc.datos["totales"]["total"], 40460)
        self.assertNotEqual(doc.datos["cliente"]["nombre"], siguiente.datos["cliente"]["nombre"])
        self.assertEqual(siguiente.version, 2)
        with self.assertRaises(ValidationError):
            doc.save()
        with self.assertRaises(ProtectedError):
            self.ot.delete()

    def test_emision_repetida_con_mismo_codigo_no_duplica_documento(self):
        codigo = uuid.uuid4()
        primero = self.emitir(codigo=codigo)
        segundo = self.emitir(codigo=codigo)
        self.assertEqual(primero.pk, segundo.pk)
        self.assertEqual(DocumentoOT.objects.count(), 1)

    def test_fallo_del_generador_no_deja_documento_ni_cambia_ot(self):
        antes = self.ot.estado
        with patch("taller.documentos.renderizar_pdf", side_effect=PDFNoDisponible("Sin motor")):
            with self.assertRaises(PDFNoDisponible):
                self.emitir()
        self.assertFalse(DocumentoOT.objects.exists())
        self.ot.refresh_from_db()
        self.assertEqual(self.ot.estado, antes)

    def test_linea_sin_precio_bloquea_emision_y_previa_permanece_disponible(self):
        self.linea.valor_unitario = None
        self.linea.save()
        with self.assertRaises(ValidationError):
            self.emitir()
        self.assertFalse(DocumentoOT.objects.exists())
        respuesta = self.client.get(reverse("taller:documento_previa", args=[self.ot.numero]))
        self.assertContains(respuesta, "precio por definir")
        self.assertContains(respuesta, "disabled")

    @override_settings(TALLER={})
    def test_sin_datos_del_taller_no_inventa_datos_ni_emite(self):
        with self.assertRaises(ValidationError):
            self.emitir()

    def test_maquina_sin_lineas_bloquea_emision(self):
        crear_item(self.ot)
        with self.assertRaises(ValidationError):
            self.emitir()

    def test_pack_incompatible_o_vacio_no_deja_componentes_parciales(self):
        pack = PackMantencion.objects.create(nombre="Vacío")
        antes = PackAplicado.objects.count()
        with self.assertRaises(ValidationError):
            pack.aplicar_a(self.item)
        with self.assertRaises(ValidationError):
            self.pack.aplicar_a(self.item, cantidad=0)
        self.assertEqual(PackAplicado.objects.count(), antes)

    def test_componente_invalido_revierte_aplicacion_completa(self):
        self.pack.lineas.filter(codigo="BUJ-01").update(cantidad=2)
        antes = PackAplicado.objects.count()
        cantidad_lineas = LineaOT.objects.count()
        # La cantidad final excedería los 8 dígitos admitidos por LineaOT.
        with self.assertRaises(ValidationError):
            self.pack.aplicar_a(self.item, cantidad="999999.99")
        self.assertEqual(PackAplicado.objects.count(), antes)
        self.assertEqual(LineaOT.objects.count(), cantidad_lineas)

    def test_eliminar_maestro_no_elimina_el_pack_aplicado(self):
        self.pack.delete()
        aplicado = self.item.packs_aplicados.get()
        self.assertIsNone(aplicado.pack_id)
        self.assertEqual(aplicado.subtotal, 34000)

    def test_comprobante_tiene_version_propia_y_no_hace_movimientos(self):
        antes = list(LineaOT.objects.values())
        doc = self.emitir(tipo=TipoDocumento.COMPROBANTE)
        self.assertEqual(doc.version, 1)
        self.assertEqual(doc.datos["tipo"], "comprobante")
        self.assertEqual(list(LineaOT.objects.values()), antes)
        self.ot.refresh_from_db()
        self.assertEqual(self.ot.estado, "recibida")

    def test_descarga_original_y_vista_previa_solo_para_usuario_autenticado(self):
        doc = self.emitir()
        url = reverse("taller:documento_pdf", args=[doc.codigo])
        respuesta = self.client.get(url + "?descargar=1")
        self.assertEqual(respuesta.content, bytes(doc.pdf))
        self.assertIn("attachment", respuesta["Content-Disposition"])
        self.assertEqual(respuesta["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(respuesta["Cache-Control"], "private, no-store")
        self.client.logout()
        for ruta in (url, reverse("taller:documento", args=[doc.codigo]), reverse("taller:documento_previa", args=[self.ot.numero])):
            self.assertEqual(self.client.get(ruta).status_code, 302)

    def test_get_previa_no_emite_y_post_guarda_version(self):
        url = reverse("taller:documento_previa", args=[self.ot.numero])
        respuesta = self.client.get(url)
        self.assertContains(respuesta, "Vista previa del documento")
        self.assertFalse(DocumentoOT.objects.exists())
        respuesta = self.client.post(url, {"tipo": "presupuesto", "codigo": str(uuid.uuid4())})
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(DocumentoOT.objects.count(), 1)

    def test_token_no_permite_reutilizar_documento_de_otra_ot(self):
        doc = self.emitir()
        otra = crear_ot()
        with self.assertRaises(ValidationError):
            emitir_documento(otra.pk, "presupuesto", doc.codigo)


class MigracionDocumentosTest(TransactionTestCase):
    def test_migracion_aditiva_conserva_lineas_y_datos_anteriores(self):
        anterior = [("taller", "0003_remove_ot_cargo_presupuesto_and_more")]
        nueva = [("taller", "0005_costoadicionalot_itemot_costos_confirmados_and_more")]
        executor = MigrationExecutor(connection)
        executor.migrate(anterior)
        try:
            apps = executor.loader.project_state(anterior).apps
            cliente = apps.get_model("taller", "Cliente").objects.create(nombre="Cliente histórico")
            maquina = apps.get_model("taller", "Maquina").objects.create(cliente=cliente, tipo="motosierra")
            ot = apps.get_model("taller", "OT").objects.create(numero=764, cliente=cliente, fecha_recepcion="2026-11-12")
            item = apps.get_model("taller", "ItemOT").objects.create(ot=ot, maquina=maquina)
            linea = apps.get_model("taller", "LineaOT").objects.create(item=item, tipo="repuesto", descripcion="Repuesto histórico", cantidad=2, valor_unitario=1500)
            previo = apps.get_model("taller", "LineaOT").objects.values().get(pk=linea.pk)
        finally:
            MigrationExecutor(connection).migrate(nueva)
        actual = LineaOT.objects.values().get(pk=linea.pk)
        self.assertEqual({campo: actual[campo] for campo in previo}, previo)
        self.assertIsNone(actual["pack_aplicado_id"])
        self.assertEqual(actual["procedencia"], "")
        self.assertIsNone(actual["costo_unitario"])
        self.assertEqual(DocumentoOT.objects.count(), 0)
