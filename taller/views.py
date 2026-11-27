import base64
import csv
import unicodedata
import uuid
from datetime import timedelta
from difflib import SequenceMatcher
from io import BytesIO
from urllib.parse import urlencode
import qrcode

from django import forms
from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Max, OuterRef, Prefetch, ProtectedError, Q, Subquery, Value
from django.db.models.functions import Replace
from django.utils.cache import patch_vary_headers
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from .forms import (
    AjustesOTForm,
    AplicarPackForm,
    EmitirDocumentoForm,
    FacturaOTForm,
    FotoRecepcionForm,
    FallaFrecuenteForm,
    CostosLineasFormSet,
    CostosAdicionalesFormSet,
    ConfirmarCostosForm,
    ClienteForm,
    ClienteModelForm,
    LineaOTFormSet,
    MaquinaItemFormSet,
    MaquinaModelForm,
    MarcaForm,
    OTForm,
    PackForm,
    PackLineaFormSet,
    ServicioForm,
    tri_a_bool,
)
from .models import (
    ActividadEquipoOT,
    Cliente,
    CondicionIngreso,
    EnlaceRecepcion,
    EventoEstado,
    EstadoOT,
    FacturaOT,
    FallaFrecuente,
    FotoRecepcion,
    ItemOT,
    LineaOT,
    Maquina,
    Marca,
    NotaInternaOT,
    OT,
    PackMantencion,
    Servicio,
    TipoLinea,
    TipoOT,
    TipoMaquina,
    TipoDocumento,
    DocumentoOT,
)
from .documentos import PDFNoDisponible, emitir_documento, preparar_documento
from .rentabilidad import resumen_rentabilidad
from .permisos import exigir_costos, puede_ver_costos


class _Abortar(Exception):
    """Corta la transacción cuando una validación recién se puede hacer al guardar."""


def _form_simple(request, *, titulo, form, volver, boton="Guardar", subtitulo="", extra=None,
                 plantilla="taller/comunes/form_simple.html"):
    """Página de un solo formulario, igual para todos los mantenedores.

    Catálogos pasa su propia plantilla: esa sección usa Tailwind + FlyonUI y no
    carga el CSS global, así que necesita su gemelo del formulario.
    """
    return render(
        request,
        plantilla,
        {
            "titulo": titulo,
            "subtitulo": subtitulo,
            "form": form,
            "volver": volver,
            "boton": boton,
            "extra": extra or {},
        },
    )


# --- Órdenes de trabajo -------------------------------------------------------


class _FiltrosOTForm(forms.Form):
    q = forms.CharField(required=False, max_length=200, label="Buscar una orden")
    estado = forms.ChoiceField(required=False, choices=[("", "Todos los estados")] + EstadoOT.choices)
    tipo = forms.ChoiceField(required=False, choices=[("", "Todos los tipos")] + TipoOT.choices)
    maquina = forms.ChoiceField(required=False, choices=[("", "Todas las máquinas")] + TipoMaquina.choices)
    orden = forms.ChoiceField(required=False, choices=[("recientes", "Más recientes"), ("antiguas", "Más antiguas"), ("cliente", "Cliente A–Z")], initial="recientes")
    desde = forms.DateField(required=False, label="Recibida desde", widget=forms.DateInput(attrs={"type": "date"}), input_formats=["%Y-%m-%d"])
    hasta = forms.DateField(required=False, label="Recibida hasta", widget=forms.DateInput(attrs={"type": "date"}), input_formats=["%Y-%m-%d"])
    retiro = forms.ChoiceField(required=False, choices=[("", "Cualquier antigüedad"), ("15", "15 días o más"), ("30", "30 días o más")], label="Lista para retiro")

    def clean(self):
        datos = super().clean()
        if datos.get("desde") and datos.get("hasta") and datos["desde"] > datos["hasta"]:
            raise forms.ValidationError("La fecha desde no puede ser posterior a la fecha hasta.")
        return datos


@login_required
def ot_lista(request, template_name="taller/ot/ot_lista.html"):
    qs = OT.objects.select_related("cliente", "tecnico").prefetch_related(
        Prefetch("items", queryset=ItemOT.objects.select_related("maquina__marca").prefetch_related("lineas", "costos_adicionales"))
    )
    vista = "rentabilidad" if request.GET.get("vista") == "rentabilidad" else "operativa"
    if vista == "rentabilidad":
        exigir_costos(request.user)
    filtros = _FiltrosOTForm(request.GET)
    validos = filtros.is_valid()
    datos = filtros.cleaned_data
    estado = datos.get("estado", "")
    busqueda = datos.get("q", "")
    if not validos:
        qs = qs.none()
    if estado:
        qs = qs.filter(estado=estado)
    if datos.get("tipo"):
        qs = qs.filter(tipo=datos["tipo"])
    if datos.get("desde"):
        qs = qs.filter(fecha_recepcion__gte=datos["desde"])
    if datos.get("hasta"):
        qs = qs.filter(fecha_recepcion__lte=datos["hasta"])
    if datos.get("retiro"):
        qs = qs.filter(
            estado=EstadoOT.LISTA,
            lista_desde__lte=timezone.now() - timedelta(days=int(datos["retiro"])),
        )
    if busqueda:
        filtro = Q(cliente__nombre__icontains=busqueda) | Q(
            items__maquina__n_serie__icontains=busqueda
        ) | Q(items__maquina__modelo__icontains=busqueda) | Q(items__maquina__marca__nombre__icontains=busqueda) | Q(items__maquina__tipo__icontains=busqueda)
        if busqueda.isdigit():
            filtro |= Q(numero=busqueda)
        qs = qs.filter(filtro).distinct()

    conteos_maquinas = dict(ItemOT.objects.filter(ot_id__in=qs.order_by().values("pk")).order_by().values("maquina__tipo").annotate(n=Count("ot_id", distinct=True)).values_list("maquina__tipo", "n"))
    total_categorias = qs.count()
    maquina = datos.get("maquina", "")
    if maquina:
        qs = qs.filter(items__maquina__tipo=maquina).distinct()
    orden = datos.get("orden") or "recientes"
    qs = qs.order_by(*{"recientes": ["-numero"], "antiguas": ["numero"], "cliente": ["cliente__nombre", "-numero"]}[orden])
    categorias = [{"valor": "", "nombre": "Todas", "cantidad": total_categorias}]
    nombres = [(TipoMaquina.MOTOSIERRA, "Motosierras"), (TipoMaquina.ORILLADORA, "Orilladoras"), (TipoMaquina.CORTACESPED, "Cortadoras"), (TipoMaquina.SOPLADORA, "Sopladoras"), (TipoMaquina.TRACTOR, "Tractores"), (TipoMaquina.OTRO, "Otros")]
    for valor, nombre in nombres:
        categorias.append({"valor": valor, "nombre": nombre, "cantidad": conteos_maquinas.get(valor, 0)})
    for categoria in categorias:
        params = request.GET.copy()
        params.pop("p", None)
        params["maquina"] = categoria["valor"]
        categoria["url"] = params.urlencode()

    por_estado = dict(
        OT.objects.values_list("estado").annotate(n=Count("pk")).values_list("estado", "n")
    )
    total = sum(por_estado.values())
    hoy = timezone.localdate()
    indicadores = [
        {"titulo": "Recibidas", "valor": por_estado.get(EstadoOT.RECIBIDA, 0), "estado": EstadoOT.RECIBIDA, "icono": "lista"},
        {"titulo": "Presupuestadas", "valor": por_estado.get(EstadoOT.PRESUPUESTADA, 0), "estado": EstadoOT.PRESUPUESTADA},
        {"titulo": "Aprobadas", "valor": por_estado.get(EstadoOT.APROBADA, 0), "estado": EstadoOT.APROBADA, "icono": "guardar"},
        {"titulo": "Listas para retiro", "valor": por_estado.get(EstadoOT.LISTA, 0), "estado": EstadoOT.LISTA, "icono": "maquina"},
    ]
    for indicador in indicadores:
        params = request.GET.copy()
        params.pop("p", None)
        params.pop("retiro", None)
        if estado == indicador["estado"]:
            params.pop("estado", None)
        else:
            params["estado"] = indicador["estado"]
        indicador["url"] = params.urlencode()

    parametros = request.GET.copy()
    parametros.pop("p", None)
    pagina = Paginator(qs, 25).get_page(request.GET.get("p"))
    pagina.object_list = list(pagina.object_list)
    for ot in pagina:
        ot.rentabilidad = resumen_rentabilidad(ot)
        dias = (hoy - ot.fecha_recepcion).days
        ot.antiguedad = ("Hoy" if dias == 0 else f"Hace {dias} día{'s' if dias != 1 else ''}") if dias >= 0 and ot.estado not in (EstadoOT.ENTREGADA, EstadoOT.FACTURADA) else ""
        if ot.estado == EstadoOT.LISTA:
            ot.mensaje_retiro = _mensaje_retiro(ot)
    enlaces_vistas = {}
    for nombre in ("operativa", "rentabilidad"):
        copia = parametros.copy()
        copia["vista"] = nombre
        enlaces_vistas[nombre] = copia.urlencode()
    return render(
        request,
        template_name,
        {
            "pagina": pagina,
            "vista": vista,
            "enlaces_vistas": enlaces_vistas,
            "categorias": categorias,
            "maquina_activa": maquina,
            "orden": orden,
            "estado": estado,
            "q": busqueda,
            "filtros": filtros,
            "filtros_activos": any(request.GET.get(campo) for campo in filtros.fields if campo != "orden"),
            "parametros": parametros.urlencode(),
            "indicadores": indicadores,
            "retiros_pendientes": OT.objects.filter(
                estado=EstadoOT.LISTA, lista_desde__lte=timezone.now() - timedelta(days=15)
            ).count(),
            "filtros_validos": validos,
            "estados": EstadoOT.choices,
            "conteos": [(v, t, por_estado.get(v, 0)) for v, t in EstadoOT.choices],
            "total_ots": total,
            "abiertas": sum(
                n for e, n in por_estado.items() if e not in (EstadoOT.ENTREGADA, EstadoOT.FACTURADA)
            ),
        },
    )


