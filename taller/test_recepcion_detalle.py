from datetime import timedelta
from io import BytesIO

from PIL import Image
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import ActividadEquipoOT, Cliente, EnlaceRecepcion, EstadoOT, FallaFrecuente, Folio, LineaOT, Marca, OT, PackAplicado, PackLinea, PackMantencion, Servicio


class RecepcionRapidaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = User.objects.create_user("recepcion-rapida")

    def setUp(self):
        self.client.force_login(self.usuario)
        self.url = reverse("taller:recepcion")

    def datos(self, **extra):
        return {"nombre": "Cliente rápido", "telefono": "+56 9 1234-5678",
                "form-0-tipo": "orilladora", "form-0-falla_reportada": "No parte",
                "form-0-funcionando_al_recibir": "no", **extra}

    def test_recepcion_minima_defaults_y_foto_privada(self):
        pantalla = self.client.get(self.url)
        self.assertContains(pantalla, reverse("taller:recepcion_completa"))
        self.assertNotContains(pantalla, "form-0-lineas-TOTAL_FORMS")
        imagen = BytesIO()
        Image.new("RGB", (2000, 1000)).save(imagen, format="PNG")
        foto = SimpleUploadedFile("recepcion.png", imagen.getvalue(), "image/png")
        respuesta = self.client.post(self.url, self.datos(foto=foto, tipo="garantia", fecha_recepcion="2020-01-01"))
        ot = OT.objects.get()
        self.assertRedirects(respuesta, ot.get_absolute_url())
        self.assertEqual((ot.tipo, ot.estado, ot.fecha_recepcion), ("reparacion", "recibida", timezone.localdate()))
        self.assertFalse(LineaOT.objects.exists())
        url = reverse("taller:foto_recepcion", args=[ot.numero])
        archivo = self.client.get(url)
        self.assertEqual(archivo["Content-Type"], "image/jpeg")
        with Image.open(BytesIO(archivo.content)) as guardada:
            self.assertEqual(guardada.size, (1600, 800))
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_api_busca_telefono_y_cuenta_visitas_de_la_maquina(self):
        self.client.post(self.url, self.datos())
        ot = OT.objects.get()
        cliente = ot.cliente
        respuesta = self.client.get(reverse("taller:clientes_api"), {"q": "9 1234-5678"})
        self.assertEqual([c["id"] for c in respuesta.json()["clientes"]], [cliente.pk])
        respuesta = self.client.get(reverse("taller:maquinas_cliente_api", args=[cliente.pk]))
        self.assertEqual(respuesta.json()["maquinas"][0]["visitas"], 1)

    def test_fallas_y_condiciones_quedan_guardadas_y_etiqueta_es_imprimible(self):
        datos = self.datos(**{
            "form-0-fallas_frecuentes": list(FallaFrecuente.objects.filter(
                nombre__in=["Pierde fuerza", "No gira el cabezal"]
            ).values_list("pk", flat=True)),
            "form-0-condicion_ingreso": ["accesorios", "desarmada"],
            "form-0-danos_observados": "Carcasa rayada",
            "form-0-marca": "__otra__", "form-0-marca_nueva": "Marca de prueba",
        })
        respuesta = self.client.post(self.url, datos)
        ot = OT.objects.get()
        self.assertRedirects(respuesta, ot.get_absolute_url())
        item = ot.items.get()
        self.assertEqual(item.falla_reportada, "Pierde fuerza; No gira el cabezal; No parte")
        self.assertEqual(item.condiciones_ingreso, ["Con accesorios", "Desarmada"])
        self.assertTrue(item.ingreso_accesorios and item.ingreso_desarmada)
        self.assertEqual(item.danos_observados, "Carcasa rayada")
        self.assertEqual(item.fallas_frecuentes.count(), 2)
        self.assertEqual(item.maquina.marca.nombre, "MARCA DE PRUEBA")
        self.assertContains(self.client.get(ot.get_absolute_url()), "Con accesorios, Desarmada")
        etiquetas = self.client.get(reverse("taller:etiquetas_ot", args=[ot.numero]))
        self.assertContains(etiquetas, "Imprimir etiquetas")
        self.assertContains(etiquetas, "data:image/png;base64,")

    def test_correo_y_modelos_sugeridos_se_buscan_en_el_catalogo_actual(self):
        marca = Marca.objects.create(nombre="STIHL")
        self.client.post(self.url, self.datos(**{"form-0-marca": marca.pk, "form-0-modelo": "FS 120"}))
        cliente = Cliente.objects.get()
        cliente.correo = "taller@example.com"
        cliente.save(update_fields=["correo"])
        r = self.client.get(reverse("taller:clientes_api"), {"q": "taller@example.com"})
        self.assertEqual(r.json()["clientes"][0]["id"], cliente.pk)
        r = self.client.get(reverse("taller:modelos_marca_api", args=[marca.pk]), {"q": "120"})
        self.assertEqual(r.json()["modelos"], ["FS 120"])

    def test_ficha_guarda_tecnico_nota_privada_y_actor_de_verificacion(self):
        self.client.post(self.url, self.datos())
        ot = OT.objects.get()
        item = ot.items.get()
        self.client.post(reverse("taller:ot_tecnico", args=[ot.numero]), {"tecnico": self.usuario.pk})
        self.client.post(reverse("taller:ot_nota", args=[ot.numero]), {"texto": "Revisar con bodega"})
        self.client.post(reverse("taller:verificar_item", args=[item.pk]), {"verificado": "1"})
        r = self.client.post(reverse("taller:editar_diagnostico", args=[item.pk]), {
            "diagnostico": "Carburador obstruido", "trabajo_recomendado": "Limpieza",
        })
        self.assertTrue(r["Location"].endswith(f"#equipo-{item.pk}"))
        item.refresh_from_db()
        self.assertEqual((item.diagnostico, item.trabajo_recomendado), ("Carburador obstruido", "Limpieza"))
        ot.refresh_from_db()
        self.assertEqual(ot.tecnico, self.usuario)
        self.assertEqual(ot.notas_internas.get().autor, self.usuario)
        actividad = item.actividades.get(accion=ActividadEquipoOT.Accion.VERIFICADA)
        self.assertEqual(actividad.usuario, self.usuario)
        detalle = self.client.get(ot.get_absolute_url())
        self.assertContains(detalle, "Revisar con bodega")
        self.assertContains(detalle, "Equipo verificado")
        self.assertContains(detalle, "Carburador obstruido")
        enlace = self.client.post(reverse("taller:compartir_recepcion", args=[ot.numero]))["Location"]
        self.assertNotContains(self.client.get(enlace), "Revisar con bodega")
        self.assertNotContains(self.client.get(enlace), "Carburador obstruido")

    def test_comprobante_compartido_caduca_y_muestra_qr(self):
        self.client.post(self.url, self.datos())
        ot = OT.objects.get()
        respuesta = self.client.post(reverse("taller:compartir_recepcion", args=[ot.numero]))
        url = respuesta["Location"]
        self.client.logout()
        recibo = self.client.get(url)
        self.assertContains(recibo, "No parte")
        self.assertContains(recibo, "data:image/png;base64,")
        self.assertNotContains(recibo, "+56 9 1234-5678")
        EnlaceRecepcion.objects.update(vence=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_retiros_filtra_por_fecha_de_entrada_al_estado(self):
        self.client.post(self.url, self.datos())
        ot = OT.objects.get()
        self.client.post(reverse("taller:ot_estado", args=[ot.numero]), {"estado": EstadoOT.LISTA})
        ot.refresh_from_db()
        self.assertIsNotNone(ot.lista_desde)
        OT.objects.filter(pk=ot.pk).update(lista_desde=timezone.now() - timedelta(days=16))
        self.assertEqual(list(self.client.get("/", {"retiro": "15"}).context["pagina"]), [ot])
        self.assertEqual(list(self.client.get("/", {"retiro": "30"}).context["pagina"]), [])


class RecepcionDetalleTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = User.objects.create_user("recepcion-detalle")

    def setUp(self):
        self.client.force_login(self.usuario)
        self.url = reverse("taller:recepcion_completa")

    def datos(self, lineas=None):
        datos = {
            "nombre": "Cliente recepción", "telefono": "912345678", "tipo": "reparacion",
            "fecha_recepcion": "2026-11-15", "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
            "form-0-tipo": "orilladora", "form-0-modelo": "FS 120", "form-0-falla_reportada": "No parte",
        }
        self.agregar_lineas(datos, 0, lineas if lineas is not None else [self.linea()])
        return datos

    def linea(self, **extra):
        return {"tipo": "repuesto", "descripcion": "Bujía", "cantidad": "2", "valor_unitario": "10000", **extra}

    def agregar_lineas(self, datos, maquina, lineas):
        prefijo = f"form-{maquina}-lineas"
        datos[f"{prefijo}-TOTAL_FORMS"] = str(len(lineas))
        datos[f"{prefijo}-INITIAL_FORMS"] = "0"
        for indice, linea in enumerate(lineas):
            datos.update({f"{prefijo}-{indice}-{campo}": valor for campo, valor in linea.items()})

    def test_nueva_ot_muestra_repuestos_servicios_y_totales(self):
        respuesta = self.client.get(self.url)
        for texto in ("Agregar repuesto", "Agregar servicio / mano de obra", "Totales de la OT", "form-0-lineas-TOTAL_FORMS"):
            self.assertContains(respuesta, texto)

    def test_guarda_itemizado_descuento_abono_y_totales_desde_recepcion(self):
        datos = self.datos([self.linea(), self.linea(tipo="mano_obra", descripcion="Mantención", cantidad="1", valor_unitario="5000")])
        datos.update(descuento="1000", abono="10000")
        respuesta = self.client.post(self.url, datos, follow=True)
        self.assertEqual(respuesta.status_code, 200)
        ot = OT.objects.get()
        self.assertEqual(ot.items.get().lineas.count(), 2)
        self.assertEqual((ot.resumen["neto"], ot.total, ot.resumen["saldo"]), (24000, 28560, 18560))

    def test_cada_maquina_conserva_sus_propias_lineas(self):
        datos = self.datos()
        datos.update({"form-TOTAL_FORMS": "2", "form-1-tipo": "motosierra", "form-1-modelo": "MS 250"})
        self.agregar_lineas(datos, 1, [self.linea(descripcion="Afilado", tipo="mano_obra", cantidad="1", valor_unitario="")])
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        ot = OT.objects.get()
        primero, segundo = ot.items.all()
        self.assertEqual(primero.lineas.get().descripcion, "Bujía")
        self.assertEqual(segundo.lineas.get().descripcion, "Afilado")
        self.assertTrue(ot.tiene_pendientes)

    def test_aplica_pack_y_lineas_manuales_sin_duplicar_precio(self):
        pack = PackMantencion.objects.create(nombre="Mantención", tipo_maquina="orilladora")
        PackLinea.objects.create(pack=pack, tipo="repuesto", descripcion="Filtro", valor_unitario=2000)
        PackLinea.objects.create(pack=pack, tipo="mano_obra", descripcion="Servicio", valor_unitario=3000)
        datos = self.datos([self.linea(descripcion="Extra", cantidad="1", valor_unitario="1000")])
        datos.update({"form-0-pack": str(pack.pk), "form-0-cantidad_pack": "2"})
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        ot = OT.objects.get()
        self.assertEqual(PackAplicado.objects.count(), 1)
        self.assertEqual(ot.items.get().lineas.count(), 3)
        self.assertEqual(ot.total, 13090)
        self.assertFalse(ot.items.get().costos_confirmados)

    def test_pack_incompatible_revierte_ot_cliente_maquina_y_folio(self):
        pack = PackMantencion.objects.create(nombre="Tractor", tipo_maquina="tractor")
        PackLinea.objects.create(pack=pack, tipo="mano_obra", descripcion="Revisión", valor_unitario=1000)
        numero = Folio.objects.get(pk="ot").ultimo
        datos = self.datos()
        datos["form-0-pack"] = str(pack.pk)
        respuesta = self.client.post(self.url, datos)
        self.assertContains(respuesta, "no está disponible para esta máquina")
        self.assertFalse(OT.objects.exists())
        self.assertFalse(Cliente.objects.exists())
        self.assertEqual(Folio.objects.get(pk="ot").ultimo, numero)

    def test_error_de_linea_preserva_datos_y_no_deja_ot_parcial(self):
        respuesta = self.client.post(self.url, self.datos([self.linea(cantidad="0")]))
        self.assertContains(respuesta, "Revisa los repuestos y servicios")
        self.assertContains(respuesta, 'value="Bujía"')
        self.assertFalse(OT.objects.exists())

    def test_precio_por_definir_valido_y_linea_borrada_no_se_guarda(self):
        datos = self.datos([self.linea(valor_unitario=""), self.linea(descripcion="Eliminar", DELETE="on")])
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        self.assertEqual(LineaOT.objects.count(), 1)
        self.assertIsNone(LineaOT.objects.get().valor_unitario)

    def test_campos_vacios_no_crean_lineas_y_recepcion_puede_quedar_pendiente(self):
        datos = self.datos([self.linea(descripcion="", cantidad="1", valor_unitario="")])
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        self.assertFalse(LineaOT.objects.exists())

    def test_lineas_sin_tipo_de_maquina_no_se_ignoran(self):
        datos = self.datos()
        datos["form-0-tipo"] = ""
        self.assertContains(self.client.post(self.url, datos), "Indica el tipo de máquina")
        self.assertFalse(OT.objects.exists())

    def test_detalle_sin_management_form_se_rechaza(self):
        datos = self.datos()
        del datos["form-0-lineas-TOTAL_FORMS"]
        self.assertEqual(self.client.post(self.url, datos).status_code, 200)
        self.assertFalse(OT.objects.exists())

    def test_servicio_de_catalogo_completa_tipo_descripcion_y_codigo(self):
        servicio = Servicio.objects.create(nombre="Afilado", codigo="AF-01", tipo="mano_obra", precio_sugerido=3000)
        datos = self.datos([self.linea(servicio=str(servicio.pk), descripcion="", tipo="", cantidad="1", valor_unitario="3000")])
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        linea = LineaOT.objects.get()
        self.assertEqual((linea.tipo, linea.descripcion, linea.codigo), ("mano_obra", "Afilado", "AF-01"))

    def test_abono_y_descuento_se_validan_con_todas_las_maquinas(self):
        pack = PackMantencion.objects.create(nombre="Pack genérico")
        PackLinea.objects.create(pack=pack, tipo="mano_obra", descripcion="Revisión", valor_unitario=1000)
        datos = self.datos([])
        datos.update({"form-0-pack": str(pack.pk), "form-TOTAL_FORMS": "2", "form-1-tipo": "motosierra", "abono": "7000", "descuento": "2000"})
        self.agregar_lineas(datos, 1, [self.linea(cantidad="1", valor_unitario="10000")])
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        ot = OT.objects.get()
        self.assertEqual((ot.resumen["neto"], ot.resumen["saldo"]), (9000, 3710))

    def test_abono_excesivo_revierte_guardado_y_muestra_error(self):
        datos = self.datos()
        datos["abono"] = "99999"
        self.assertContains(self.client.post(self.url, datos), "El abono no puede superar el total")
        self.assertFalse(OT.objects.exists())
