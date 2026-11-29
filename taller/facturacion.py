"""Reglas del módulo de facturación: qué OT se pueden facturar y cómo se arma el documento."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch

from .models import (Cliente, DocumentoTributario, EstadoDTE, EstadoOT, ItemOT, LineaOT,
                     OT, TipoDTE)

LARGO_NOMBRE_ITEM = 80  # NmbItem del DTE
MAX_LINEAS = 60         # líneas de detalle por documento


def _ots_con_lineas(qs):
    return qs.select_related("cliente").prefetch_related(
        Prefetch("items", queryset=ItemOT.objects.select_related("maquina__marca").prefetch_related(
            Prefetch("lineas", queryset=LineaOT.objects.order_by("orden", "id")))),
        "documentos_tributarios",
    )


def en_documento_vigente(ot):
    """Documento (borrador o emitido) que ya incluye esta OT, si existe."""
    return next(iter(ot.documentos_tributarios.all()), None)


def por_facturar():
    """OT entregadas sin documento, agrupadas por cliente.

    Las que ya están en un borrador se muestran aparte con su enlace, para no
    armar dos documentos con la misma OT.
    """
    ots = _ots_con_lineas(OT.objects.filter(estado=EstadoOT.ENTREGADA)).order_by("cliente__nombre", "numero")
    grupos = {}
    for ot in ots:
        grupo = grupos.setdefault(ot.cliente_id, {"cliente": ot.cliente, "ots": [], "neto": 0})
        ot.borrador = en_documento_vigente(ot)
        ot.montos = ot.resumen
        ot.maquinas = ", ".join(str(item.maquina) for item in ot.items.all())
        grupo["ots"].append(ot)
        if not ot.borrador:
            grupo["neto"] += ot.montos["neto"]
    return list(grupos.values())


def armar_detalle(ots):
    """Copia las líneas valorizadas de las OT al formato del detalle del DTE."""
    detalle = []
    for ot in ots:
        for item in ot.items.all():
            for linea in item.lineas.all():
                detalle.append({
                    "ot": ot.numero,
                    "maquina": str(item.maquina),
                    "tipo": linea.tipo,
                    "codigo": linea.codigo,
                    "nombre": linea.descripcion[:LARGO_NOMBRE_ITEM],
                    "cantidad": str(linea.cantidad.normalize()),
                    "precio": linea.valor_unitario,
                    "monto": linea.valor,
                })
    return detalle


def validar_ots(ots):
    if not ots:
        raise ValidationError("Selecciona al menos una OT.")
    clientes = {ot.cliente_id for ot in ots}
    if len(clientes) > 1:
        raise ValidationError("Un documento es para un solo cliente: selecciona OT del mismo cliente.")
    errores = []
    for ot in ots:
        if ot.estado != EstadoOT.ENTREGADA:
            errores.append(f"OT {ot.numero} no está entregada.")
        elif en_documento_vigente(ot):
            errores.append(f"OT {ot.numero} ya está en otro documento.")
        elif not any(item.lineas.all() for item in ot.items.all()):
            errores.append(f"OT {ot.numero} no tiene líneas valorizadas.")
        elif ot.tiene_pendientes:
            errores.append(f"OT {ot.numero} tiene precios por definir.")
    if errores:
        raise ValidationError(errores)


def tipo_sugerido(cliente):
    """Factura si el cliente tiene RUT y giro (empresa); si no, boleta."""
    return TipoDTE.FACTURA if cliente.rut and cliente.giro else TipoDTE.BOLETA


@transaction.atomic
def crear_borrador(numeros, usuario):
    ots = list(_ots_con_lineas(OT.objects.select_for_update().filter(numero__in=numeros))
               .order_by("numero"))
    if len(ots) != len(set(numeros)):
        raise ValidationError("Alguna de las OT seleccionadas no existe.")
    validar_ots(ots)
    cliente = ots[0].cliente
    detalle = armar_detalle(ots)
    if len(detalle) > MAX_LINEAS:
        raise ValidationError(f"El documento tendría {len(detalle)} líneas; el máximo es {MAX_LINEAS}. "
                              "Separa las OT en más de un documento.")
    doc = DocumentoTributario(
        tipo=tipo_sugerido(cliente), cliente=cliente, creado_por=usuario,
        receptor_rut=cliente.rut,
        receptor_razon_social=(cliente.razon_social or cliente.nombre)[:100],
        receptor_giro=cliente.giro[:40],
        receptor_direccion=cliente.direccion[:70],
        receptor_comuna=cliente.comuna[:20],
        detalle=detalle,
        descuento=sum(ot.descuento for ot in ots),
    )
    doc.calcular_montos()
    doc.save()
    doc.ots.set(ots)
    return doc


@transaction.atomic
def registrar_manual(doc, folio, fecha, usuario):
    """Registra un borrador como emitido en el facturador del SII y marca las OT facturadas."""
    if not doc.es_borrador:
        raise ValidationError("Este documento ya fue registrado.")
    faltan = doc.faltantes_receptor()
    if faltan:
        raise ValidationError("Para una factura faltan: " + ", ".join(faltan) + ".")
    if DocumentoTributario.objects.filter(tipo=doc.tipo, folio=folio).exclude(pk=doc.pk).exists():
        raise ValidationError(f"Ya existe una {doc.get_tipo_display().lower()} con folio {folio}.")
    doc.folio, doc.fecha_emision, doc.estado = folio, fecha, EstadoDTE.REGISTRADO
    doc.save()
    for ot in doc.ots.select_for_update():
        if ot.estado != EstadoOT.FACTURADA:
            ot.estado = EstadoOT.FACTURADA
            ot._usuario_cambio = usuario
            ot.save(update_fields=["estado", "modificado"])
    _completar_cliente(doc)
    return doc


def _completar_cliente(doc):
    """Guarda en la ficha del cliente los datos de factura que no tenía."""
    cliente = Cliente.objects.get(pk=doc.cliente_id)
    cambios = []
    for campo, valor in (("razon_social", doc.receptor_razon_social), ("giro", doc.receptor_giro),
                         ("direccion", doc.receptor_direccion), ("comuna", doc.receptor_comuna)):
        if valor and not getattr(cliente, campo):
            setattr(cliente, campo, valor)
            cambios.append(campo)
    if cambios:
        cliente.save(update_fields=cambios)