@login_required
def ot_detalle(request, numero):
    ot = get_object_or_404(
        OT.objects.select_related("cliente", "tecnico").prefetch_related(
            "documentos",
            Prefetch("items", queryset=ItemOT.objects.select_related("maquina__marca")),
            Prefetch("items__lineas", queryset=LineaOT.objects.all()),
        ),
        numero=numero,
    )
    items = list(ot.items.all())
    historial = {}
    anteriores = ItemOT.objects.filter(
        maquina_id__in=[item.maquina_id for item in items]
    ).filter(
        Q(ot__fecha_recepcion__lt=ot.fecha_recepcion)
        | Q(ot__fecha_recepcion=ot.fecha_recepcion, ot__numero__lt=ot.numero)
    ).select_related("ot").prefetch_related("ot__items__lineas").order_by(
        "-ot__fecha_recepcion", "-ot__numero"
    )
    for visita in anteriores:
        visita.total_ot = visita.ot.resumen["total"]
        historial.setdefault(visita.maquina_id, []).append(visita)
    actividades = ActividadEquipoOT.objects.filter(item__ot=ot).select_related("usuario", "item__maquina__marca")
    verificaciones = {}
    for cambio in actividades.filter(accion__in=(
        ActividadEquipoOT.Accion.VERIFICADA, ActividadEquipoOT.Accion.SIN_VERIFICAR
    )):
        verificaciones.setdefault(cambio.item_id, cambio)
    for item in items:
        item.visitas_anteriores = historial.get(item.maquina_id, [])
        item.verificacion_reciente = verificaciones.get(item.pk)
    eventos = list(ot.eventos_estado.select_related("usuario"))
    etiquetas = dict(EstadoOT.choices)
    if not puede_ver_costos(request.user):
        actividades = actividades.exclude(accion=ActividadEquipoOT.Accion.COSTOS)
    recientes = [
        {"etiqueta": etiquetas.get(e.estado_nuevo, e.estado_nuevo), "fecha": e.fecha, "usuario": e.usuario}
        for e in eventos[-10:]
    ]
    recientes.extend(
        {"etiqueta": f"{e.get_accion_display()} · {e.item.maquina}", "fecha": e.fecha, "usuario": e.usuario}
        for e in actividades[:10]
    )
    recientes.sort(key=lambda evento: evento["fecha"], reverse=True)
    fechas = {evento.estado_nuevo: evento.fecha for evento in eventos}
    flujo = [EstadoOT.RECIBIDA, EstadoOT.PRESUPUESTADA, EstadoOT.APROBADA,
             EstadoOT.EN_PROCESO, EstadoOT.LISTA, EstadoOT.ENTREGADA, EstadoOT.FACTURADA]
    if ot.estado == EstadoOT.RECHAZADA or EstadoOT.RECHAZADA in fechas:
        flujo.insert(3, EstadoOT.RECHAZADA)
    hitos = [
        {"estado": estado, "etiqueta": estado.label, "actual": estado == ot.estado,
         "fecha": ot.fecha_recepcion if estado == EstadoOT.RECIBIDA else fechas.get(estado)}
        for estado in flujo
    ]
    fecha_final = (timezone.localdate(fechas[EstadoOT.ENTREGADA])
                   if ot.estado == EstadoOT.ENTREGADA and EstadoOT.ENTREGADA in fechas
                   else timezone.localdate() if ot.estado != EstadoOT.ENTREGADA else None)
    dias = max(0, (fecha_final - ot.fecha_recepcion).days) if fecha_final else None
    pasos = {
        EstadoOT.RECIBIDA: (EstadoOT.PRESUPUESTADA, "Marcar presupuestada"),
        EstadoOT.PRESUPUESTADA: (EstadoOT.APROBADA, "Marcar aprobada"),
        EstadoOT.APROBADA: (EstadoOT.EN_PROCESO, "Marcar en proceso"),
        EstadoOT.EN_PROCESO: (EstadoOT.LISTA, "Marcar lista para retiro"),
        EstadoOT.LISTA: (EstadoOT.ENTREGADA, "Marcar entregada"),
        EstadoOT.ENTREGADA: (EstadoOT.FACTURADA, "Marcar facturada"),
    }
    factura = FacturaOT.objects.filter(ot=ot).first()
    return render(
        request,
        "taller/ot/ot_detalle.html",
        {"ot": ot, "items": items, "resumen": ot.resumen, "estados": EstadoOT.choices,
         "ajustes_form": AjustesOTForm(instance=ot),
         "tiene_lineas": any(item.lineas.all() for item in items),
         "tiene_foto": FotoRecepcion.objects.filter(ot=ot).exists(),
         "hitos": hitos, "dias_taller": dias, "eventos": recientes[:10],
         "notas": ot.notas_internas.select_related("autor")[:15],
         "tecnicos": get_user_model().objects.filter(is_active=True).order_by("username"),
         "paso": pasos.get(ot.estado), "mensaje_retiro": _mensaje_retiro(ot) if ot.estado == EstadoOT.LISTA else "",
         "factura": factura, "factura_form": FacturaOTForm(instance=factura)},
    )


