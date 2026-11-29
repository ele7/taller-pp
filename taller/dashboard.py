"""Indicadores de rentabilidad a partir de las OT y su historial de estados."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Count, Q
from django.utils import timezone

from .models import OT, EstadoOT, TipoLinea
from .rentabilidad import resumen_rentabilidad

DIAS_LISTA_ALERTA = 15
MIN_OT_GRAFICOS = 5       # entregadas mínimas para mostrar gráficos
MIN_OT_TIEMPOS = 3        # OT con historial mínimas para tiempos
MESES_GRAFICO = 6

ENTREGADA = EstadoOT.ENTREGADA
LISTA = EstadoOT.LISTA
APROBADA = EstadoOT.APROBADA
PRESUPUESTADA = EstadoOT.PRESUPUESTADA
RECHAZADA = EstadoOT.RECHAZADA
FACTURADA = EstadoOT.FACTURADA
# Una OT facturada ya fue entregada: cuenta como venta cerrada.
CERRADAS = (ENTREGADA, FACTURADA)

MESES = ["ene", "feb", "mar", "abr", "may", "jun",
         "jul", "ago", "sep", "oct", "nov", "dic"]


def _dec(valor):
    return Decimal(str(valor or 0))


@dataclass
class Montos:
    venta: Decimal
    costo: Decimal
    margen: Decimal | None
    venta_rep: Decimal
    costo_rep: Decimal
    venta_mo: Decimal
    costo_mo: Decimal
    pendiente: bool


def montos(ot):
    r = resumen_rentabilidad(ot)
    venta = _dec(r["venta"])
    costo = _dec(r["costo"])
    margen = r["utilidad"]
    venta_rep = costo_rep = costo_mo = Decimal(0)
    if margen is not None:
        for item in ot.items.all():
            for linea in item.lineas.all():
                importe = (linea.cantidad * linea.costo_unitario).quantize(Decimal(1), rounding=ROUND_HALF_UP)
                if linea.tipo == TipoLinea.REPUESTO:
                    venta_rep += linea.valor
                    costo_rep += importe
                else:
                    costo_mo += importe
            for adicional in item.costos_adicionales.all():
                importe = (adicional.cantidad * adicional.costo_unitario).quantize(Decimal(1), rounding=ROUND_HALF_UP)
                if adicional.categoria in {"material", "repuesto"}:
                    costo_rep += importe
                else:
                    costo_mo += importe
        bruto = venta + ot.descuento
        if bruto:
            venta_rep = (venta_rep * venta / bruto).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return Montos(venta, costo, _dec(margen) if margen is not None else None,
                  venta_rep, costo_rep, venta - venta_rep, costo_mo,
                  r["costo_pendiente"])


def tipo_maquinas(ot):
    tipos = {item.maquina.get_tipo_display() for item in ot.items.all()}
    if not tipos:
        return "Sin máquina"
    return tipos.pop() if len(tipos) == 1 else "Varias"


def numero(ot):
    return ot.numero


def url_ot(ot):
    return ot.get_absolute_url()


def primera_fecha(ot, estado):
    """Primera vez que la OT entró a `estado`, según EventoEstado."""
    for ev in ot.eventos_estado.all():  # ordenados por fecha (Meta.ordering)
        if ev.estado_nuevo == estado:
            return timezone.localdate(ev.fecha)
    return None


def fecha_entrega(ot):
    """Fecha de entrega; si la OT se facturó sin pasar por Entregada, la de facturación."""
    return primera_fecha(ot, ENTREGADA) or primera_fecha(ot, FACTURADA)


def fecha_lista(ot):
    return timezone.localdate(ot.lista_desde) if ot.lista_desde else primera_fecha(ot, LISTA)


def saldo(ot):
    return ot.resumen["saldo"]


# ------------------------------ formato ------------------------------

def clp(n):
    return "$" + f"{int(round(n)):,}".replace(",", ".")


def corto(n):
    n = float(n)
    signo = "-" if n < 0 else ""
    n = abs(n)
    if n >= 1_000_000:
        return f"{signo}${n / 1_000_000:.1f}M".replace(".", ",")
    if n >= 1_000:
        return f"{signo}${n / 1_000:.0f}k"
    return f"{signo}${n:.0f}"


def _pct(parte, total):
    return round(float(parte) * 100 / float(total)) if total else 0


def _barras(filas, clave):
    """Agrega 'ancho' (0-100) relativo al máximo de `clave`."""
    maximo = max((abs(float(f[clave])) for f in filas), default=0)
    for f in filas:
        f["ancho"] = round(abs(float(f[clave])) * 100 / maximo) if maximo else 0
    return filas


# ------------------------------ períodos ------------------------------

def rango(periodo, hoy):
    inicio_mes = hoy.replace(day=1)
    if periodo == "anterior":
        fin = inicio_mes - dt.timedelta(days=1)
        return fin.replace(day=1), fin
    if periodo == "anio":
        return hoy.replace(month=1, day=1), hoy
    return inicio_mes, hoy


def _mes_anterior(inicio, fin):
    """Mismo tramo de días en el mes anterior (para comparar)."""
    fin_prev = inicio - dt.timedelta(days=1)
    ini_prev = fin_prev.replace(day=1)
    dias = (fin - inicio).days
    return ini_prev, min(fin_prev, ini_prev + dt.timedelta(days=dias))


def _meses_atras(hoy, n):
    a, m = hoy.year, hoy.month
    salida = []
    for _ in range(n):
        salida.append((a, m))
        m -= 1
        if m == 0:
            a, m = a - 1, 12
    return list(reversed(salida))


# ------------------------------ cálculo ------------------------------

def calcular(periodo="mes", hoy=None):
    hoy = hoy or timezone.localdate()
    ini, fin = rango(periodo, hoy)
    a_grafico, m_grafico = _meses_atras(hoy, MESES_GRAFICO)[0]
    desde = min(ini, hoy.replace(month=1, day=1), dt.date(a_grafico, m_grafico, 1)) - dt.timedelta(days=31)

    qs = (OT.objects.filter(Q(estado__in=(*CERRADAS, LISTA, APROBADA)) | Q(eventos_estado__fecha__date__gte=desde)).distinct()
          .select_related("cliente")
          .prefetch_related("items__maquina", "items__lineas",
                           "items__costos_adicionales", "eventos_estado"))
    ots = list(qs)

    cache = {}

    def m(ot):
        if ot.pk not in cache:
            cache[ot.pk] = montos(ot)
        return cache[ot.pk]

    entregadas = [(ot, fecha_entrega(ot)) for ot in ots if ot.estado in CERRADAS]
    sin_fecha = sum(1 for _, f in entregadas if f is None)
    entregadas = [(ot, f) for ot, f in entregadas if f]

    def en(a, b):
        return [ot for ot, f in entregadas if a <= f <= b]

    del_periodo = en(ini, fin)

    # --- indicadores ---
    venta = sum((m(o).venta for o in del_periodo), Decimal(0))
    confirmadas = [o for o in del_periodo if m(o).margen is not None]
    margen = sum((m(o).margen for o in confirmadas), Decimal(0))
    venta_confirmada = sum((m(o).venta for o in confirmadas), Decimal(0))
    n = len(del_periodo)
    comparacion = None
    if periodo != "anio":
        a, b = _mes_anterior(ini, fin)
        venta_prev = sum((m(o).venta for o in en(a, b)), Decimal(0))
        if venta_prev:
            comparacion = round(float((venta - venta_prev) * 100 / venta_prev))

    listas = [ot for ot in ots if ot.estado == LISTA]
    saldos = [saldo(ot) for ot in listas]
    por_cobrar = sum(s for s in saldos if s > 0)

    kpis = {
        "venta": clp(venta), "margen": clp(margen) if confirmadas else "?",
        "margen_pct": _pct(margen, venta_confirmada) if confirmadas else None,
        "ticket": clp(venta / n) if n else "—", "n": n,
        "comparacion": comparacion,
        "costo_confirmado": clp(venta_confirmada - margen) if confirmadas else None,
        "n_confirmadas": len(confirmadas),
        "por_cobrar": clp(por_cobrar),
        "n_por_cobrar": sum(1 for s in saldos if s > 0),
        "n_sin_costo": n - len(confirmadas),
    }

    # --- venta y margen por mes (últimos 6) ---
    meses = []
    for a, mes in _meses_atras(hoy, MESES_GRAFICO):
        del_mes = [o for o, f in entregadas if f.year == a and f.month == mes]
        conf = [o for o in del_mes if m(o).margen is not None]
        v = sum((m(o).venta for o in del_mes), Decimal(0))
        vc = sum((m(o).venta for o in conf), Decimal(0))
        mg = sum((m(o).margen for o in conf), Decimal(0))
        meses.append({"etiqueta": MESES[mes - 1], "venta": v, "margen": mg, "costo": vc - mg,
                      "sin_costo": len(del_mes) - len(conf)})
    tope = max((max(x["venta"], x["costo"]) for x in meses), default=0)
    for x in meses:
        x["alto_venta"] = _pct(max(x["venta"], 0), tope)
        x["alto_costo"] = _pct(x["costo"], tope)
        x["venta_corto"] = corto(x["venta"]) if x["venta"] else ""
        x["costo_corto"] = corto(x["costo"]) if x["costo"] else ""
    meses_con_datos = sum(1 for x in meses if x["venta"])
    meses_parciales = any(x["sin_costo"] for x in meses)

    # --- mezcla mano de obra / repuestos ---
    vmo = sum((m(o).venta_mo for o in confirmadas), Decimal(0))
    cmo = sum((m(o).costo_mo for o in confirmadas), Decimal(0))
    vre = sum((m(o).venta_rep for o in confirmadas), Decimal(0))
    cre = sum((m(o).costo_rep for o in confirmadas), Decimal(0))
    mezcla = _barras([
        {"nombre": "Mano de obra", "margen": vmo - cmo, "venta": corto(vmo),
         "txt": corto(vmo - cmo), "pct": _pct(vmo - cmo, vmo)},
        {"nombre": "Repuestos", "margen": vre - cre, "venta": corto(vre),
         "txt": corto(vre - cre), "pct": _pct(vre - cre, vre)},
    ], "margen")
    for f in mezcla:
        f["negativo"] = f["margen"] < 0

    # --- margen por tipo de máquina ---
    por_tipo = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for o in confirmadas:
        t = tipo_maquinas(o)
        por_tipo[t][0] += m(o).venta
        por_tipo[t][1] += m(o).margen
    tipos = [{"nombre": t, "pct": _pct(mg, v), "venta": corto(v)}
             for t, (v, mg) in por_tipo.items() if v]
    tipos.sort(key=lambda x: x["pct"], reverse=True)
    tope_pct = max((abs(t["pct"]) for t in tipos), default=0)
    for t in tipos:
        t["ancho"] = round(abs(t["pct"]) * 100 / tope_pct) if tope_pct else 0
        t["negativo"] = t["pct"] < 0
        t["bajo"] = 0 <= t["pct"] < 30

    # --- presupuestos (requiere historial de estados) ---
    hay_eventos = any(ot.eventos_estado.all() for ot in ots)

    def entraron(estado):
        return sum(1 for ot in ots
                   if (f := primera_fecha(ot, estado)) and ini <= f <= fin)

    presupuestos = None
    if hay_eventos:
        p, ap, re = entraron(PRESUPUESTADA), entraron(APROBADA), entraron(RECHAZADA)
        decididas = ap + re
        presupuestos = {
            "filas": _barras([
                {"nombre": "Presupuestadas", "valor": p, "clase": "suave"},
                {"nombre": "Aprobadas", "valor": ap, "clase": ""},
                {"nombre": "Rechazadas", "valor": re, "clase": "malo"},
            ], "valor"),
            "aprobacion": _pct(ap, decididas) if decididas else None,
        }

    # --- tiempos promedio (OT con historial) ---
    tramos = {"Hasta presupuesto": [], "Reparación": [], "Espera de retiro": []}
    for ot in ots:
        fp, fa = primera_fecha(ot, PRESUPUESTADA), primera_fecha(ot, APROBADA)
        fl, fe = primera_fecha(ot, LISTA), primera_fecha(ot, ENTREGADA)
        if fp and fp >= ot.fecha_recepcion and ini <= fp <= fin:
            tramos["Hasta presupuesto"].append((fp - ot.fecha_recepcion).days)
        if fa and fl and fa <= fl and ini <= fl <= fin:
            tramos["Reparación"].append((fl - fa).days)
        if fl and fe and fl <= fe and ini <= fe <= fin:
            tramos["Espera de retiro"].append((fe - fl).days)
    tiempos = [{"nombre": k, "dias": round(sum(v) / len(v), 1)}
               for k, v in tramos.items() if len(v) >= MIN_OT_TIEMPOS]
    for t in tiempos:
        t["txt"] = f"{t['dias']:.1f}".replace(".", ",") + " días"
        t["lento"] = t["dias"] > 7
    _barras(tiempos, "dias")

    # --- atención ---
    def enlaces(lista):
        return [{"numero": numero(o), "url": url_ot(o)} for o in lista[:6]]

    activas = [o for o in ots if o.estado in (APROBADA, LISTA)] + del_periodo
    pendientes = [o for o in activas if m(o).pendiente]
    olvidadas = [o for o in listas
                 if (f := fecha_lista(o)) and (hoy - f).days > DIAS_LISTA_ALERTA]
    negativas = [o for o in del_periodo if m(o).margen is not None and m(o).margen < 0]
    atencion = [
        {"txt": "OT con costos pendientes", "icono": "!", "n": len(pendientes), "ots": enlaces(pendientes)},
        {"txt": f"Listas hace más de {DIAS_LISTA_ALERTA} días", "icono": "⏱", "n": len(olvidadas), "ots": enlaces(olvidadas)},
        {"txt": "OT con margen negativo", "icono": "↓", "n": len(negativas), "ots": enlaces(negativas)},
    ]

    # --- mejores clientes del año ---
    por_cliente = defaultdict(Decimal)
    for o in en(hoy.replace(month=1, day=1), hoy):
        por_cliente[str(o.cliente)] += m(o).venta
    clientes = sorted(({"nombre": c, "venta": v, "txt": corto(v)}
                       for c, v in por_cliente.items() if v),
                      key=lambda x: x["venta"], reverse=True)[:5]
    _barras(clientes, "venta")

    estados_activos = (EstadoOT.RECIBIDA, PRESUPUESTADA, APROBADA, EstadoOT.EN_PROCESO, LISTA)
    por_estado = dict(
        OT.objects.filter(estado__in=estados_activos).order_by()
        .values("estado").annotate(n=Count("pk")).values_list("estado", "n")
    )
    total_activas = sum(por_estado.values())
    flujo = [
        {"estado": estado.value, "nombre": estado.label, "n": por_estado.get(estado, 0),
         "pct": _pct(por_estado.get(estado, 0), total_activas)}
        for estado in estados_activos
    ]

    recientes = (OT.objects.select_related("cliente", "tecnico").prefetch_related(
        "eventos_estado", "items__maquina__marca", "items__lineas", "items__costos_adicionales"
    ).order_by("-fecha_recepcion", "-numero")[:6])
    ultimas = [
        {"ot": ot, "equipos": ", ".join(str(item.maquina) for item in ot.items.all()),
         "entrega": fecha_entrega(ot), "venta": resumen_rentabilidad(ot)["venta"]}
        for ot in recientes
    ]

    return {
        "periodo": periodo,
        "desde": ini, "hasta": fin,
        "kpis": kpis,
        "flujo": flujo,
        "total_activas": total_activas,
        "suficientes": len(confirmadas) >= MIN_OT_GRAFICOS,
        "min_ot": MIN_OT_GRAFICOS,
        "meses": meses, "graficar_meses": meses_con_datos >= 2,
        "meses_parciales": meses_parciales,
        "mezcla": mezcla, "tipos": tipos,
        "presupuestos": presupuestos,
        "tiempos": tiempos,
        "atencion": atencion,
        "clientes": clientes,
        "ultimas": ultimas,
        "entregadas_sin_fecha": sin_fecha,
        "aviso_pendientes": bool(pendientes),
    }
