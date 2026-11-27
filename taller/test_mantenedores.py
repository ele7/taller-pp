"""Mantenedor de clientes/máquinas y los maestros (marcas, servicios, packs)."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import (
    Cliente,
    EstadoOT,
    Maquina,
    Marca,
    PackLinea,
    PackMantencion,
    Servicio,
    TipoLinea,
    TipoMaquina,
)
from .tests import crear_item, crear_ot


class MantenedorClientesTest(TestCase):
    def setUp(self):
        User.objects.create_user("tecnico", password="clave-de-prueba-123")
        self.client.login(username="tecnico", password="clave-de-prueba-123")

    def test_crear_cliente_normaliza_el_rut(self):
        respuesta = self.client.post(
            reverse("taller:cliente_nuevo"),
            {
                "nombre": "Ana Soto",
                "rut": "12.345.678-5",
                "telefono": "912345678",
                "correo": "",
                "direccion": "",
                "comuna": "Villa Alemana",
            },
        )
        cliente = Cliente.objects.get()
        self.assertRedirects(respuesta, reverse("taller:cliente", args=[cliente.pk]))
        self.assertEqual(cliente.rut, "12345678-5")

    def test_no_permite_dos_clientes_con_el_mismo_rut(self):
        Cliente.objects.create(nombre="Ana", rut="12345678-5")
        respuesta = self.client.post(
            reverse("taller:cliente_nuevo"),
            {
                "nombre": "Ana 2",
                "rut": "12345678-5",
                "telefono": "",
                "correo": "",
                "direccion": "",
                "comuna": "",
            },
        )
        self.assertContains(respuesta, "ya está registrado")
        self.assertEqual(Cliente.objects.count(), 1)

    def test_editar_cliente(self):
        cliente = Cliente.objects.create(nombre="Ana")
        self.client.post(
            reverse("taller:cliente_editar", args=[cliente.pk]),
            {
                "nombre": "Ana Soto",
                "rut": "",
                "telefono": "988887777",
                "correo": "",
                "direccion": "",
                "comuna": "",
            },
        )
        cliente.refresh_from_db()
        self.assertEqual(cliente.nombre, "Ana Soto")
        self.assertEqual(cliente.telefono, "988887777")

    def test_eliminar_cliente_sin_movimientos(self):
        cliente = Cliente.objects.create(nombre="Ana")
        respuesta = self.client.post(reverse("taller:cliente_eliminar", args=[cliente.pk]))
        self.assertRedirects(respuesta, reverse("taller:clientes"))
        self.assertFalse(Cliente.objects.exists())

    def test_no_elimina_un_cliente_con_ot(self):
        ot = crear_ot()
        crear_item(ot)
        respuesta = self.client.post(
            reverse("taller:cliente_eliminar", args=[ot.cliente.pk]), follow=True
        )
        self.assertContains(respuesta, "No se puede borrar")
        self.assertTrue(Cliente.objects.filter(pk=ot.cliente.pk).exists())

    def test_agregar_maquina_con_marca_nueva(self):
        cliente = Cliente.objects.create(nombre="Ana")
        self.client.post(
            reverse("taller:maquina_nueva", args=[cliente.pk]),
            {
                "tipo": TipoMaquina.MOTOSIERRA,
                "marca": "",
                "marca_nueva": "husqvarna",
                "modelo": "MS 250",
                "n_serie": "",
                "notas": "",
            },
        )
        maquina = Maquina.objects.get()
        self.assertEqual(maquina.cliente, cliente)
        self.assertEqual(maquina.marca.nombre, "HUSQVARNA")

    def test_buscador_de_clientes(self):
        Cliente.objects.create(nombre="Ana Soto", comuna="Quilpué")
        Cliente.objects.create(nombre="Pedro Díaz", comuna="Limache")
        respuesta = self.client.get(reverse("taller:clientes"), {"q": "quilpué"})
        self.assertContains(respuesta, "Ana Soto")
        self.assertNotContains(respuesta, "Pedro Díaz")

    def test_ficha_del_cliente_muestra_sus_maquinas_y_ots(self):
        ot = crear_ot()
        crear_item(ot)
        respuesta = self.client.get(reverse("taller:cliente", args=[ot.cliente.pk]))
        self.assertContains(respuesta, "OT 764")
        self.assertContains(respuesta, "Orilladora")

    def test_clientes_con_actividad_aparecen_primero(self):
        Cliente.objects.create(nombre="A sin órdenes")
        ot = crear_ot()
        respuesta = self.client.get(reverse("taller:clientes"))
        self.assertEqual(respuesta.context["pagina"][0].pk, ot.cliente_id)

    def test_busqueda_parcial_combina_correo_actividad_y_equipos(self):
        ot = crear_ot(estado=EstadoOT.RECIBIDA)
        crear_item(ot)
        Cliente.objects.filter(pk=ot.cliente_id).update(correo="taller@example.org", comuna="Limache")
        Cliente.objects.create(nombre="Sin actividad", correo="otro@example.org", comuna="Limache")
        respuesta = self.client.get(
            reverse("taller:clientes"),
            {"q": "example.org", "comuna": "Limache", "actividad": "activos", "equipos": "con"},
            headers={"X-Taller-Partial": "clientes"},
        )
        self.assertTemplateUsed(respuesta, "taller/parciales/_clientes_resultados.html")
        self.assertEqual([fila.pk for fila in respuesta.context["pagina"]], [ot.cliente_id])
        self.assertIn("X-Taller-Partial", respuesta["Vary"])

    def test_exportar_seleccion_respeta_filtros_y_escapa_formulas(self):
        incluido = Cliente.objects.create(nombre="=1+1", comuna="Limache")
        excluido = Cliente.objects.create(nombre="Cliente de otra comuna", comuna="Olmue")
        respuesta = self.client.post(
            reverse("taller:clientes") + "?comuna=Limache",
            {"cliente": [incluido.pk, excluido.pk]},
        )
        self.assertContains(respuesta, "'=1+1;")
        self.assertNotContains(respuesta, excluido.nombre)


class FusionClientesTest(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("admin-fusion"))
        self.url = reverse("admin:taller_cliente_changelist")

    def test_fusion_requiere_confirmacion_y_conserva_maquina_y_orden(self):
        ot = crear_ot()
        item = crear_item(ot)
        destino = Cliente.objects.create(nombre="Ficha conservada")
        datos = {"action": "fusionar_clientes", "_selected_action": [ot.cliente_id, destino.pk]}
        self.assertContains(self.client.post(self.url, {**datos, "index": "0"}), "Confirmar fusión")
        self.assertEqual(Cliente.objects.count(), 2)
        self.client.post(self.url, {**datos, "confirmar_fusion": "1", "destino": destino.pk})
        self.assertEqual(Cliente.objects.count(), 1)
        ot.refresh_from_db()
        self.assertEqual(ot.cliente_id, destino.pk)
        self.assertEqual(Maquina.objects.get(pk=item.maquina_id).cliente_id, destino.pk)

    def test_fusion_rechaza_dos_rut_distintos(self):
        uno = Cliente.objects.create(nombre="Primero", rut="12345678-5")
        dos = Cliente.objects.create(nombre="Segundo", rut="94281000-8")
        self.client.post(self.url, {
            "action": "fusionar_clientes", "_selected_action": [uno.pk, dos.pk],
            "confirmar_fusion": "1", "destino": uno.pk,
        })
        self.assertEqual(Cliente.objects.count(), 2)


class MaestrosTest(TestCase):
    def setUp(self):
        User.objects.create_user("tecnico", password="clave-de-prueba-123")
        self.client.login(username="tecnico", password="clave-de-prueba-123")

    def test_portada_de_maestros(self):
        self.assertContains(self.client.get(reverse("taller:maestros")), "Packs de mantención")

    def test_catalogo_busca_sku_y_conserva_filtros_al_paginar(self):
        for indice in range(26):
            Servicio.objects.create(
                nombre=f"Filtro {indice:02}", codigo=f"GM532 {indice:02}",
                tipo=TipoLinea.REPUESTO,
            )
        Servicio.objects.create(nombre="Mano de obra", codigo="GM532", tipo=TipoLinea.MANO_OBRA)
        url = reverse("taller:servicios")
        respuesta = self.client.get(url, {"tipo": "repuesto", "q": "GM532"})
        self.assertContains(respuesta, "26 resultados")
        self.assertContains(respuesta, "tipo=repuesto&amp;q=GM532&amp;page=2")
        self.assertNotContains(respuesta, "Filtro 25")
        respuesta = self.client.get(url, {"tipo": "repuesto", "q": "GM532", "page": 2})
        self.assertContains(respuesta, "Filtro 25")
        self.assertContains(respuesta, "GM532 25")
        self.assertNotContains(respuesta, "Filtro 24")

    def test_agregar_marca_en_mayusculas(self):
        self.client.post(reverse("taller:marcas"), {"nombre": "  shindaiwa "})
        self.assertEqual(Marca.objects.get().nombre, "SHINDAIWA")

    def test_marca_repetida_avisa(self):
        Marca.objects.create(nombre="STIHL")
        respuesta = self.client.post(reverse("taller:marcas"), {"nombre": "stihl"})
        self.assertContains(respuesta, "ya está en el catálogo")
        self.assertEqual(Marca.objects.count(), 1)

    def test_crear_servicio(self):
        self.client.post(
            reverse("taller:servicio_nuevo"),
            {
                "nombre": "Cambio de nylon",
                "tipo": TipoLinea.MANO_OBRA,
                "precio_sugerido": "8000",
                "activo": "on",
            },
        )
        self.assertEqual(Servicio.objects.get().precio_sugerido, 8000)

    def datos_pack(self, **extra):
        datos = {
            "nombre": "Mantención orilladora 2T",
            "tipo_maquina": TipoMaquina.ORILLADORA,
            "marca": "",
            "descripcion": "Bujía, filtro y mano de obra",
            "activo": "on",
            "lineas-TOTAL_FORMS": "2",
            "lineas-INITIAL_FORMS": "0",
            "lineas-MIN_NUM_FORMS": "0",
            "lineas-MAX_NUM_FORMS": "1000",
            "lineas-0-id": "",
            "lineas-0-tipo": TipoLinea.MANO_OBRA,
            "lineas-0-servicio": "",
            "lineas-0-codigo": "",
            "lineas-0-descripcion": "Mantención general",
            "lineas-0-cantidad": "1",
            "lineas-0-valor_unitario": "30000",
            "lineas-1-id": "",
            "lineas-1-tipo": TipoLinea.REPUESTO,
            "lineas-1-servicio": "",
            "lineas-1-codigo": "BJ-1",
            "lineas-1-descripcion": "Bujía",
            "lineas-1-cantidad": "1",
            "lineas-1-valor_unitario": "5000",
        }
        datos.update(extra)
        return datos

    def test_crear_pack_con_sus_lineas(self):
        respuesta = self.client.post(reverse("taller:pack_nuevo"), self.datos_pack())
        self.assertRedirects(respuesta, reverse("taller:packs"))
        pack = PackMantencion.objects.get()
        self.assertEqual(pack.lineas.count(), 2)
        self.assertEqual(pack.total_sugerido, 35000)
        self.assertEqual(pack.tipo_maquina, TipoMaquina.ORILLADORA)

    def test_pack_sin_nombre_no_queda_a_medias(self):
        respuesta = self.client.post(reverse("taller:pack_nuevo"), self.datos_pack(nombre=""))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(PackMantencion.objects.exists())
        self.assertFalse(PackLinea.objects.exists())

    def test_linea_invalida_no_crea_el_pack(self):
        respuesta = self.client.post(
            reverse("taller:pack_nuevo"),
            self.datos_pack(**{"lineas-0-descripcion": "", "lineas-0-tipo": ""}),
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(PackMantencion.objects.exists())
        self.assertFalse(PackLinea.objects.exists())

    def test_editar_pack_agrega_lineas(self):
        pack = PackMantencion.objects.create(nombre="Pack", tipo_maquina=TipoMaquina.TRACTOR)
        respuesta = self.client.post(
            reverse("taller:pack_editar", args=[pack.pk]),
            self.datos_pack(nombre="Pack", tipo_maquina=TipoMaquina.TRACTOR),
        )
        self.assertRedirects(respuesta, reverse("taller:packs"))
        self.assertEqual(pack.lineas.count(), 2)

    def test_eliminar_pack(self):
        pack = PackMantencion.objects.create(nombre="Pack")
        respuesta = self.client.post(reverse("taller:pack_eliminar", args=[pack.pk]))
        self.assertRedirects(respuesta, reverse("taller:packs"))
        self.assertFalse(PackMantencion.objects.exists())