@login_required
@require_POST
def ot_nota(request, numero):
    ot = get_object_or_404(OT, numero=numero)
    texto = request.POST.get("texto", "").strip()
    if 0 < len(texto) <= 1000:
        NotaInternaOT.objects.create(ot=ot, autor=request.user, texto=texto)
        messages.success(request, "Nota interna guardada.")
    else:
        messages.error(request, "La nota debe tener entre 1 y 1000 caracteres.")
    guardada = "?nota=guardada" if 0 < len(texto) <= 1000 else ""
    return redirect(ot.get_absolute_url() + guardada + "#notas")


@login_required
@require_POST
def ot_tecnico(request, numero):
    ot = get_object_or_404(OT, numero=numero)
    campo = forms.ModelChoiceField(queryset=get_user_model().objects.filter(is_active=True), required=False)
    try:
        tecnico = campo.clean(request.POST.get("tecnico"))
    except ValidationError:
        messages.error(request, "Selecciona un usuario activo.")
    else:
        OT.objects.filter(pk=ot.pk).update(tecnico=tecnico)
        messages.success(request, "Asignación actualizada.")
    return redirect(ot.get_absolute_url() + "#resumen")


@login_required
@require_POST
def editar_diagnostico(request, pk):
    campo = forms.CharField(max_length=1000, required=False)
    confirmacion = ""
    with transaction.atomic():
        item = get_object_or_404(ItemOT.objects.select_for_update().select_related("ot"), pk=pk)
        try:
            datos = {clave: campo.clean(request.POST.get(clave, getattr(item, clave))) for clave in (
                "diagnostico", "trabajo_recomendado"
            )}
        except ValidationError:
            messages.error(request, "El diagnóstico y el trabajo recomendado admiten hasta 1000 caracteres cada uno.")
        else:
            cambios = {clave: valor for clave, valor in datos.items() if getattr(item, clave) != valor}
            if cambios:
                ItemOT.objects.filter(pk=item.pk).update(**cambios)
                ActividadEquipoOT.objects.create(
                    item=item, usuario=request.user, accion=ActividadEquipoOT.Accion.DIAGNOSTICO
                )
            messages.success(request, "Diagnóstico guardado.")
            confirmacion = f"?diagnostico={item.pk}"
    return redirect(item.ot.get_absolute_url() + confirmacion + f"#equipo-{item.pk}")


def _mensaje_retiro(ot):
    maquinas = ", ".join(str(item.maquina) for item in ot.items.all())
    resumen = ot.resumen
    mensaje = f"Hola, su orden de trabajo OT {ot.numero} está lista para retiro."
    if maquinas:
        mensaje += f" Equipo: {maquinas}."
    if resumen["total"] and not resumen["pendientes"]:
        total = f'{resumen["total"]:,}'.replace(",", ".")
        mensaje += f" Total: ${total}."
    return mensaje


@login_required
def ot_estado(request, numero):
    """Cambia el estado desde el detalle (un toque, sin entrar al admin)."""
    ot = get_object_or_404(OT, numero=numero)
    nuevo = request.POST.get("estado")
    if request.method == "POST" and nuevo in EstadoOT.values:
        with transaction.atomic():
            ot = OT.objects.select_for_update().get(pk=ot.pk)
            if nuevo in (EstadoOT.PRESUPUESTADA, EstadoOT.APROBADA) and ot.estado != nuevo:
                items = list(ot.items.prefetch_related("lineas"))
                if not items or any(not item.lineas.all() or any(
                    linea.valor_unitario is None for linea in item.lineas.all()
                ) for item in items):
                    messages.error(request, "Valoriza todas las máquinas y completa los precios antes de presupuestar o aprobar la OT.")
                    return redirect(ot.get_absolute_url() + "#trabajos")
            ot.estado = nuevo
            ot._usuario_cambio = request.user
            ot.save(update_fields=["estado", "modificado"])
        messages.success(request, f"OT {ot.numero}: {ot.get_estado_display()}.")
        if nuevo == EstadoOT.LISTA and request.POST.get("avisar") and ot.cliente.telefono_whatsapp:
            consulta = urlencode({"text": _mensaje_retiro(ot)})
            return redirect(f"https://wa.me/{ot.cliente.telefono_whatsapp}?{consulta}")
    return redirect(ot)


@login_required
@require_POST
def factura_ot(request, numero):
    """Registra o actualiza la factura de una OT y la marca como facturada."""
    ot = get_object_or_404(OT, numero=numero)
    factura = FacturaOT.objects.filter(ot=ot).first()
    form = FacturaOTForm(request.POST, instance=factura)
    if form.is_valid():
        with transaction.atomic():
            obj = form.save(commit=False)
            obj.ot = ot
            obj.save()
            if ot.estado != EstadoOT.FACTURADA:
                ot.estado = EstadoOT.FACTURADA
                ot._usuario_cambio = request.user
                ot.save(update_fields=["estado", "modificado"])
        messages.success(request, f"Factura {obj.numero} registrada.")
    else:
        messages.error(request, "Revisa los datos de la factura.")
    return redirect(ot.get_absolute_url() + "#facturacion")


@login_required
def verificar_item(request, pk):
    item = get_object_or_404(ItemOT.objects.select_related("ot"), pk=pk)
    if request.method == "POST":
        with transaction.atomic():
            item = ItemOT.objects.select_for_update().select_related("ot").get(pk=pk)
            verificado = request.POST.get("verificado") == "1"
            if verificado != item.verificado_por_tecnico:
                item.verificado_por_tecnico = verificado
                item.save(update_fields=["verificado_por_tecnico"])
                ActividadEquipoOT.objects.create(
                    item=item, usuario=request.user, accion=(
                        ActividadEquipoOT.Accion.VERIFICADA if verificado else ActividadEquipoOT.Accion.SIN_VERIFICAR
                    )
                )
        messages.success(request, "Verificación técnica guardada.")
    return redirect(item.ot.get_absolute_url() + "#diagnostico")


