from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from .tests import crear_ot


class OrdenesAdministracionTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = User.objects.create_user("ordenes-admin")
        cls.usuario.groups.add(Group.objects.get_or_create(name="Dueño")[0])
        cls.ot = crear_ot()
        for _ in range(25):
            crear_ot(cliente=cls.ot.cliente, estado="aprobada")

    def setUp(self):
        self.client.force_login(self.usuario)

    def test_presentacion_separada_sin_alterar_inicio(self):
        inicio = self.client.get(reverse("taller:lista"))
        ordenes = self.client.get(reverse("taller:ordenes"))
        self.assertTemplateUsed(inicio, "taller/ot/ot_lista.html")
        self.assertContains(inicio, 'class="panel-indicadores')
        self.assertTemplateUsed(ordenes, "taller/ot/ot_administracion.html")
        self.assertContains(ordenes, 'class="ot-admin-tabla')
        self.assertNotContains(ordenes, 'class="panel-indicadores')
        self.assertNotContains(ordenes, 'class="categorias-maquinas')
        self.assertContains(ordenes, reverse("taller:costos_ot", args=[self.ot.numero + 1]))

    def test_mismos_filtros_y_rentabilidad(self):
        params = {"estado": "recibida", "vista": "rentabilidad", "orden": "antiguas"}
        inicio = self.client.get(reverse("taller:lista"), params)
        ordenes = self.client.get(reverse("taller:ordenes"), params)
        self.assertEqual(list(inicio.context["pagina"]), list(ordenes.context["pagina"]))
        self.assertEqual(ordenes.context["pagina"][0].rentabilidad, inicio.context["pagina"][0].rentabilidad)
        self.assertContains(ordenes, "Costo pendiente")

    def test_paginacion_conserva_filtros(self):
        respuesta = self.client.get(reverse("taller:ordenes"), {"estado": "aprobada", "orden": "antiguas", "p": 1})
        self.assertEqual(respuesta.context["pagina"].paginator.count, 25)
        respuesta = self.client.get(reverse("taller:ordenes"), {"orden": "antiguas", "p": 2})
        self.assertEqual(len(respuesta.context["pagina"]), 1)
        self.assertContains(respuesta, 'href="?orden=antiguas&amp;p=1"')

    def test_requiere_autenticacion(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("taller:ordenes")).status_code, 302)
