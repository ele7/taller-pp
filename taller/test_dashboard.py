from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from taller.dashboard import calcular, clp, corto
from taller.models import Cliente, EstadoOT, EventoEstado, ItemOT, LineaOT, OT, TipoLinea
from taller.tests import crear_item

URL = "/rentabilidad/"


class DashboardRentabilidadTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser("admin_test", "a@a.cl", "x")
        self.operador = User.objects.create_user("operador_test", "o@o.cl", "x")

    def test_calcula_sin_datos(self):
        ctx = calcular()
        self.assertEqual(ctx["kpis"]["n"], 0)
        self.assertFalse(ctx["suficientes"])

    def test_superusuario_ve_dashboard(self):
        self.client.force_login(self.admin)
        for periodo in ("mes", "anterior", "anio", "basura"):
            r = self.client.get(URL, {"periodo": periodo})
            self.assertEqual(r.status_code, 200, periodo)

    def test_grupo_dueno_ve_dashboard(self):
        self.operador.groups.add(Group.objects.get_or_create(name="Dueño")[0])
        self.assertRedirects(self.client.post(reverse("login"), {
            "username": self.operador.username, "password": "x", "next": URL,
        }), URL)
        self.assertEqual(self.client.get(URL).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)

    def test_operador_sin_grupo_no_ve_costos(self):
        self.client.force_login(self.operador)
        self.assertEqual(self.client.get(URL).status_code, 403)
        ot = OT.objects.create(cliente=Cliente.objects.create(nombre="Prueba"), fecha_recepcion=timezone.localdate())
        item = crear_item(ot)
        self.assertEqual(self.client.get("/", {"vista": "rentabilidad"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("taller:costos_item", args=[item.pk])).status_code, 403)

    def test_una_transicion_registra_actor_y_una_sola_vez(self):
        self.client.force_login(self.operador)
        ot = OT.objects.create(cliente=Cliente.objects.create(nombre="Prueba"), fecha_recepcion=timezone.localdate())
        url = reverse("taller:ot_estado", args=[ot.numero])
        respuesta = self.client.post(url, {"estado": EstadoOT.PRESUPUESTADA})
        self.assertEqual(respuesta["Location"], ot.get_absolute_url() + "#trabajos")
        item = crear_item(ot)
        LineaOT.objects.create(item=item, tipo=TipoLinea.REPUESTO, descripcion="Repuesto", valor_unitario=1000)
        for _ in range(2):
            self.client.post(url, {"estado": EstadoOT.PRESUPUESTADA})
        evento = ot.eventos_estado.get(estado_nuevo=EstadoOT.PRESUPUESTADA)
        self.assertEqual((evento.estado_anterior, evento.usuario), (EstadoOT.RECIBIDA, self.operador))

    def test_rentabilidad_excluye_costo_pendiente_del_margen_y_fecha_desconocida(self):
        hoy = timezone.localdate()
        cliente = Cliente.objects.create(nombre="Prueba")
        for confirmado in (True, False, True):
            ot = OT.objects.create(cliente=cliente, fecha_recepcion=hoy, estado=EstadoOT.ENTREGADA)
            item = crear_item(ot)
            LineaOT.objects.create(item=item, tipo=TipoLinea.REPUESTO, descripcion="Repuesto",
                                   valor_unitario=10000, costo_unitario=4000)
            ItemOT.objects.filter(pk=item.pk).update(costos_confirmados=confirmado)
        EventoEstado.objects.filter(ot=ot).delete()
        data = calcular(hoy=hoy)
        self.assertEqual(data["kpis"]["venta"], "$20.000")
        self.assertEqual(data["kpis"]["margen"], "$6.000")
        self.assertEqual(data["kpis"]["margen_pct"], 60)
        self.assertEqual(data["entregadas_sin_fecha"], 1)
        self.client.force_login(self.admin)
        respuesta = self.client.get(URL)
        self.assertContains(respuesta, "Últimas órdenes de trabajo")
        self.assertContains(respuesta, ot.get_absolute_url())

    def test_anonimo_va_al_login(self):
        self.assertEqual(self.client.get(URL).status_code, 302)

    def test_formatos(self):
        self.assertEqual(clp(1234567), "$1.234.567")
        self.assertEqual(corto(1_200_000), "$1,2M")
        self.assertEqual(corto(810_000), "$810k")


class DashboardCuadreTests(TestCase):
    """Cuadre de la venta, OT facturadas y márgenes negativos."""

    def setUp(self):
        self.hoy = timezone.localdate()
        self.cliente = Cliente.objects.create(nombre="Prueba")

    def _ot(self, venta, costo, confirmado=True, estado=EstadoOT.ENTREGADA):
        ot = OT.objects.create(cliente=self.cliente, fecha_recepcion=self.hoy, estado=EstadoOT.ENTREGADA)
        item = crear_item(ot)
        LineaOT.objects.create(item=item, tipo=TipoLinea.REPUESTO, descripcion="Repuesto",
                               valor_unitario=venta, costo_unitario=costo)
        ItemOT.objects.filter(pk=item.pk).update(costos_confirmados=confirmado)
        if estado != EstadoOT.ENTREGADA:
            ot.estado = estado
            ot.save()
        return ot

    def test_ot_facturada_sigue_contando_como_venta(self):
        self._ot(10000, 4000)
        self._ot(5000, 1000, estado=EstadoOT.FACTURADA)
        data = calcular(hoy=self.hoy)
        self.assertEqual(data["kpis"]["venta"], "$15.000")
        self.assertEqual(data["kpis"]["n"], 2)

    def test_grafico_del_mes_cuadra_con_venta_del_periodo(self):
        self._ot(10000, 4000)
        self._ot(8000, 2000, confirmado=False)
        data = calcular(hoy=self.hoy)
        mes = data["meses"][-1]
        self.assertEqual(clp(mes["venta"]), data["kpis"]["venta"])
        self.assertEqual(mes["costo"], 4000)
        self.assertEqual(mes["sin_costo"], 1)
        self.assertEqual(data["kpis"]["n_sin_costo"], 1)

    def test_margen_negativo_por_tipo_se_marca(self):
        for _ in range(5):
            self._ot(1000, 1240)
        tipo = calcular(hoy=self.hoy)["tipos"][0]
        self.assertEqual(tipo["pct"], -24)
        self.assertTrue(tipo["negativo"])
        self.assertEqual(tipo["ancho"], 100)

    def test_pagina_sin_selector_de_fuente_ni_pestanas(self):
        User = get_user_model()
        self.client.force_login(User.objects.create_superuser("adm", "a@a.cl", "x"))
        r = self.client.get(URL)
        self.assertNotContains(r, "rd-selector-fuente")
        self.assertNotContains(r, "pestanas.js")
        self.assertContains(r, "Por cobrar al retiro")