@login_required
def ajustar_ot(request, numero):
    with transaction.atomic():
        ot = get_object_or_404(OT.objects.select_for_update(), numero=numero)
        if request.method == "POST":
            form = AjustesOTForm(request.POST, instance=ot)
            if form.is_valid():
                form.instance.save(update_fields=["abono", "descuento", "modificado"])
                messages.success(request, "Descuento y abono guardados.")
            else:
                for errores in form.errors.values():
                    for error in errores:
                        messages.error(request, error)
    return redirect(ot)


@login_required
def recepcion(request, completa=False):
    foto_form = FotoRecepcionForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        cliente_form = ClienteForm(request.POST)
        datos = request.POST
        datos_ot = datos
        if not completa:
            campos = {"maquina", "tipo", "marca", "marca_nueva", "modelo",
                      "n_serie", "falla_reportada", "funcionando_al_recibir", "danos_observados"}
            datos = {f"form-0-{campo}": request.POST.get(f"form-0-{campo}", "") for campo in campos}
            if datos["form-0-marca"] == "__otra__":
                datos["form-0-marca"] = ""
            for campo in ("fallas_frecuentes", "condicion_ingreso"):
                clave = f"form-0-{campo}"
                datos[clave] = request.POST.getlist(clave)
            datos.update({"form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0"})
            datos_ot = {"tipo": TipoOT.REPARACION, "fecha_recepcion": timezone.localdate().isoformat()}
        ot_form = OTForm(datos_ot)
        formset = MaquinaItemFormSet(datos)
        validos = [form.is_valid() for form in (cliente_form, ot_form, formset)]
        if not completa:
            validos.append(foto_form.is_valid())
        if all(validos):
            try:
                with transaction.atomic():
                    cliente = cliente_form.obtener_cliente()
                    ot = ot_form.save(commit=False)
                    ot.cliente = cliente
                    abono = ot.abono
                    descuento = ot.descuento
                    ot.abono = None  # Se valida contra el detalle completo, no contra la primera máquina.
                    ot.descuento = 0
                    ot.save()
                    for orden, form in enumerate(
                        [f for f in formset.forms if not f.vacio], start=1
                    ):
                        maquina = form.obtener_maquina(cliente)
                        if maquina.cliente_id != cliente.pk:
                            form.add_error(
                                "maquina",
                                f"«{maquina}» está registrada a nombre de "
                                f"{maquina.cliente}. Elige otra o créala como nueva.",
                            )
                            raise _Abortar
                        condiciones = form.cleaned_data.get("condicion_ingreso", [])
                        item = ItemOT.objects.create(
                            ot=ot,
                            maquina=maquina,
                            falla_reportada=form.cleaned_data.get("falla_reportada", ""),
                            danos_observados=form.cleaned_data.get("danos_observados", ""),
                            **{f"ingreso_{clave}": clave in condiciones for clave in CondicionIngreso.values},
                            funcionando_al_recibir=tri_a_bool(
                                form.cleaned_data.get("funcionando_al_recibir")
                            ),
                            orden=orden,
                        )
                        fallas = form.cleaned_data.get("fallas_frecuentes")
                        if fallas:
                            item.fallas_frecuentes.set(fallas)
                        if form.lineas.is_bound:
                            for linea_form in form.lineas.forms:
                                if not linea_form.has_changed() or linea_form.cleaned_data.get("DELETE"):
                                    continue
                                linea = linea_form.save(commit=False)
                                linea.item = item
                                linea.full_clean()
                                linea.save()
                        if form.cleaned_data.get("pack"):
                            try:
                                form.cleaned_data["pack"].aplicar_a(item, form.cleaned_data.get("cantidad_pack") or 1)
                            except ValidationError as error:
                                form.add_error("pack", error)
                                raise _Abortar
                    ot.abono = abono
                    ot.descuento = descuento
                    ot.full_clean()
                    ot.save(update_fields=["abono", "descuento"])
                    if not completa and (foto := foto_form.cleaned_data["foto"]):
                        FotoRecepcion.objects.create(
                            ot=ot, contenido=foto, formato="jpeg"
                        )
            except _Abortar:
                pass
            except ValidationError as error:
                ot_form.add_error(None, error.messages)
            else:
                if not cliente_form.cleaned_data.get("cliente"):
                    _avisar_cliente_parecido(request, cliente)
                messages.success(request, f"OT {ot.numero} recibida.")
                return redirect(ot)
    else:
        inicial = {}
        cliente_id = request.GET.get("cliente")
        if cliente_id and cliente_id.isascii() and cliente_id.isdecimal() and len(cliente_id) <= 18 and Cliente.objects.filter(pk=cliente_id).exists():
            inicial["cliente"] = cliente_id
        cliente_form = ClienteForm(initial=inicial)
        ot_form = OTForm()
        formset = MaquinaItemFormSet()

    if not completa:
        formset.forms[0].fields["marca"].queryset = Marca.objects.annotate(
            usos=Count("maquina")
        ).order_by("-usos", "nombre")
        cliente_id = cliente_form["cliente"].value()
        maquina_id = formset.forms[0]["maquina"].value()
        for campo, valor in ((cliente_form.fields["cliente"], cliente_id),
                             (formset.forms[0].fields["maquina"], maquina_id)):
            clave = str(valor or "")
            campo.queryset = campo.queryset.filter(pk=clave) if (
                clave.isascii() and clave.isdecimal() and len(clave) <= 18
            ) else campo.queryset.none()
        fallas_catalogo = list(FallaFrecuente.objects.values_list("pk", "tipo_maquina"))
        return render(request, "taller/ot/recepcion_rapida.html", {
            "cliente_form": cliente_form, "ot_form": ot_form, "formset": formset,
            "foto_form": foto_form,
            "cliente_inicial": cliente_form.fields["cliente"].queryset.values(
                "id", "nombre", "rut", "telefono", "correo"
            ).first(),
            "fallas_por_tipo": {
                tipo: [str(pk) for pk, alcance in fallas_catalogo if not alcance or alcance == tipo]
                for tipo in TipoMaquina.values
            },
            "fallas_comunes": [str(pk) for pk, alcance in fallas_catalogo if not alcance],
        })
    ultima_ot = ItemOT.objects.filter(maquina=OuterRef("pk")).order_by(
        "-ot__fecha_recepcion", "-ot__numero"
    )
    return render(
        request,
        "taller/ot/recepcion.html",
        {
            "cliente_form": cliente_form, "ot_form": ot_form, "formset": formset,
            "servicios": {str(s.pk): {"nombre": s.nombre, "codigo": s.codigo, "tipo": s.tipo, "precio": s.precio_sugerido} for s in Servicio.objects.filter(activo=True)},
            "catalogo_packs": {
                str(p.pk): {"nombre": p.nombre, "tipo": p.tipo_maquina, "marca": p.marca_id,
                    "lineas": [{"codigo": l.codigo, "descripcion": l.descripcion, "tipo": l.tipo, "cantidad": str(l.cantidad), "precio": l.precio_efectivo} for l in p.lineas.all()]}
                for p in PackMantencion.objects.filter(activo=True).prefetch_related("lineas__servicio")
            },
            "catalogo_clientes": list(Cliente.objects.values("id", "nombre", "rut", "telefono")),
            "catalogo_maquinas": {
                str(m.pk): {"tipo": m.tipo, "marca": m.marca_id, "cliente": m.cliente_id,
                            "ultima": m.ultima.isoformat() if m.ultima else "", "ultima_ot": m.ultima_ot}
                for m in Maquina.objects.annotate(
                    ultima=Subquery(ultima_ot.values("ot__fecha_recepcion")[:1]),
                    ultima_ot=Subquery(ultima_ot.values("ot__numero")[:1]),
                )
            },
        },
    )


