from django.contrib.auth.models import Group, User
from django.test import TestCase

from .models import ItemOT, Maquina, Marca
from .tests import crear_ot


class PanelFiltrosMaquinasTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = User.objects.create_user("panel-maquinas")
        cls.usuario.groups.add(Group.objects.get_or_create(name="Dueño")[0])
        cls.primera = crear_ot()
        cls.segunda = crear_ot(cliente=cls.primera.cliente, estado="aprobada")
        marca = Marca.objects.create(nombre="HUSQVARNA")
        for tipo in ("motosierra", "motosierra", "tractor"):
            maquina = Maquina.objects.create(cliente=cls.primera.cliente, tipo=tipo, marca=marca, modelo="MODELO-120")
            ItemOT.objects.create(ot=cls.primera, maquina=maquina)
        maquina = Maquina.objects.create(cliente=cls.primera.cliente, tipo="orilladora", modelo="FS 250")
        ItemOT.objects.create(ot=cls.segunda, maquina=maquina)

    def setUp(self):
        self.client.force_login(self.usuario)

    def test_categorias_cuentan_ordenes_sin_duplicar_maquinas(self):
        respuesta = self.client.get("/")
        cantidades = {c["valor"]: c["cantidad"] for c in respuesta.context["categorias"]}
        self.assertEqual((cantidades[""], cantidades["motosierra"], cantidades["tractor"], cantidades["orilladora"]), (2, 1, 1, 1))

    def test_filtro_maquina_estado_y_busqueda_se_combinan(self):
        respuesta = self.client.get("/", {"maquina": "motosierra", "estado": "recibida", "q": "HUSQVARNA"})
        self.assertEqual(list(respuesta.context["pagina"]), [self.primera])
        cantidades = {c["valor"]: c["cantidad"] for c in respuesta.context["categorias"]}
        self.assertEqual(cantidades["tractor"], 1)
        self.assertEqual(cantidades["orilladora"], 0)

    def test_buscador_acepta_modelo_y_orden_ascendente(self):
        respuesta = self.client.get("/", {"q": "MODELO-120"})
        self.assertEqual(list(respuesta.context["pagina"]), [self.primera])
        respuesta = self.client.get("/", {"orden": "antiguas"})
        self.assertEqual(list(respuesta.context["pagina"]), [self.primera, self.segunda])

    def test_categoria_invalida_muestra_error_y_selector_conserva_filtros(self):
        respuesta = self.client.get("/", {"maquina": "inexistente"})
        self.assertFalse(respuesta.context["filtros_validos"])
        respuesta = self.client.get("/", {"maquina": "tractor", "orden": "antiguas", "vista": "rentabilidad"})
        self.assertIn("maquina=tractor", respuesta.context["enlaces_vistas"]["operativa"])
        self.assertIn("orden=antiguas", respuesta.context["enlaces_vistas"]["operativa"])
