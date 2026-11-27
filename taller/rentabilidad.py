"""Rentabilidad neta de la misma OT, sin almacenar totales ni inferir costos."""
from decimal import Decimal, ROUND_HALF_UP


def resumen_rentabilidad(ot):
    items = list(ot.items.all())
    detalle = [(item, list(item.lineas.all())) for item in items]
    lineas = [linea for _, filas in detalle for linea in filas]
    adicionales = [costo for item in items for costo in item.costos_adicionales.all()]
    venta_pendiente = not lineas or any(not filas for _, filas in detalle) or any(linea.valor_unitario is None for linea in lineas)
    costo_pendiente = not items or any(not item.costos_confirmados or not filas for item, filas in detalle)
    costo_pendiente = costo_pendiente or any(linea.costo_unitario is None for linea in lineas + adicionales)
    venta = sum(linea.valor for linea in lineas) - ot.descuento
    venta_pendiente = venta_pendiente or venta < 0
    costo = sum(
        int((Decimal(linea.cantidad) * linea.costo_unitario).quantize(Decimal("1"), ROUND_HALF_UP))
        for linea in lineas + adicionales if linea.costo_unitario is not None
    )
    utilidad = None if costo_pendiente or venta_pendiente else venta - costo
    margen = None
    if utilidad is not None and venta > 0:
        margen = (Decimal(utilidad) / venta * 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
    estado = "pendiente" if utilidad is None else "positivo" if utilidad > 0 else "negativo" if utilidad < 0 else "neutro"
    return {
        "venta": None if venta_pendiente else venta,
        "costo": None if costo_pendiente else costo,
        "utilidad": utilidad, "margen": margen, "estado": estado,
        "costo_pendiente": costo_pendiente, "venta_pendiente": venta_pendiente,
        "presupuesto": ot.tipo == "presupuesto",
    }