def _buscar_clientes(clientes, q, incluir_comuna=False):
    filtro = Q(nombre__icontains=q) | Q(correo__icontains=q)
    if incluir_comuna:
        filtro |= Q(comuna__icontains=q)
    identificador = "".join(c for c in q.upper() if c in "0123456789K")
    if identificador and all(c in "0123456789kK. -+()" for c in q):
        filtro |= Q(rut_busqueda__icontains=identificador) | Q(telefono_busqueda__icontains=identificador)
        clientes = clientes.alias(
            rut_busqueda=Replace("rut", Value("-"), Value("")),
            telefono_busqueda=Replace(Replace(Replace(Replace(Replace(
                "telefono", Value(" "), Value("")), Value("-"), Value("")),
                Value("+"), Value("")), Value("("), Value("")), Value(")"), Value("")),
        )
    return clientes.filter(filtro)


@login_required
def clientes_api(request):
    q = request.GET.get("q", "").strip()[:100]
    if not q:
        return JsonResponse({"clientes": []})
    clientes = _buscar_clientes(Cliente.objects.all(), q).order_by("nombre", "pk")[:8]
    return JsonResponse({"clientes": list(clientes.values("id", "nombre", "rut", "telefono", "correo"))})


@login_required
def maquinas_cliente_api(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)
    maquinas = cliente.maquinas.select_related("marca").annotate(visitas=Count("items"))
    return JsonResponse({"maquinas": [
        {"id": maquina.pk, "nombre": str(maquina), "visitas": maquina.visitas,
         "tipo": maquina.tipo, "serie": maquina.n_serie}
        for maquina in maquinas
    ]})


@login_required
def modelos_marca_api(request, pk):
    q = request.GET.get("q", "").strip()[:60]
    modelos = (Maquina.objects.filter(marca_id=pk, modelo__icontains=q)
               .exclude(modelo="").order_by("modelo").values_list("modelo", flat=True).distinct()[:12])
    return JsonResponse({"modelos": list(modelos)})


@login_required
def foto_recepcion(request, numero):
    foto = get_object_or_404(FotoRecepcion, ot__numero=numero)
    respuesta = HttpResponse(foto.contenido, content_type=f"image/{foto.formato}")
    respuesta["Cache-Control"] = "private, no-store"
    return respuesta


@login_required
@require_POST
def compartir_recepcion(request, numero):
    ahora = timezone.now()
    with transaction.atomic():
        ot = get_object_or_404(OT.objects.select_for_update().select_related("cliente"), numero=numero)
        enlace, _ = EnlaceRecepcion.objects.get_or_create(ot=ot, defaults={"vence": ahora + timedelta(days=30)})
        if enlace.vence <= ahora:
            enlace.token = uuid.uuid4()
            enlace.vence = ahora + timedelta(days=30)
            enlace.save(update_fields=["token", "vence"])
    url = reverse("taller:comprobante_recepcion", args=[enlace.token])
    telefono = ot.cliente.telefono_whatsapp
    if request.POST.get("whatsapp") and telefono:
        absoluta = request.build_absolute_uri(url)
        consulta = urlencode({"text": f"Hola, este es el comprobante de recepción de su OT {ot.numero}: {absoluta}"})
        return redirect(f"https://wa.me/{telefono}?{consulta}")
    return redirect(url)


def comprobante_recepcion(request, token):
    enlace = get_object_or_404(EnlaceRecepcion, token=token, vence__gt=timezone.now())
    ot = OT.objects.prefetch_related("items__maquina__marca").get(pk=enlace.ot_id)
    respuesta = render(request, "taller/comprobante_recepcion.html", {
        "ot": ot, "qr": qr_png(request.build_absolute_uri()),
    })
    respuesta["Cache-Control"] = "private, no-store"
    respuesta["X-Robots-Tag"] = "noindex, nofollow"
    respuesta["Referrer-Policy"] = "no-referrer"
    return respuesta


def qr_png(url):
    salida = BytesIO()
    qrcode.make(url).save(salida, format="PNG")
    return base64.b64encode(salida.getvalue()).decode("ascii")


@login_required
def etiquetas_ot(request, numero):
    ot = get_object_or_404(OT, numero=numero)
    etiquetas = [
        {"maquina": item.maquina, "qr": qr_png(request.build_absolute_uri(item.maquina.get_absolute_url()))}
        for item in ot.items.select_related("maquina__marca")
    ]
    return render(request, "taller/documentos/etiquetas_ot.html", {"ot": ot, "etiquetas": etiquetas})


@login_required
def valorizar(request, pk):
    """Líneas de una máquina de la OT, con los packs de mantención a un toque."""
    item = get_object_or_404(
        ItemOT.objects.select_related("ot", "maquina__marca", "maquina__cliente"), pk=pk
    )
    formset = LineaOTFormSet(instance=item)
    pack_form = AplicarPackForm(maquina=item.maquina)

    if request.method == "POST":
        if "aplicar_pack" in request.POST:
            pack_form = AplicarPackForm(request.POST, maquina=item.maquina)
            if pack_form.is_valid():
                pack = pack_form.cleaned_data["pack"]
                try:
                    cuantas = pack.aplicar_a(item, pack_form.cleaned_data.get("cantidad") or 1)
                except ValidationError as error:
                    pack_form.add_error(None, error)
                else:
                    messages.success(request, f"«{pack}»: {cuantas} línea(s) agregadas. Revisa los precios.")
                    return redirect("taller:valorizar", pk=item.pk)
        else:
            formset = LineaOTFormSet(request.POST, instance=item)
            if formset.is_valid():
                formset.save()
                messages.success(request, "Líneas guardadas.")
                return redirect(item.ot)

    return render(
        request,
        "taller/ot/valorizar.html",
        {
            "item": item,
            "formset": formset,
            "pack_form": pack_form,
            "packs": PackMantencion.para(item.maquina),
            "mano_de_obra": Servicio.objects.filter(activo=True, tipo=TipoLinea.MANO_OBRA)[:12],
            "servicios": {
                str(s.pk): {"nombre": s.nombre, "codigo": s.codigo, "tipo": s.tipo, "precio": s.precio_sugerido}
                for s in Servicio.objects.filter(activo=True)
            },
        },
    )


@login_required
def costos_ot(request, numero):
    exigir_costos(request.user)
    ot = get_object_or_404(OT, numero=numero)
    items = list(ot.items.select_related("maquina__marca"))
    if len(items) == 1:
        return redirect("taller:costos_item", pk=items[0].pk)
    return render(request, "taller/ot/costos_ot.html", {"ot": ot, "items": items})


