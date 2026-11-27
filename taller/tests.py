from datetime import date

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from .forms import LineaOTFormSet

from .models import (
    Cliente,
    EstadoOT,
    ItemOT,
    LineaOT,
    Maquina,
    Marca,
    OT,
    TipoLinea,
    TipoMaquina,
    normalizar_rut,
    PackLinea,
    PackMantencion,
)


def crear_ot(**extra):
    cliente = extra.pop("cliente", None) or Cliente.objects.create(nombre="Juan Pérez")
    return OT.objects.create(cliente=cliente, fecha_recepcion=date(2026, 11, 12), **extra)


def crear_item(ot, cliente=None):
    maquina = Maquina.objects.create(
        cliente=cliente or ot.cliente, tipo=TipoMaquina.ORILLADORA, modelo="FS 120"
    )
    return ItemOT.objects.create(ot=ot, maquina=maquina)


class NumeracionTest(TestCase):
    def test_creacion_fallida_no_consume_numero(self):
        ot = OT(fecha_recepcion=date(2026, 11, 12))
        with self.assertRaises(IntegrityError):
            ot.save()
        self.assertIsNone(ot.numero)
        self.assertEqual(crear_ot().numero, OT.PRIMER_NUMERO)

    def test_empieza_en_el_primer_numero_de_la_planilla(self):
        self.assertEqual(crear_ot().numero, OT.PRIMER_NUMERO)

    def test_no_reutiliza_numeros_al_borrar_la_ultima(self):
        primera = crear_ot()
        segunda = crear_ot(cliente=primera.cliente)
        self.assertEqual(segunda.numero, primera.numero + 1)
        segunda.delete()
        tercera = crear_ot(cliente=primera.cliente)
        self.assertEqual(tercera.numero, primera.numero + 2)


