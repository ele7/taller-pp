"""Humo de la sección Catálogos: que cada pantalla renderice y use su base propia.

Catálogos no carga el CSS global (estilo.css y compañía) porque las clases .btn
y .menu de FlyonUI chocan con las propias. Estos tests fijan esa separación:
si alguien vuelve a extender taller/base.html desde Catálogos, fallan.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import FallaFrecuente, Marca, PackMantencion, Servicio, TipoLinea


class CatalogosUITest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_superuser(
            username="jefa", password="clave-de-prueba-123"
        )
        cls.marca = Marca.objects.create(nombre="STIHL")
        marca = cls.marca
        Servicio.objects.create(
            nombre="Bujía", codigo="BJ-1", tipo=TipoLinea.REPUESTO, precio_sugerido=4500
        )
        Servicio.objects.create(
            nombre="Mantención", tipo=TipoLinea.MANO_OBRA, precio_sugerido=12000, activo=False
        )
        PackMantencion.objects.create(nombre="Mantención orilladora", marca=marca)
        # La migración 0013 ya siembra fallas ("No enciende" entre otras) y
        # (tipo_maquina, nombre) es único: se usa un nombre que no choque.
        cls.falla = FallaFrecuente.objects.create(nombre="Humo blanco al partir")

    def setUp(self):
        self.client.force_login(self.usuario)

    def test_cada_pantalla_responde_y_extiende_la_base_de_catalogos(self):
        pantallas = [
            ("taller:maestros", ()),
            ("taller:servicios", ()),
            ("taller:marcas", ()),
            ("taller:packs", ()),
            ("taller:fallas_catalogo", ()),
            ("taller:servicio_nuevo", ()),
            ("taller:marca_editar", (self.marca.pk,)),
            ("taller:falla_editar", (self.falla.pk,)),
        ]
        for nombre, args in pantallas:
            with self.subTest(pantalla=nombre):
                respuesta = self.client.get(reverse(nombre, args=args))
                self.assertEqual(respuesta.status_code, 200)
                plantillas = [t.name for t in respuesta.templates]
                self.assertIn("taller/base_catalogos.html", plantillas)
                # El CSS global no debe entrar: ahí viven los .btn que chocan.
                self.assertNotContains(respuesta, "taller/estilo.css")
                self.assertContains(respuesta, "taller/catalogos-ui.css")

    def test_la_tabla_es_navegable_con_teclado_y_tiene_nombre_accesible(self):
        respuesta = self.client.get(reverse("taller:servicios"))
        self.assertContains(respuesta, 'tabindex="0"')
        self.assertContains(respuesta, 'role="region"')
        self.assertContains(respuesta, 'aria-labelledby="titulo-tabla-servicios"')
        self.assertContains(respuesta, 'id="titulo-tabla-servicios"')
        # Las celdas llevan su etiqueta para el modo apilado en celular.
        self.assertContains(respuesta, 'data-etiqueta="Precio sugerido"')

    def test_el_buscador_filtra_y_avisa_cuando_no_hay_resultados(self):
        respuesta = self.client.get(reverse("taller:servicios"), {"q": "bujia-que-no-existe"})
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "No encontramos resultados")

    def test_alta_de_marca_sigue_funcionando_desde_la_pantalla_nueva(self):
        respuesta = self.client.post(reverse("taller:marcas"), {"nombre": "husqvarna"}, follow=True)
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(Marca.objects.filter(nombre="HUSQVARNA").exists())

    def test_clientes_conserva_el_formulario_compartido_original(self):
        """El gemelo de Catálogos no debe arrastrarse a la sección Clientes."""
        respuesta = self.client.get(reverse("taller:cliente_nuevo"))
        plantillas = [t.name for t in respuesta.templates]
        self.assertIn("taller/comunes/form_simple.html", plantillas)
        self.assertNotIn("taller/catalogos/form_simple.html", plantillas)