@login_required
def costos_item(request, pk):
    exigir_costos(request.user)
    item = get_object_or_404(ItemOT.objects.select_related("ot", "maquina__marca"), pk=pk)

    def formularios(datos=None):
        return (
            CostosLineasFormSet(datos, instance=item, prefix="costos"),
            CostosAdicionalesFormSet(datos, instance=item, prefix="adicionales"),
            ConfirmarCostosForm(datos, initial={"completos": item.costos_confirmados}),
        )

    lineas, adicionales, confirmar = formularios()
    if request.method == "POST":
        with transaction.atomic():
            OT.objects.select_for_update().get(pk=item.ot_id)
            item = ItemOT.objects.select_for_update().select_related("ot", "maquina__marca").get(pk=pk)
            lineas, adicionales, confirmar = formularios(request.POST)
            validos = [form.is_valid() for form in (lineas, adicionales, confirmar)]
            if all(validos):
                costos = [f.cleaned_data.get("costo_unitario") for f in lineas.forms]
                costos += [f.cleaned_data.get("costo_unitario") for f in adicionales.forms if f.cleaned_data and not f.cleaned_data.get("DELETE") and (f.instance.pk or f.has_changed())]
                if confirmar.cleaned_data["completos"] and (not lineas.forms or any(c is None for c in costos)):
                    confirmar.add_error("completos", "Completa el costo de todas las líneas antes de confirmar. El cero debe ingresarse expresamente.")
                else:
                    lineas.save()
                    adicionales.save()
                    item.costos_confirmados = confirmar.cleaned_data["completos"]
                    item.save(update_fields=["costos_confirmados"])
                    ActividadEquipoOT.objects.create(item=item, usuario=request.user, accion=ActividadEquipoOT.Accion.COSTOS)
                    messages.success(request, "Costos guardados. La venta y los documentos emitidos se conservan.")
                    return redirect("taller:costos_item", pk=pk)
    return render(request, "taller/ot/costos_item.html", {"item": item, "lineas": lineas, "adicionales": adicionales, "confirmar": confirmar})


# --- Mantenedor de clientes ---------------------------------------------------

ESTADOS_OT_ACTIVA = (EstadoOT.RECIBIDA, EstadoOT.PRESUPUESTADA, EstadoOT.APROBADA, EstadoOT.LISTA)
SECCIONES_CLIENTE = {
    "resumen": "Resumen", "maquinas": "Máquinas", "ordenes": "Órdenes",
    "documentos": "Documentos", "actividad": "Actividad",
}


def exportar_clientes(clientes):
    respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = 'attachment; filename="clientes-taller.csv"'
    respuesta["Cache-Control"] = "private, no-store"
    respuesta.write("\ufeff")
    escritor = csv.writer(respuesta, delimiter=";")
    escritor.writerow(["Nombre", "RUT", "Teléfono", "Correo", "Comuna"])
    for fila in clientes.values_list("nombre", "rut", "telefono", "correo", "comuna").iterator():
        escritor.writerow([
            "'" + v if v and (v[0] in "\t\r\n" or v.lstrip().startswith(("=", "+", "-", "@"))) else v
            for v in fila
        ])
    return respuesta


@login_required
def cliente_lista(request):
    ultima = OT.objects.filter(cliente_id=OuterRef("pk")).order_by("-fecha_recepcion", "-numero")
    qs = Cliente.objects.annotate(
        n_maquinas=Count("maquinas", distinct=True), n_ots=Count("ots", distinct=True),
        n_activas=Count("ots", filter=Q(ots__estado__in=ESTADOS_OT_ACTIVA), distinct=True),
        ultima_ot=Max("ots__fecha_recepcion"),
        ultimo_numero=Subquery(ultima.values("numero")[:1]),
    )
    busqueda = request.GET.get("q", "").strip()[:120]
    comuna = request.GET.get("comuna", "").strip()[:80]
    actividad = request.GET.get("actividad", "")
    equipos = request.GET.get("equipos", "")
    orden = request.GET.get("orden", "")
    tamano = request.GET.get("filas", "10")
    if tamano not in {"10", "25", "50"}:
        tamano = "10"
    if busqueda:
        qs = _buscar_clientes(qs, busqueda, incluir_comuna=True)
    if comuna:
        qs = qs.filter(comuna=comuna)
    if actividad == "activos":
        qs = qs.filter(n_activas__gt=0)
    elif actividad == "sin_activas":
        qs = qs.filter(n_activas=0)
    if equipos == "con":
        qs = qs.filter(n_maquinas__gt=0)
    elif equipos == "sin":
        qs = qs.filter(n_maquinas=0)
    ordenes = {"nombre": ("nombre", "pk"), "ordenes": ("-n_ots", "nombre", "pk")}
    qs = qs.order_by(*ordenes.get(orden, (F("ultima_ot").desc(nulls_last=True), "nombre", "pk")))
    if request.method == "POST":
        ids = [int(v) for v in request.POST.getlist("cliente")[:50]
               if v.isascii() and v.isdecimal() and len(v) <= 18]
        if ids:
            return exportar_clientes(qs.filter(pk__in=ids))
        messages.error(request, "Selecciona al menos un cliente para exportar.")
        return redirect(reverse("taller:clientes") + f"?{request.GET.urlencode()}")
    if request.GET.get("exportar") == "1":
        return exportar_clientes(qs)
    pagina = Paginator(qs, int(tamano)).get_page(request.GET.get("p"))
    contexto = {"pagina": pagina, "q": busqueda, "comuna": comuna, "actividad": actividad,
                "equipos": equipos, "orden": orden, "filas": tamano}
    if request.headers.get("X-Taller-Partial") == "clientes":
        respuesta = render(request, "taller/parciales/_clientes_resultados.html", contexto)
        patch_vary_headers(respuesta, ["X-Taller-Partial"])
        return respuesta
    hoy = timezone.localdate()
    contexto.update({
        "comunas": Cliente.objects.exclude(comuna="").order_by("comuna").values_list("comuna", flat=True).distinct(),
        "total": Cliente.objects.count(),
        "activos": Cliente.objects.filter(ots__estado__in=ESTADOS_OT_ACTIVA).distinct().count(),
        "del_mes": Cliente.objects.filter(ots__fecha_recepcion__range=(hoy.replace(day=1), hoy)).distinct().count(),
        "nuevos": Cliente.objects.filter(creado__gte=timezone.now() - timedelta(days=30)).count(),
    })
    respuesta = render(request, "taller/clientes/cliente_lista.html", contexto)
    patch_vary_headers(respuesta, ["X-Taller-Partial"])
    return respuesta


