"""Vista previa y emisión: precios copiados, documentos inmutables, sin inventario."""
import os
from decimal import Decimal, ROUND_HALF_UP
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.template.loader import render_to_string
from django.utils import timezone

from .models import DocumentoOT, ItemOT, LineaOT, OT, TipoDocumento


class PDFNoDisponible(Exception):
    pass


TALLER_DEMO = {
    "nombre": "Taller Agroforestal · DEMOSTRACIÓN",
    "rut": "00.000.000-0",
    "direccion": "Dirección de ejemplo, Santiago",
    "telefono": "000 000 000",
    "correo": "taller@example.com",
}


def preparar_documento(ot, tipo):
    if tipo not in TipoDocumento.values:
        raise ValidationError("Tipo de documento inválido.")
    errores = []
    taller = dict(settings.TALLER)
    if settings.DEBUG and ot.observaciones.startswith("EJEMPLO · ") and ot.cliente.nombre.startswith("EJEMPLO · "):
        taller = TALLER_DEMO.copy()
    if not all(taller.get(campo, "").strip() for campo in ("nombre", "rut", "direccion", "telefono")):
        errores.append("Completa los datos del taller: nombre, RUT, dirección y teléfono.")
    maquinas = []
    items = list(ot.items.select_related("maquina__marca").prefetch_related("lineas__pack_aplicado", "packs_aplicados"))
    if not items:
        errores.append("Agrega al menos una máquina.")
    for item in items:
        lineas = list(item.lineas.all())
        if not lineas:
            errores.append(f"{item.maquina}: agrega al menos una línea.")
        bloques = []
        for clase, titulo in (("repuesto", "Repuestos"), ("mano_obra", "Servicios / mano de obra")):
            filas = []
            for linea in lineas:
                if linea.tipo != clase:
                    continue
                if linea.valor_unitario is None:
                    errores.append(f"{item.maquina}: «{linea.descripcion}» tiene el precio por definir.")
                try:
                    linea.full_clean()
                except ValidationError as error:
                    errores.extend(error.messages)
                filas.append({
                    "codigo": linea.codigo, "descripcion": linea.descripcion,
                    "cantidad": str(linea.cantidad), "unitario": linea.valor_unitario,
                    "subtotal": linea.valor if linea.valor_unitario is not None else None,
                    "pack": linea.pack_aplicado.nombre if linea.pack_aplicado_id else "",
                    "procedencia": linea.get_procedencia_display() if clase == "repuesto" else "",
                })
            bloques.append({"titulo": titulo, "lineas": filas, "subtotal": sum(f["subtotal"] or 0 for f in filas)})
        if any(l.tipo not in ("repuesto", "mano_obra") for l in lineas):
            errores.append(f"{item.maquina}: hay líneas con tipo inválido.")
        packs = []
        for pack in item.packs_aplicados.all():
            componentes = [l for l in lineas if l.pack_aplicado_id == pack.pk]
            if componentes:
                subtotal = sum(l.valor for l in componentes)
                unitario = int((Decimal(subtotal) / pack.cantidad).quantize(Decimal("1"), ROUND_HALF_UP))
                packs.append({"codigo": pack.codigo, "nombre": pack.nombre, "descripcion": pack.descripcion, "cantidad": str(pack.cantidad), "unitario": unitario, "subtotal": subtotal})
        maquinas.append({
            "nombre": str(item.maquina), "serie": item.maquina.n_serie,
            "falla": item.falla_reportada, "bloques": bloques, "packs": packs,
            "subtotal": sum(l.valor for l in lineas),
        })
    try:
        ot.validar_importes()
    except ValidationError as error:
        errores.extend(error.messages)
    resumen = ot.resumen
    if resumen["saldo"] < 0:
        errores.append("El abono supera el total del documento.")
    return {
        "tipo": tipo, "titulo": TipoDocumento(tipo).label, "numero": ot.numero,
        "fecha": timezone.localtime().strftime("%d-%m-%Y %H:%M"),
        "recepcion": ot.fecha_recepcion.strftime("%d-%m-%Y"),
        "taller": taller,
        "cliente": {campo: getattr(ot.cliente, campo) for campo in ("nombre", "rut", "telefono", "correo", "direccion", "comuna")},
        "maquinas": maquinas, "observaciones": ot.observaciones,
        "totales": resumen, "errores": list(dict.fromkeys(errores)),
        "version": None, "borrador": True,
    }


def renderizar_pdf(datos):
    if os.name == "nt" and settings.DEBUG and not os.environ.get("WEASYPRINT_DLL_DIRECTORIES"):
        runtime = settings.BASE_DIR / ".venv/weasyprint-runtime/onedir/weasyprint/_internal"
        if (runtime / "libgobject-2.0-0.dll").is_file():
            os.environ["WEASYPRINT_DLL_DIRECTORIES"] = str(runtime)
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as error:
        raise PDFNoDisponible("No se pudo iniciar WeasyPrint. Revisa su instalación y las bibliotecas del sistema.") from error

    def sin_recursos_externos(url, **kwargs):
        raise ValueError("El documento no utiliza recursos externos.")

    html = render_to_string("taller/documentos/pdf.html", {"d": datos})
    return HTML(string=html, url_fetcher=sin_recursos_externos).write_pdf()


@transaction.atomic
def emitir_documento(ot_id, tipo, codigo):
    ot = OT.objects.select_for_update().select_related("cliente").get(pk=ot_id)
    existente = DocumentoOT.objects.filter(codigo=codigo).first()
    if existente:
        if existente.ot_id != ot.pk or existente.tipo != tipo:
            raise ValidationError("Este identificador ya corresponde a otro documento.")
        return existente
    # Bloquea el detalle mientras se prepara y conserva la versión.
    list(ItemOT.objects.select_for_update().filter(ot=ot).values_list("pk", flat=True))
    list(LineaOT.objects.select_for_update().filter(item__ot=ot).values_list("pk", flat=True))
    datos = preparar_documento(ot, tipo)
    if datos["errores"]:
        raise ValidationError(datos["errores"])
    version = (ot.documentos.filter(tipo=tipo).aggregate(n=Max("version"))["n"] or 0) + 1
    datos.update(version=version, borrador=False)
    pdf = renderizar_pdf(datos)
    return DocumentoOT.objects.create(ot=ot, tipo=tipo, codigo=codigo, version=version, datos=datos, pdf=pdf)
