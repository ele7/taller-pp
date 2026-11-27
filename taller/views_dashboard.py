from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from .dashboard import calcular
from .permisos import exigir_costos

PERIODOS = {"mes": "Este mes", "anterior": "Mes anterior", "anio": "Año"}


@login_required
@never_cache
def rentabilidad_dashboard(request):
    exigir_costos(request.user)
    periodo = request.GET.get("periodo", "mes")
    if periodo not in PERIODOS:
        periodo = "mes"
    contexto = calcular(periodo)
    contexto["periodos"] = PERIODOS
    return render(request, "taller/rentabilidad/dashboard.html", contexto)