@login_required
def cliente_detalle(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)
    seccion = request.GET.get("seccion", "resumen")
    if seccion not in SECCIONES_CLIENTE:
        seccion = "resumen"
    ordenes = cliente.ots.order_by("-fecha_recepcion", "-numero")
    contexto = {
        "cliente": cliente, "seccion": seccion, "secciones": SECCIONES_CLIENTE,
        "n_maquinas": cliente.maquinas.count(), "n_ots": ordenes.count(),
        "n_activas": ordenes.filter(estado__in=ESTADOS_OT_ACTIVA).count(),
        "ultima": ordenes.first(),
    }
    if seccion in ("resumen", "maquinas"):
        contexto["maquinas"] = Paginator(
            cliente.maquinas.select_related("marca").annotate(visitas=Count("items"))
            .order_by("tipo", "modelo", "pk"), 15
        ).get_page(request.GET.get("p") if seccion == "maquinas" else 1)
    if seccion in ("resumen", "ordenes"):
        consulta = ordenes.prefetch_related("items__maquina__marca")
        if seccion == "ordenes" and request.GET.get("estado") == "activas":
            consulta = consulta.filter(estado__in=ESTADOS_OT_ACTIVA)
        contexto["ots"] = consulta[:5] if seccion == "resumen" else Paginator(
            consulta, 15
        ).get_page(request.GET.get("p"))
    if seccion == "documentos":
        contexto["documentos"] = Paginator(
            DocumentoOT.objects.filter(ot__cliente=cliente).select_related("ot").defer("pdf", "datos"), 15
        ).get_page(request.GET.get("p"))
    if seccion == "actividad":
        contexto["actividad"] = Paginator(
            EventoEstado.objects.filter(ot__cliente=cliente).select_related("ot", "usuario").order_by("-fecha", "-pk"), 20
        ).get_page(request.GET.get("p"))
        etiquetas = dict(EstadoOT.choices)
        for evento in contexto["actividad"]:
            evento.etiqueta = etiquetas.get(evento.estado_nuevo, evento.estado_nuevo)
    return render(request, "taller/clientes/cliente_detalle.html", contexto)


@login_required
def cliente_nuevo(request):
    form = ClienteModelForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cliente = form.save()
        _avisar_cliente_parecido(request, cliente)
        messages.success(request, f"Cliente «{cliente}» creado.")
        return redirect(cliente_url(cliente))
    return _form_simple(
        request,
        titulo="Nuevo cliente",
        form=form,
        volver=reverse("taller:clientes"),
        boton="Crear cliente",
    )


def _avisar_cliente_parecido(request, cliente):
    def normalizar(nombre):
        letras = unicodedata.normalize("NFKD", nombre.casefold())
        return "".join(c for c in letras if c.isalnum())

    nombre = normalizar(cliente.nombre)
    if len(nombre) < 5:
        return
    for otro in Cliente.objects.exclude(pk=cliente.pk).only("nombre").iterator():
        parecido = SequenceMatcher(None, nombre, normalizar(otro.nombre)).ratio()
        if parecido >= 0.92:
            messages.warning(request, f"Revisa si «{otro.nombre}» corresponde al mismo cliente.")
            break


@login_required
def cliente_editar(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)
    form = ClienteModelForm(request.POST or None, instance=cliente)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Cliente actualizado.")
        return redirect(cliente_url(cliente))
    return _form_simple(
        request,
        titulo="Editar cliente",
        subtitulo=str(cliente),
        form=form,
        volver=cliente_url(cliente),
        extra={"eliminar": reverse("taller:cliente_eliminar", args=[cliente.pk])},
    )


@login_required
def cliente_eliminar(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)
    if request.method == "POST":
        try:
            cliente.delete()
        except ProtectedError:
            messages.error(
                request,
                "No se puede borrar: el cliente tiene máquinas u órdenes registradas.",
            )
            return redirect(cliente_url(cliente))
        messages.success(request, f"Cliente «{cliente}» eliminado.")
        return redirect("taller:clientes")
    return render(
        request,
        "taller/comunes/confirmar.html",
        {
            "titulo": f"¿Eliminar a {cliente}?",
            "detalle": "Solo se puede si no tiene máquinas ni órdenes de trabajo.",
            "volver": cliente_url(cliente),
        },
    )


def cliente_url(cliente):
    return reverse("taller:cliente", args=[cliente.pk])


@login_required
def maquina_nueva(request, cliente_pk):
    cliente = get_object_or_404(Cliente, pk=cliente_pk)
    form = MaquinaModelForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        maquina = form.save(commit=False)
        maquina.cliente = cliente
        maquina.save()
        messages.success(request, f"Máquina «{maquina}» agregada.")
        return redirect(cliente_url(cliente))
    return _form_simple(
        request,
        titulo="Nueva máquina",
        subtitulo=str(cliente),
        form=form,
        volver=cliente_url(cliente),
        boton="Agregar máquina",
    )


@login_required
def maquina_editar(request, pk):
    maquina = get_object_or_404(Maquina.objects.select_related("cliente"), pk=pk)
    form = MaquinaModelForm(request.POST or None, instance=maquina)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Máquina actualizada.")
        return redirect(maquina)
    return _form_simple(
        request,
        titulo="Editar máquina",
        subtitulo=f"{maquina} · {maquina.cliente}",
        form=form,
        volver=maquina.get_absolute_url(),
        extra={"eliminar": reverse("taller:maquina_eliminar", args=[maquina.pk])},
    )


@login_required
def maquina_eliminar(request, pk):
    maquina = get_object_or_404(Maquina.objects.select_related("cliente"), pk=pk)
    if request.method == "POST":
        try:
            maquina.delete()
        except ProtectedError:
            messages.error(
                request, "No se puede borrar: la máquina aparece en órdenes de trabajo."
            )
            return redirect(maquina)
        messages.success(request, "Máquina eliminada.")
        return redirect(cliente_url(maquina.cliente))
    return render(
        request,
        "taller/comunes/confirmar.html",
        {
            "titulo": f"¿Eliminar {maquina}?",
            "detalle": "Solo se puede si no aparece en ninguna orden de trabajo.",
            "volver": maquina.get_absolute_url(),
        },
    )


@login_required
def maquina_detalle(request, codigo):
    """Destino del QR pegado en la máquina: ficha e historial."""
    maquina = get_object_or_404(
        Maquina.objects.select_related("cliente", "marca"), codigo=codigo
    )
    return render(
        request,
        "taller/clientes/maquina.html",
        {"maquina": maquina, "historial": maquina.historial()},
    )


# --- Maestros -----------------------------------------------------------------


@login_required
def maestros(request):
    return render(
        request,
        "taller/catalogos/maestros.html",
        {
            "n_marcas": Marca.objects.count(),
            "n_servicios": Servicio.objects.filter(activo=True, tipo=TipoLinea.MANO_OBRA).count(),
            "n_repuestos": Servicio.objects.filter(activo=True, tipo=TipoLinea.REPUESTO).count(),
            "n_clientes": Cliente.objects.count(),
            "n_packs": PackMantencion.objects.filter(activo=True).count(),
        },
    )


@login_required
def fallas_catalogo(request):
    return render(request, "taller/catalogos/fallas.html", {"fallas": FallaFrecuente.objects.all()})


@login_required
def falla_form(request, pk=None):
    falla = get_object_or_404(FallaFrecuente, pk=pk) if pk is not None else None
    form = FallaFrecuenteForm(request.POST or None, instance=falla)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Falla frecuente guardada.")
        return redirect("taller:fallas_catalogo")
    return _form_simple(
        request, titulo="Editar falla frecuente" if falla else "Nueva falla frecuente",
        form=form, volver=reverse("taller:fallas_catalogo"),
        plantilla="taller/catalogos/form_simple.html",
    )


