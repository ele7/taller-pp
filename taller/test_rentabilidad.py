from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.urls import reverse

from .models import CostoAdicionalOT, ItemOT, LineaOT, PackLinea, PackMantencion
from .rentabilidad import resumen_rentabilidad
from .tests import crear_item, crear_ot


class RentabilidadTest(TestCase):
    def setUp(self):
        self.ot = crear_ot()
        self.item = crear_item(self.ot)

    def linea(self, **datos):
        valores = dict(item=self.item, descripcion="Repuesto", tipo="repuesto", cantidad=1, valor_unitario=10000, costo_unitario=4000)
        valores.update(datos)
        return LineaOT.objects.create(**valores)

    def confirmar(self):
        ItemOT.objects.filter(ot=self.ot).update(costos_confirmados=True)

    def test_descuento_y_costos_adicionales_afectan_utilidad_abono_e_iva_no(self):
        self.linea(cantidad=2, valor_unitario=50000, costo_unitario=15000)
        CostoAdicionalOT.objects.create(item=self.item, descripcion="Consumibles", cantidad=2, costo_unitario=5000)
        self.ot.descuento = 10000
        self.ot.abono = 20000
        self.ot.save()
        self.confirmar()
        r = resumen_rentabilidad(self.ot)
        self.assertEqual((r["venta"], r["costo"], r["utilidad"], r["margen"]), (90000, 40000, 50000, Decimal("55.56")))

    def test_costos_desconocidos_o_no_confirmados_no_producen_utilidad(self):
        linea = self.linea(costo_unitario=None)
        self.confirmar()
        self.assertIsNone(resumen_rentabilidad(self.ot)["utilidad"])
        linea.costo_unitario = 1000
        linea.save()
        self.assertTrue(resumen_rentabilidad(self.ot)["costo_pendiente"])
        self.confirmar()
        self.assertEqual(resumen_rentabilidad(self.ot)["utilidad"], 9000)

    def test_costo_cero_explicito_es_valido(self):
        self.linea(costo_unitario=0)
        self.confirmar()
        r = resumen_rentabilidad(self.ot)
        self.assertEqual((r["costo"], r["utilidad"], r["margen"]), (0, 10000, Decimal("100.00")))

    def test_margen_negativo_y_venta_cero(self):
        linea = self.linea(valor_unitario=1000, costo_unitario=1500)
        self.confirmar()
        r = resumen_rentabilidad(self.ot)
        self.assertEqual((r["utilidad"], r["margen"], r["estado"]), (-500, Decimal("-50.00"), "negativo"))
        linea.valor_unitario = 0
        linea.save()
        self.confirmar()
        r = resumen_rentabilidad(self.ot)
        self.assertEqual(r["utilidad"], -1500)
        self.assertIsNone(r["margen"])

    def test_precios_pendientes_no_producen_utilidad(self):
        self.linea(valor_unitario=None)
        self.confirmar()
        r = resumen_rentabilidad(self.ot)
        self.assertTrue(r["venta_pendiente"])
        self.assertIsNone(r["utilidad"])

    def test_multiples_maquinas_stock_y_encargo_se_suman_una_vez(self):
        self.linea(cantidad=2, procedencia="stock")
        otro = crear_item(self.ot)
        self.linea(item=otro, cantidad=3, costo_unitario=6000, procedencia="encargo")
        self.confirmar()
        r = resumen_rentabilidad(self.ot)
        self.assertEqual((r["venta"], r["costo"]), (50000, 26000))
        ItemOT.objects.filter(pk=otro.pk).update(costos_confirmados=False)
        self.assertTrue(resumen_rentabilidad(self.ot)["costo_pendiente"])

    def test_pack_copia_venta_sin_inventar_costos_y_no_duplica_cargo(self):
        pack = PackMantencion.objects.create(nombre="Mantención")
        PackLinea.objects.create(pack=pack, tipo="repuesto", descripcion="Bujía", valor_unitario=1000)
        PackLinea.objects.create(pack=pack, tipo="mano_obra", descripcion="Servicio", valor_unitario=2000)
        pack.aplicar_a(self.item, cantidad=2)
        r = resumen_rentabilidad(self.ot)
        self.assertEqual(r["venta"], 6000)
        self.assertTrue(r["costo_pendiente"])
        self.item.lineas.filter(tipo="repuesto").update(costo_unitario=300)
        self.item.lineas.filter(tipo="mano_obra").update(costo_unitario=800)
        self.confirmar()
        self.assertEqual(resumen_rentabilidad(self.ot)["costo"], 2200)

    def test_costos_adicionales_pendientes_y_cantidades_fraccionarias(self):
        self.linea(cantidad="0.5", costo_unitario=3)
        costo = CostoAdicionalOT.objects.create(item=self.item, descripcion="Aceite", cantidad="0.5", costo_unitario=None)
        self.confirmar()
        self.assertTrue(resumen_rentabilidad(self.ot)["costo_pendiente"])
        costo.costo_unitario = 3
        costo.save()
        self.confirmar()
        self.assertEqual(resumen_rentabilidad(self.ot)["costo"], 4)

    def test_costos_negativos_se_rechazan_en_base(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.linea(costo_unitario=-1)

    def test_maquina_sin_lineas_no_parece_rentable(self):
        self.confirmar()
        self.assertTrue(resumen_rentabilidad(self.ot)["costo_pendiente"])
        self.assertTrue(resumen_rentabilidad(self.ot)["venta_pendiente"])

    def test_maquina_adicional_sin_valorizar_deja_venta_pendiente(self):
        self.linea()
        crear_item(self.ot)
        self.confirmar()
        self.assertIsNone(resumen_rentabilidad(self.ot)["venta"])


class PantallasCostosTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = User.objects.create_user("costos")
        cls.usuario.groups.add(Group.objects.get_or_create(name="Dueño")[0])

    def setUp(self):
        self.client.force_login(self.usuario)
        self.ot = crear_ot()
        self.item = crear_item(self.ot)
        self.linea = LineaOT.objects.create(item=self.item, tipo="repuesto", descripcion="Bujía", cantidad=2, valor_unitario=10000)
        self.url = reverse("taller:costos_item", args=[self.item.pk])

    def datos(self, **extra):
        datos = {
            "costos-TOTAL_FORMS": "1", "costos-INITIAL_FORMS": "1",
            "costos-0-id": str(self.linea.pk), "costos-0-costo_unitario": "4000.25", "costos-0-referencia_costo": "Compra registrada",
            "adicionales-TOTAL_FORMS": "0", "adicionales-INITIAL_FORMS": "0", "completos": "on",
        }
        datos.update(extra)
        return datos

    def test_guardar_costos_no_cambia_venta_y_confirmacion_se_invalida_al_editar(self):
        venta = self.ot.total
        respuesta = self.client.post(self.url, self.datos())
        self.assertEqual(respuesta.status_code, 302)
        self.linea.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.linea.costo_unitario, Decimal("4000.25"))
        self.assertTrue(self.item.costos_confirmados)
        self.assertEqual(self.ot.total, venta)
        self.assertEqual(self.linea.valor_unitario, 10000)
        self.linea.descripcion = "Bujía revisada"
        self.linea.save()
        self.item.refresh_from_db()
        self.assertFalse(self.item.costos_confirmados)

    def test_no_confirma_costos_vacios_y_no_guarda_datos_parciales(self):
        respuesta = self.client.post(self.url, self.datos(**{"costos-0-costo_unitario": ""}))
        self.assertContains(respuesta, "Completa el costo de todas las líneas")
        self.linea.refresh_from_db()
        self.assertIsNone(self.linea.costo_unitario)

    def test_costos_adicionales_se_guardan_sin_sumarlos_a_la_venta(self):
        datos = self.datos(**{
            "adicionales-TOTAL_FORMS": "1", "adicionales-0-descripcion": "Aceite utilizado",
            "adicionales-0-categoria": "material", "adicionales-0-cantidad": "2",
            "adicionales-0-costo_unitario": "1000", "adicionales-0-procedencia": "stock",
        })
        respuesta = self.client.post(self.url, datos)
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(CostoAdicionalOT.objects.count(), 1)
        self.assertEqual(self.ot.total, 23800)
        r = resumen_rentabilidad(self.ot)
        self.assertEqual(r["venta"], 20000)
        self.assertEqual(r["costo"], 10001)

    def test_numero_de_consultas_no_crece_por_cada_ot(self):
        with CaptureQueriesContext(connection) as una:
            self.client.get("/", {"vista": "rentabilidad"})
        for _ in range(5):
            otra = crear_ot()
            item = crear_item(otra)
            LineaOT.objects.create(item=item, tipo="mano_obra", descripcion="Revisión", valor_unitario=5000)
        with CaptureQueriesContext(connection) as varias:
            self.client.get("/", {"vista": "rentabilidad"})
        self.assertEqual(len(una), len(varias))

    def test_no_permite_cambiar_lineas_de_otra_maquina(self):
        otro = crear_item(self.ot)
        ajena = LineaOT.objects.create(item=otro, tipo="repuesto", descripcion="Filtro", valor_unitario=5000)
        respuesta = self.client.post(self.url, self.datos(**{"costos-0-id": str(ajena.pk)}))
        self.assertEqual(respuesta.status_code, 200)
        ajena.refresh_from_db()
        self.assertIsNone(ajena.costo_unitario)

    def test_vistas_conservan_filtros_y_no_escriben_costos(self):
        respuesta = self.client.get("/", {"vista": "rentabilidad", "q": str(self.ot.numero)})
        self.assertContains(respuesta, "Costo pendiente")
        self.assertContains(respuesta, "vista=operativa")
        self.assertContains(respuesta, "q=" + str(self.ot.numero))
        self.linea.refresh_from_db()
        self.assertIsNone(self.linea.costo_unitario)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_costos_requieren_autenticacion(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
