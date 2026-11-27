"""Packs de mantención (maestro) y la pantalla de valorización."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import (
    Cliente,
    ItemOT,
    Maquina,
    Marca,
    OT,
    PackLinea,
    PackMantencion,
    Servicio,
    TipoLinea,
    TipoMaquina,
)
from .tests import crear_item, crear_ot


class PackMantencionTest(TestCase):
    def setUp(self):
        self.stihl = Marca.objects.create(nombre="STIHL")
        self.honda = Marca.objects.create(nombre="HONDA")
        self.cliente = Cliente.objects.create(nombre="Juan Perez")
        self.orilladora = Maquina.objects.create(
            cliente=self.cliente, tipo=TipoMaquina.ORILLADORA, marca=self.stihl
        )
        self.generico = PackMantencion.objects.create(nombre="Revision basica")
        self.por_tipo = PackMantencion.objects.create(
            nombre="Mantencion orilladora", tipo_maquina=TipoMaquina.ORILLADORA
        )
        self.por_marca = PackMantencion.objects.create(
            nombre="Mantencion orilladora STIHL",
            tipo_maquina=TipoMaquina.ORILLADORA,
            marca=self.stihl,
        )
        self.otra_marca = PackMantencion.objects.create(
            nombre="Mantencion HONDA", marca=self.honda
        )

    def test_alcance_filtra_por_tipo_y_marca(self):
        self.assertTrue(self.generico.aplica_a(self.orilladora))
        self.assertTrue(self.por_tipo.aplica_a(self.orilladora))
        self.assertTrue(self.por_marca.aplica_a(self.orilladora))
        self.assertFalse(self.otra_marca.aplica_a(self.orilladora))

    def test_para_ordena_del_mas_especifico_al_generico(self):
        nombres = [p.nombre for p in PackMantencion.para(self.orilladora)]
        self.assertEqual(
            nombres,
            ["Mantencion orilladora STIHL", "Mantencion orilladora", "Revision basica"],
        )

    def test_para_ignora_los_inactivos(self):
        self.por_tipo.activo = False
        self.por_tipo.save(update_fields=["activo"])
        self.assertNotIn(self.por_tipo, PackMantencion.para(self.orilladora))

    def test_total_usa_el_precio_del_servicio_si_la_linea_no_trae_uno(self):
        afilado = Servicio.objects.create(
            nombre="Afilado", tipo=TipoLinea.MANO_OBRA, precio_sugerido=6000
        )
        PackLinea.objects.create(
            pack=self.por_tipo,
            tipo=TipoLinea.MANO_OBRA,
            servicio=afilado,
            descripcion="Afilado",
            cantidad=2,
        )
        PackLinea.objects.create(
            pack=self.por_tipo,
            tipo=TipoLinea.REPUESTO,
            descripcion="Bujia",
            valor_unitario=5000,
        )
        PackLinea.objects.create(
            pack=self.por_tipo, tipo=TipoLinea.REPUESTO, descripcion="Bobina"
        )
        self.assertEqual(self.por_tipo.total_sugerido, 17000)
        self.assertTrue(self.por_tipo.tiene_pendientes)

    def test_aplicar_copia_las_lineas_a_la_ot(self):
        afilado = Servicio.objects.create(
            nombre="Afilado", tipo=TipoLinea.MANO_OBRA, precio_sugerido=6000
        )
        PackLinea.objects.create(
            pack=self.por_tipo,
            tipo=TipoLinea.MANO_OBRA,
            servicio=afilado,
            descripcion="Afilado",
            cantidad=1,
            orden=1,
        )
        PackLinea.objects.create(
            pack=self.por_tipo,
            tipo=TipoLinea.REPUESTO,
            descripcion="Bujia",
            valor_unitario=5000,
            orden=2,
        )
        ot = crear_ot(cliente=self.cliente)
        item = ItemOT.objects.create(ot=ot, maquina=self.orilladora)

        creadas = self.por_tipo.aplicar_a(item)

        self.assertEqual(creadas, 2)
        self.assertEqual(
            [(linea.descripcion, linea.valor_unitario) for linea in item.lineas.all()],
            [("Afilado", 6000), ("Bujia", 5000)],
        )
        self.assertEqual(OT.objects.get(pk=ot.pk).resumen["total"], 13090)

    def test_cambiar_el_pack_despues_no_mueve_la_ot(self):
        PackLinea.objects.create(
            pack=self.por_tipo,
            tipo=TipoLinea.REPUESTO,
            descripcion="Bujia",
            valor_unitario=5000,
        )
        ot = crear_ot(cliente=self.cliente)
        item = ItemOT.objects.create(ot=ot, maquina=self.orilladora)
        self.por_tipo.aplicar_a(item)

        linea_pack = self.por_tipo.lineas.get()
        linea_pack.valor_unitario = 9000
        linea_pack.save(update_fields=["valor_unitario"])

        self.assertEqual(item.lineas.get().valor_unitario, 5000)

    def test_aplicar_dos_veces_agrega_sin_pisar(self):
        PackLinea.objects.create(
            pack=self.por_tipo,
            tipo=TipoLinea.REPUESTO,
            descripcion="Bujia",
            valor_unitario=5000,
        )
        ot = crear_ot(cliente=self.cliente)
        item = ItemOT.objects.create(ot=ot, maquina=self.orilladora)
        self.por_tipo.aplicar_a(item)
        self.por_tipo.aplicar_a(item)
        self.assertEqual(item.lineas.count(), 2)


class ValorizarTest(TestCase):
    def setUp(self):
        User.objects.create_user("tecnico", password="clave-de-prueba-123")
        self.client.login(username="tecnico", password="clave-de-prueba-123")
        self.ot = crear_ot()
        self.item = crear_item(self.ot)
        self.url = reverse("taller:valorizar", args=[self.item.pk])
        self.pack = PackMantencion.objects.create(nombre="Mantencion orilladora")
        PackLinea.objects.create(
            pack=self.pack,
            tipo=TipoLinea.MANO_OBRA,
            descripcion="Mantencion",
            valor_unitario=30000,
        )

    def lineas(self, **extra):
        datos = {
            "lineas-TOTAL_FORMS": "1",
            "lineas-INITIAL_FORMS": "0",
            "lineas-MIN_NUM_FORMS": "0",
            "lineas-MAX_NUM_FORMS": "1000",
            "lineas-0-id": "",
            "lineas-0-tipo": "",
            "lineas-0-servicio": "",
            "lineas-0-codigo": "",
            "lineas-0-descripcion": "",
            "lineas-0-cantidad": "1",
            "lineas-0-valor_unitario": "",
        }
        datos.update(extra)
        return datos

    def test_muestra_los_packs_que_sirven(self):
        self.assertContains(self.client.get(self.url), "Mantencion orilladora")

    def test_aplicar_pack_crea_las_lineas(self):
        respuesta = self.client.post(self.url, {"aplicar_pack": "1", "pack": self.pack.pk})
        self.assertRedirects(respuesta, self.url)
        self.assertEqual(self.item.lineas.get().valor_unitario, 30000)

    def test_guarda_una_linea_escrita_a_mano(self):
        respuesta = self.client.post(
            self.url,
            self.lineas(
                **{
                    "lineas-0-tipo": TipoLinea.REPUESTO,
                    "lineas-0-descripcion": "Filtro de aire",
                    "lineas-0-cantidad": "2",
                    "lineas-0-valor_unitario": "7000",
                }
            ),
        )
        self.assertRedirects(respuesta, self.ot.get_absolute_url())
        self.assertEqual(self.item.lineas.get().valor, 14000)

    def test_el_servicio_completa_detalle_y_tipo(self):
        servicio = Servicio.objects.create(
            nombre="Afilado de cadena", tipo=TipoLinea.MANO_OBRA, precio_sugerido=6000
        )
        self.client.post(
            self.url,
            self.lineas(
                **{"lineas-0-servicio": servicio.pk, "lineas-0-valor_unitario": "6000"}
            ),
        )
        linea = self.item.lineas.get()
        self.assertEqual(linea.descripcion, "Afilado de cadena")
        self.assertEqual(linea.tipo, TipoLinea.MANO_OBRA)

    def test_linea_sin_detalle_ni_servicio_no_pasa(self):
        respuesta = self.client.post(
            self.url,
            self.lineas(
                **{"lineas-0-tipo": TipoLinea.REPUESTO, "lineas-0-valor_unitario": "5000"}
            ),
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Escribe el detalle o elige un servicio")
        self.assertFalse(self.item.lineas.exists())

    def test_valor_vacio_queda_por_definir(self):
        self.client.post(
            self.url,
            self.lineas(
                **{"lineas-0-tipo": TipoLinea.REPUESTO, "lineas-0-descripcion": "Bobina"}
            ),
        )
        self.assertIsNone(self.item.lineas.get().valor_unitario)
        self.assertTrue(OT.objects.get(pk=self.ot.pk).tiene_pendientes)
