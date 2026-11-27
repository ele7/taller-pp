from django import template
from django.utils.safestring import mark_safe
from taller.permisos import puede_ver_costos

register = template.Library()
register.filter("puede_ver_costos", puede_ver_costos)


@register.simple_tag(takes_context=True)
def tab_activa(context, *nombres):
    """Marca la pestaña del menú que corresponde a la vista actual."""
    match = context.get("request") and context["request"].resolver_match
    if match and match.url_name in nombres:
        return mark_safe('aria-current="page"')
    return ""


@register.filter
def campo_ancho(campo):
    """True si el campo conviene a todo el ancho en el editor de líneas."""
    return campo.name in {"descripcion", "servicio"}


@register.filter
def pesos(valor):
    """1234567 -> $1.234.567 (y '—' si no hay valor)."""
    if valor is None or valor == "":
        return "—"
    try:
        numero = int(round(float(valor)))
    except (TypeError, ValueError):
        return valor
    signo = "-" if numero < 0 else ""
    return f"{signo}${abs(numero):,}".replace(",", ".")


@register.filter
def si_no(valor):
    """True/False/None -> Sí / No / sin dato."""
    if valor is None:
        return "sin dato"
    return "Sí" if valor else "No"
