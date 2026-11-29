from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import facturacion
from .forms import DocumentoTributarioForm, RegistroManualForm
from .models import DocumentoTributario, EstadoDTE


def _mensajes_error(request, error):
    for texto in error.messages:
        messages.error(request, texto)


@login_required
def facturacion_lista(request):
    grupos = facturacion.por_facturar()
    documentos = (DocumentoTributario.objects.select_related("cliente")
                  .prefetch_related("ots")[:30])
    return render(request, "taller/facturacion/lista.html", {
        "grupos": grupos,
        "n_por_facturar": sum(1 for g in grupos for ot in g["ots"] if not ot.borrador),
        "documentos": documentos,
    })


@login_required
@require_POST
def facturacion_preparar(request):
    numeros = [int(n) for n in request.POST.getlist("ot") if n.isdigit()]
    try:
        doc = facturacion.crear_borrador(numeros, request.user)
    except ValidationError as error:
        _mensajes_error(request, error)
        return redirect("taller:facturacion")
    return redirect("taller:documento_tributario", pk=doc.pk)


@login_required
def documento_tributario(request, pk):
    doc = get_object_or_404(DocumentoTributario.objects.select_related("cliente"), pk=pk)
    form = DocumentoTributarioForm(instance=doc)
    registro = RegistroManualForm(initial={"fecha_emision": timezone.localdate()})
    if request.method == "POST":
        if not doc.es_borrador:
            messages.error(request, "Un documento registrado no se modifica.")
            return redirect("taller:documento_tributario", pk=doc.pk)
        accion = request.POST.get("accion")
        if accion == "descartar":
            doc.delete()
            messages.success(request, "Borrador descartado. Las OT vuelven a Por facturar.")
            return redirect("taller:facturacion")
        if accion == "guardar":
            form = DocumentoTributarioForm(request.POST, instance=doc)
            if form.is_valid():
                form.save()
                messages.success(request, "Datos del documento guardados.")
                return redirect("taller:documento_tributario", pk=doc.pk)
        elif accion == "registrar":
            registro = RegistroManualForm(request.POST)
            if registro.is_valid():
                try:
                    facturacion.registrar_manual(doc, registro.cleaned_data["folio"],
                                                 registro.cleaned_data["fecha_emision"], request.user)
                except ValidationError as error:
                    _mensajes_error(request, error)
                else:
                    messages.success(request, f"{doc} registrado. Las OT quedaron facturadas.")
                    return redirect("taller:documento_tributario", pk=doc.pk)
    return render(request, "taller/facturacion/documento.html", {
        "doc": doc, "form": form, "registro": registro,
        "ots": doc.ots.order_by("numero"), "faltantes": doc.faltantes_receptor(),
        "EstadoDTE": EstadoDTE,
    })