@login_required
def marca_lista(request):
    """Lista y alta en la misma pantalla: el catálogo es de una sola columna."""
    form = MarcaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Marca agregada.")
        return redirect("taller:marcas")
    return render(
        request,
        "taller/catalogos/marca_lista.html",
        {"form": form, "marcas": Marca.objects.annotate(n=Count("maquina"))},
    )


@login_required
def marca_editar(request, pk):
    marca = get_object_or_404(Marca, pk=pk)
    form = MarcaForm(request.POST or None, instance=marca)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Marca actualizada.")
        return redirect("taller:marcas")
    return _form_simple(
        request,
        titulo="Editar marca",
        form=form,
        volver=reverse("taller:marcas"),
        extra={"eliminar": reverse("taller:marca_eliminar", args=[marca.pk])},
        plantilla="taller/catalogos/form_simple.html",
    )


@login_required
def marca_eliminar(request, pk):
    marca = get_object_or_404(Marca, pk=pk)
    if request.method == "POST":
        try:
            marca.delete()
        except ProtectedError:
            messages.error(request, "No se puede borrar: hay máquinas o packs con esa marca.")
            return redirect("taller:marcas")
        messages.success(request, "Marca eliminada.")
        return redirect("taller:marcas")
    return render(
        request,
        "taller/comunes/confirmar.html",
        {
            "titulo": f"¿Eliminar la marca {marca}?",
            "detalle": "Solo se puede si ninguna máquina ni pack la usa.",
            "volver": reverse("taller:marcas"),
        },
    )


@login_required
def servicio_lista(request):
    busqueda = request.GET.get("q", "").strip()
    tipo = request.GET.get("tipo", "")
    if tipo not in TipoLinea.values:
        tipo = ""
    servicios = Servicio.objects.order_by("tipo", "nombre", "pk")
    if tipo:
        servicios = servicios.filter(tipo=tipo)
    for termino in busqueda.split()[:12]:
        servicios = servicios.filter(Q(nombre__icontains=termino) | Q(codigo__icontains=termino))
    pagina = Paginator(servicios, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "taller/catalogos/servicio_lista.html",
        {"servicios": pagina, "pagina": pagina, "busqueda": busqueda, "tipo": tipo},
    )


@login_required
def servicio_nuevo(request):
    tipo = request.GET.get("tipo")
    filtrado = tipo in TipoLinea.values
    volver = reverse("taller:servicios", query={"tipo": tipo} if filtrado else None)
    form = ServicioForm(request.POST or None, initial={"tipo": tipo} if filtrado else None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Servicio agregado.")
        return redirect(volver)
    return _form_simple(
        request,
        titulo="Nuevo repuesto" if tipo == TipoLinea.REPUESTO else "Nuevo servicio",
        subtitulo="Línea frecuente con precio sugerido",
        form=form,
        volver=volver,
        plantilla="taller/catalogos/form_simple.html",
    )


@login_required
def servicio_editar(request, pk):
    servicio = get_object_or_404(Servicio, pk=pk)
    form = ServicioForm(request.POST or None, instance=servicio)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Servicio actualizado.")
        return redirect("taller:servicios")
    return _form_simple(
        request,
        titulo="Editar servicio",
        form=form,
        volver=reverse("taller:servicios"),
        plantilla="taller/catalogos/form_simple.html",
    )


@login_required
def pack_lista(request):
    packs = PackMantencion.objects.select_related("marca").prefetch_related("lineas__servicio")
    return render(request, "taller/catalogos/pack_lista.html", {"packs": packs})


@login_required
def pack_form(request, pk=None):
    """Alta y edición de un pack con sus líneas en la misma pantalla."""
    pack = get_object_or_404(PackMantencion, pk=pk) if pk else None
    form = PackForm(request.POST or None, instance=pack)
    formset = PackLineaFormSet(request.POST or None, instance=pack)
    if request.method == "POST" and form.is_valid():
        guardado = form.save()
        formset.instance = guardado
        if formset.is_valid():
            formset.save()
            messages.success(request, f"Pack «{guardado}» guardado.")
            return redirect("taller:packs")
        if pack is None:
            # El pack recién creado existe, pero las líneas no: no dejar basura.
            guardado.delete()
    return render(
        request,
        "taller/catalogos/pack_form.html",
        {
            "pack": pack,
            "form": form,
            "formset": formset,
            "servicios": {
                str(s.pk): {"nombre": s.nombre, "codigo": s.codigo, "tipo": s.tipo, "precio": s.precio_sugerido}
                for s in Servicio.objects.filter(activo=True)
            },
        },
    )


@login_required
def pack_eliminar(request, pk):
    pack = get_object_or_404(PackMantencion, pk=pk)
    if request.method == "POST":
        pack.delete()
        messages.success(request, "Pack eliminado.")
        return redirect("taller:packs")
    return render(
        request,
        "taller/comunes/confirmar.html",
        {
            "titulo": f"¿Eliminar el pack «{pack}»?",
            "detalle": "Las OT que ya lo usaron no se tocan: las líneas se copiaron.",
            "volver": reverse("taller:packs"),
        },
    )


@login_required
def documento_previa(request, numero):
    ot = get_object_or_404(OT.objects.select_related("cliente"), numero=numero)
    tipo = request.POST.get("tipo") if request.method == "POST" else request.GET.get("tipo", TipoDocumento.PRESUPUESTO)
    if tipo not in TipoDocumento.values:
        tipo = TipoDocumento.PRESUPUESTO
    form = EmitirDocumentoForm(request.POST if request.method == "POST" else None, initial={"tipo": tipo, "codigo": uuid.uuid4()})
    if request.method == "POST" and form.is_valid():
        try:
            doc = emitir_documento(ot.pk, form.cleaned_data["tipo"], form.cleaned_data["codigo"])
        except (ValidationError, PDFNoDisponible) as error:
            form.add_error(None, error if isinstance(error, ValidationError) else str(error))
        else:
            return redirect("taller:documento", codigo=doc.codigo)
    datos = preparar_documento(ot, tipo)
    html_previa = render_to_string("taller/documentos/pdf.html", {"d": datos})
    return render(request, "taller/documentos/previa.html", {"ot": ot, "d": datos, "form": form, "tipos": TipoDocumento.choices, "html_previa": html_previa})


@login_required
def documento_detalle(request, codigo):
    doc = get_object_or_404(DocumentoOT.objects.select_related("ot"), codigo=codigo)
    return render(request, "taller/documentos/emitido.html", {"doc": doc, "d": doc.datos})


@login_required
@xframe_options_sameorigin
def documento_pdf(request, codigo):
    doc = get_object_or_404(DocumentoOT, codigo=codigo)
    respuesta = HttpResponse(bytes(doc.pdf), content_type="application/pdf")
    disposicion = "attachment" if request.GET.get("descargar") == "1" else "inline"
    nombre = f"{doc.tipo}-OT-{doc.datos['numero']}-v{doc.version}.pdf"
    respuesta["Content-Disposition"] = f'{disposicion}; filename="{nombre}"'
    respuesta["Cache-Control"] = "private, no-store"
    respuesta["X-Content-Type-Options"] = "nosniff"
    return respuesta