class TotalesTest(TestCase):
    def setUp(self):
        self.ot = crear_ot()
        self.item = crear_item(self.ot)

    def linea(self, **kwargs):
        kwargs.setdefault("tipo", TipoLinea.REPUESTO)
        kwargs.setdefault("descripcion", "Repuesto")
        return LineaOT.objects.create(item=self.item, **kwargs)

    def test_suma_neta_mas_iva(self):
        self.linea(valor_unitario=10000, cantidad=2)
        self.linea(tipo=TipoLinea.MANO_OBRA, descripcion="Mantención", valor_unitario=30000)
        resumen = OT.objects.get(pk=self.ot.pk).resumen
        self.assertEqual(resumen["repuestos"], 20000)
        self.assertEqual(resumen["mano_obra"], 30000)
        self.assertEqual(resumen["neto"], 50000)
        self.assertEqual(resumen["iva"], 9500)
        self.assertEqual(resumen["total"], 59500)

    def test_descuento_neto_antes_del_iva(self):
        self.linea(valor_unitario=50000)
        self.ot.descuento = 10000
        self.ot.save()
        self.assertEqual(self.ot.resumen["subtotal"], 50000)
        self.assertEqual(self.ot.resumen["neto"], 40000)
        self.assertEqual(self.ot.resumen["iva"], 7600)
        self.assertEqual(self.ot.total, 47600)

    def test_lineas_por_definir_no_suman_pero_quedan_marcadas(self):
        self.linea(valor_unitario=10000)
        self.linea(descripcion="Bobina", valor_unitario=None)
        ot = OT.objects.get(pk=self.ot.pk)
        self.assertEqual(ot.resumen["repuestos"], 10000)
        self.assertEqual(ot.resumen["pendientes"], 1)
        self.assertTrue(ot.tiene_pendientes)

    def test_rechaza_descuento_mayor_que_la_suma(self):
        self.linea(valor_unitario=10000)
        self.ot.descuento = 50000
        with self.assertRaises(ValidationError):
            self.ot.save(update_fields=["descuento"])
        self.ot.refresh_from_db()
        self.assertEqual(self.ot.descuento, 0)

    def test_rechaza_abono_superior_al_total_valorizado(self):
        self.linea(valor_unitario=10000)
        self.ot.abono = 11901
        with self.assertRaises(ValidationError):
            self.ot.save()

    def test_resumen_se_actualiza_en_la_misma_instancia(self):
        self.assertEqual(self.ot.total, 0)
        linea = self.linea(valor_unitario=None)
        self.assertTrue(self.ot.tiene_pendientes)
        linea.valor_unitario = 10000
        linea.save()
        self.assertFalse(self.ot.tiene_pendientes)
        self.assertEqual(self.ot.total, 11900)

    def test_cantidad_debe_ser_positiva_incluso_sin_formulario(self):
        for cantidad in (0, -1):
            with self.assertRaises(IntegrityError), transaction.atomic():
                self.linea(cantidad=cantidad, valor_unitario=100)

    def test_maquina_no_se_repite_en_la_ot(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ItemOT.objects.create(ot=self.ot, maquina=self.item.maquina)

    def test_modelo_rechaza_maquina_ajena(self):
        otra = crear_ot()
        with self.assertRaises(ValidationError):
            ItemOT.objects.create(ot=otra, maquina=self.item.maquina)

    def test_pack_tambien_rechaza_cantidad_cero(self):
        pack = PackMantencion.objects.create(nombre="Mantención")
        with self.assertRaises(IntegrityError), transaction.atomic():
            PackLinea.objects.create(pack=pack, tipo="mano_obra", descripcion="Revisión", cantidad=0)

    def test_editar_lineas_valida_el_descuento_con_los_nuevos_precios(self):
        linea = self.linea(valor_unitario=10000)
        self.ot.descuento = 5000
        self.ot.save()
        formset = self.formset_linea(linea, 4000)
        self.assertFalse(formset.is_valid())
        self.assertIn("descuento", str(formset.non_form_errors()))
        linea.refresh_from_db()
        self.assertEqual(linea.valor_unitario, 10000)

    def test_completar_valorizacion_valida_el_abono(self):
        self.ot.abono = 15000
        self.ot.save()
        linea = self.linea(valor_unitario=None)
        formset = self.formset_linea(linea, 10000)
        self.assertFalse(formset.is_valid())
        self.assertIn("abono", str(formset.non_form_errors()))

    def formset_linea(self, linea, precio):
        return LineaOTFormSet({
            "lineas-TOTAL_FORMS": "1", "lineas-INITIAL_FORMS": "1",
            "lineas-0-id": str(linea.pk), "lineas-0-tipo": "repuesto",
            "lineas-0-descripcion": "Repuesto", "lineas-0-cantidad": "1",
            "lineas-0-valor_unitario": str(precio),
        }, instance=self.item)

    def test_saldo_descuenta_el_abono(self):
        self.linea(valor_unitario=50000)
        self.ot.abono = 20000
        self.ot.save(update_fields=["abono"])
        self.assertEqual(OT.objects.get(pk=self.ot.pk).resumen["saldo"], 39500)

    def test_redondeo_por_linea(self):
        # 0,5 × 3 = 1,5 → 2 por línea; el total debe cuadrar con lo impreso.
        self.linea(cantidad="0.5", valor_unitario=3)
        self.linea(cantidad="0.5", valor_unitario=3)
        self.assertEqual(OT.objects.get(pk=self.ot.pk).resumen["repuestos"], 4)


class ClienteTest(TestCase):
    def test_save_normaliza_y_valida_rut(self):
        cliente = Cliente.objects.create(nombre=" Ana  Soto ", rut="12.345.678-5")
        self.assertEqual(cliente.rut, "12345678-5")
        self.assertEqual(cliente.nombre, "Ana Soto")
        with self.assertRaises(ValidationError):
            Cliente.objects.create(nombre="Otro", rut="12.345.678-K")

    def test_normaliza_rut(self):
        self.assertEqual(normalizar_rut("12.345.678-k"), "12345678-K")
        self.assertEqual(normalizar_rut(""), "")

    def test_telefono_whatsapp_agrega_codigo_pais(self):
        cliente = Cliente(nombre="Ana", telefono="9 1234 5678")
        self.assertEqual(cliente.telefono_whatsapp, "56912345678")


class RecepcionTest(TestCase):
    def setUp(self):
        User.objects.create_user("tecnico", password="clave-de-prueba-123")
        self.client.login(username="tecnico", password="clave-de-prueba-123")
        self.url = reverse("taller:recepcion_completa")

    def datos(self, **extra):
        base = {
            "cliente": "",
            "nombre": "Juan Pérez",
            "telefono": "912345678",
            "rut": "12.345.678-5",
            "comuna": "Quilpué",
            "tipo": "reparacion",
            "fecha_recepcion": "2026-11-12",
            "observaciones": "",
            "monto_autorizado": "",
            "abono": "",
            "form-TOTAL_FORMS": "1",
            "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "0",
            "form-MAX_NUM_FORMS": "10",
            "form-0-maquina": "",
            "form-0-tipo": TipoMaquina.ORILLADORA,
            "form-0-marca": "",
            "form-0-marca_nueva": "stihl",
            "form-0-modelo": "FS 120",
            "form-0-n_serie": "ABC123",
            "form-0-falla_reportada": "No parte",
            "form-0-funcionando_al_recibir": "no",
        }
        base.update(extra)
        return base

    def test_crea_cliente_maquina_y_ot(self):
        respuesta = self.client.post(self.url, self.datos())
        ot = OT.objects.get()
        self.assertRedirects(respuesta, ot.get_absolute_url())
        self.assertEqual(ot.numero, OT.PRIMER_NUMERO)
        self.assertEqual(ot.estado, EstadoOT.RECIBIDA)
        self.assertEqual(ot.cliente.rut, "12345678-5")
        item = ot.items.get()
        self.assertEqual(item.maquina.marca.nombre, "STIHL")  # marca nueva normalizada
        self.assertEqual(item.falla_reportada, "No parte")
        self.assertIs(item.funcionando_al_recibir, False)

    def test_creacion_abre_detalle_con_packs_y_documentos_sin_error(self):
        respuesta = self.client.post(self.url, self.datos(), follow=True)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(OT.objects.count(), 1)
        self.assertContains(respuesta, "OT 764")
        self.assertContains(respuesta, "Preparar documento")

    def test_acepta_varias_maquinas(self):
        datos = self.datos(**{
            "form-TOTAL_FORMS": "2",
            "form-1-maquina": "",
            "form-1-tipo": TipoMaquina.MOTOSIERRA,
            "form-1-marca": "",
            "form-1-marca_nueva": "",
            "form-1-modelo": "MS 250",
            "form-1-n_serie": "",
            "form-1-falla_reportada": "Cadena suelta",
            "form-1-funcionando_al_recibir": "",
        })
        self.client.post(self.url, datos)
        ot = OT.objects.get()
        self.assertEqual(ot.items.count(), 2)
        self.assertEqual([i.orden for i in ot.items.all()], [1, 2])
        self.assertIsNone(ot.items.last().funcionando_al_recibir)

    def test_filas_vacias_se_ignoran(self):
        datos = self.datos(**{
            "form-TOTAL_FORMS": "2",
            "form-1-maquina": "",
            "form-1-tipo": "",
            "form-1-marca": "",
            "form-1-marca_nueva": "",
            "form-1-modelo": "",
            "form-1-n_serie": "",
            "form-1-falla_reportada": "",
            "form-1-funcionando_al_recibir": "",
        })
        self.client.post(self.url, datos)
        self.assertEqual(OT.objects.get().items.count(), 1)

    def test_exige_al_menos_una_maquina(self):
        datos = self.datos(**{
            "form-0-tipo": "",
            "form-0-marca_nueva": "",
            "form-0-modelo": "",
            "form-0-n_serie": "",
            "form-0-falla_reportada": "",
            "form-0-funcionando_al_recibir": "",
        })
        respuesta = self.client.post(datos=datos, path=self.url)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Agrega al menos una máquina")
        self.assertFalse(OT.objects.exists())

    def test_exige_cliente(self):
        respuesta = self.client.post(self.url, self.datos(nombre=""))
        self.assertContains(respuesta, "Elige un cliente registrado")
        self.assertFalse(OT.objects.exists())

    def test_no_deja_usar_una_maquina_de_otro_cliente(self):
        otro = Cliente.objects.create(nombre="Otro Dueño")
        ajena = Maquina.objects.create(
            cliente=otro, tipo=TipoMaquina.TRACTOR, marca=Marca.objects.create(nombre="HONDA")
        )
        respuesta = self.client.post(self.url, self.datos(**{"form-0-maquina": ajena.pk}))
        self.assertContains(respuesta, "está registrada a nombre de")
        # La transacción se revierte completa: no quedan OT ni cliente a medio crear.
        self.assertFalse(OT.objects.exists())
        self.assertFalse(Cliente.objects.filter(nombre="Juan Pérez").exists())

    def test_reusa_maquina_del_mismo_cliente(self):
        cliente = Cliente.objects.create(nombre="Juan Pérez", rut="12345678-5")
        propia = Maquina.objects.create(cliente=cliente, tipo=TipoMaquina.SOPLADORA)
        self.client.post(self.url, self.datos(**{
            "cliente": cliente.pk,
            "nombre": "",
            "rut": "",
            "form-0-maquina": propia.pk,
        }))
        self.assertEqual(Maquina.objects.count(), 1)
        self.assertEqual(OT.objects.get().items.get().maquina, propia)

    def test_avisa_cuando_el_rut_ya_existe(self):
        Cliente.objects.create(nombre="Juan P.", rut="12345678-5")
        respuesta = self.client.post(self.url, self.datos())
        self.assertContains(respuesta, "ya está registrado")
        self.assertFalse(OT.objects.exists())

    def test_pide_login(self):
        self.client.logout()
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn("login", respuesta["Location"])


class VistasTest(TestCase):
    def setUp(self):
        User.objects.create_user("tecnico", password="clave-de-prueba-123")
        self.client.login(username="tecnico", password="clave-de-prueba-123")
        self.ot = crear_ot()
        self.item = crear_item(self.ot)
        LineaOT.objects.create(
            item=self.item, tipo=TipoLinea.MANO_OBRA, descripcion="Mantención",
            valor_unitario=30000,
        )

    def test_detalle_muestra_total_con_iva(self):
        respuesta = self.client.get(self.ot.get_absolute_url())
        self.assertContains(respuesta, "$35.700")

    def test_lista_busca_por_numero_y_cliente(self):
        self.assertContains(self.client.get("/?q=764"), "OT 764")
        self.assertContains(self.client.get("/?q=Pérez"), "OT 764")
        self.assertNotContains(self.client.get("/?q=Nadie"), "OT 764")

    def test_cambio_de_estado(self):
        self.client.post(
            reverse("taller:ot_estado", args=[self.ot.numero]), {"estado": EstadoOT.LISTA}
        )
        self.assertEqual(OT.objects.get(pk=self.ot.pk).estado, EstadoOT.LISTA)

    def test_estado_invalido_no_cambia_nada(self):
        self.client.post(
            reverse("taller:ot_estado", args=[self.ot.numero]), {"estado": "inventado"}
        )
        self.assertEqual(OT.objects.get(pk=self.ot.pk).estado, EstadoOT.RECIBIDA)

    def test_aviso_de_retiro_guarda_estado_y_prepara_whatsapp(self):
        self.ot.cliente.telefono = "912345678"
        self.ot.cliente.save()
        respuesta = self.client.post(
            reverse("taller:ot_estado", args=[self.ot.numero]),
            {"estado": EstadoOT.LISTA, "avisar": "1"},
        )
        self.ot.refresh_from_db()
        self.assertEqual(self.ot.estado, EstadoOT.LISTA)
        self.assertTrue(respuesta["Location"].startswith("https://wa.me/56912345678?text="))
        self.assertIn("OT+764", respuesta["Location"])
        self.assertIn("35.700", respuesta["Location"])

    def test_verificacion_tecnica_se_puede_marcar_y_desmarcar(self):
        url = reverse("taller:verificar_item", args=[self.item.pk])
        self.client.post(url, {"verificado": "1"})
        self.item.refresh_from_db()
        self.assertIs(self.item.verificado_por_tecnico, True)
        self.client.post(url, {})
        self.item.refresh_from_db()
        self.assertIs(self.item.verificado_por_tecnico, False)

    def test_ficha_de_maquina_por_codigo_qr(self):
        respuesta = self.client.get(self.item.maquina.get_absolute_url())
        self.assertContains(respuesta, "Historial")
        self.assertContains(respuesta, "OT 764")


class PanelOrdenesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = User.objects.create_user("panel")
        cls.cliente = Cliente.objects.create(nombre="Agrícola Norte & Sur")
        cls.ordenes = {}
        for estado in EstadoOT.values:
            cls.ordenes[estado] = crear_ot(cliente=cls.cliente, estado=estado)
        cls.reciente = crear_ot(
            cliente=cls.cliente, estado=EstadoOT.RECIBIDA,
            tipo="presupuesto", fecha_trabajo=date(2026, 11, 14),
        )
        cls.reciente.fecha_recepcion = date(2026, 11, 15)
        cls.reciente.save()
        for serie in ("SERIE-001", "SERIE-002"):
            maquina = Maquina.objects.create(cliente=cls.cliente, tipo=TipoMaquina.MOTOSIERRA, n_serie=serie)
            ItemOT.objects.create(ot=cls.reciente, maquina=maquina)

    def setUp(self):
        self.client.force_login(self.usuario)

    def test_indicadores_reales_son_globales_y_no_duplican_maquinas(self):
        respuesta = self.client.get("/", {"estado": EstadoOT.APROBADA})
        indicadores = {i["estado"]: i["valor"] for i in respuesta.context["indicadores"]}
        self.assertEqual(indicadores, {"recibida": 2, "presupuestada": 1, "aprobada": 1, "lista": 1})
        self.assertEqual(respuesta.context["pagina"].paginator.count, 1)

    def test_combina_texto_estado_tipo_y_fechas_inclusivas(self):
        respuesta = self.client.get("/", {
            "q": "Norte & Sur", "estado": "recibida", "tipo": "presupuesto",
            "desde": "2026-11-15", "hasta": "2026-11-15",
        })
        self.assertEqual(list(respuesta.context["pagina"]), [self.reciente])
        self.assertContains(respuesta, 'class="tabla-ordenes tabla-finanzas operativa"')
        self.assertContains(respuesta, "Ver orden")

    def test_busca_por_serie_y_por_numero(self):
        for texto in ("SERIE-002", str(self.reciente.numero)):
            respuesta = self.client.get("/", {"q": texto})
            self.assertEqual(list(respuesta.context["pagina"]), [self.reciente])

    def test_filtros_invalidos_muestran_error_sin_romper_la_pagina(self):
        for datos in ({"desde": "invalida"}, {"desde": "2026-11-16", "hasta": "2026-11-15"}, {"estado": "inexistente"}):
            respuesta = self.client.get("/", datos)
            self.assertEqual(respuesta.status_code, 200)
            self.assertFalse(respuesta.context["filtros_validos"])
            self.assertContains(respuesta, "Revisa los filtros")

    def test_busqueda_sin_resultados_no_inventa_indicadores(self):
        respuesta = self.client.get("/", {"q": "No existe"})
        self.assertContains(respuesta, "No encontramos órdenes")
        self.assertEqual(respuesta.context["total_ots"], 7)
        self.assertEqual(respuesta.context["indicadores"][0]["valor"], 2)

    def test_paginacion_conserva_filtros_y_codifica_caracteres_especiales(self):
        for _ in range(25):
            crear_ot(cliente=self.cliente, estado="recibida", tipo="presupuesto")
        datos = {"q": "Norte & Sur", "estado": "recibida", "tipo": "presupuesto", "desde": "2026-11-12", "hasta": "2026-11-15"}
        respuesta = self.client.get("/", datos)
        self.assertContains(respuesta, "q=Norte+%26+Sur")
        self.assertContains(respuesta, "&amp;p=2")
        siguiente = self.client.get("/", {**datos, "p": 2})
        self.assertEqual(siguiente.context["pagina"].number, 2)
        self.assertEqual(siguiente.context["pagina"].paginator.count, 26)

    def test_panel_no_modifica_ordenes(self):
        antes = list(OT.objects.values())
        self.client.get("/")
        self.client.get("/", {"q": "SERIE-001", "estado": "recibida"})
        self.assertEqual(list(OT.objects.values()), antes)

    def test_sin_ordenes_indicadores_en_cero(self):
        # Solo se eliminan fixtures de la base temporal creada por TestCase.
        OT.objects.all().delete()
        respuesta = self.client.get("/")
        self.assertTrue(all(i["valor"] == 0 for i in respuesta.context["indicadores"]))
        self.assertContains(respuesta, "Aún no hay órdenes registradas")
