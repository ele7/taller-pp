"""Deja los catálogos listos para no empezar con las listas vacías.

Uso: python manage.py cargar_catalogos
Es idempotente: se puede correr varias veces sin duplicar.
"""
from django.core.management.base import BaseCommand

from taller.models import Marca, Servicio, TipoLinea

MARCAS = [
    "STIHL",
    "HUSQVARNA",
    "ECHO",
    "MAKITA",
    "HONDA",
    "SHINDAIWA",
    "KAWASHIMA",
    "TOYAMA",
    "BRIGGS & STRATTON",
    "JOHN DEERE",
]

SERVICIOS = [
    ("Mantención general", TipoLinea.MANO_OBRA, 30000),
    ("Mantención motor 2 tiempos", TipoLinea.MANO_OBRA, 25000),
    ("Afilado de cuchillo", TipoLinea.MANO_OBRA, 8000),
    ("Afilado de cadena", TipoLinea.MANO_OBRA, 6000),
    ("Revisión y diagnóstico", TipoLinea.MANO_OBRA, 10000),
    ("Limpieza de carburador", TipoLinea.MANO_OBRA, 20000),
    ("Cambio de aceite", TipoLinea.MANO_OBRA, 12000),
    ("Bujía", TipoLinea.REPUESTO, 5000),
    ("Filtro de aire", TipoLinea.REPUESTO, 7000),
    ("Nylon de corte", TipoLinea.REPUESTO, 4000),
]


class Command(BaseCommand):
    help = "Carga marcas y servicios frecuentes del taller."

    def handle(self, *args, **opciones):
        nuevas = 0
        for nombre in MARCAS:
            _, creada = Marca.objects.get_or_create(nombre=nombre)
            nuevas += creada

        servicios_nuevos = 0
        for nombre, tipo, precio in SERVICIOS:
            _, creado = Servicio.objects.get_or_create(
                nombre=nombre, defaults={"tipo": tipo, "precio_sugerido": precio}
            )
            servicios_nuevos += creado

        self.stdout.write(
            self.style.SUCCESS(
                f"Marcas nuevas: {nuevas} · Servicios nuevos: {servicios_nuevos}"
            )
        )
