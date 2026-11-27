"""Verifica los datos de una OT utilizados por el dashboard.

    python manage.py dashboard_diagnostico
    python manage.py dashboard_diagnostico --ot 764
"""
from django.core.management.base import BaseCommand, CommandError

from taller import dashboard as d
from taller.models import OT
from taller.rentabilidad import resumen_rentabilidad


class Command(BaseCommand):
    help = "Revisa los datos de una OT utilizados por el dashboard."

    def add_arguments(self, parser):
        parser.add_argument("--ot", help="Número de OT a revisar (por defecto, la última)")

    def handle(self, *args, **opts):
        qs = OT.objects.all()
        if opts["ot"]:
            qs = qs.filter(**{"numero": opts["ot"]})
        ot = qs.order_by("-pk").first()
        if not ot:
            self.stdout.write(self.style.WARNING("No hay OT para revisar."))
            return
        self.stdout.write(f"Revisando OT pk={ot.pk}\n")

        r = resumen_rentabilidad(ot)
        claves = sorted(r.keys()) if isinstance(r, dict) else sorted(
            k for k in dir(r) if not k.startswith("_"))
        self.stdout.write(f"resumen_rentabilidad devuelve: {claves}\n")

        pruebas = [
            ("montos", lambda: d.montos(ot)),
            ("tipo de máquina", lambda: d.tipo_maquinas(ot)),
            ("número (CAMPO_NUMERO)", lambda: d.numero(ot)),
            ("url de la OT", lambda: d.url_ot(ot)),
            ("eventos de estado", lambda: list(ot.eventos_estado.values_list("estado_nuevo", flat=True))),
            ("fecha de entrega", lambda: d.fecha_entrega(ot)),
            ("saldo", lambda: self.saldo_valido(ot)),
            ("cálculo completo", lambda: bool(d.calcular())),
        ]
        errores = 0
        for nombre, fn in pruebas:
            try:
                valor = fn()
                self.stdout.write(self.style.SUCCESS(f"OK     {nombre}: {valor!r}"[:160]))
            except Exception as exc:  # noqa: BLE001 - es un diagnóstico
                errores += 1
                self.stdout.write(self.style.ERROR(f"ERROR  {nombre}: {exc}"))
        if errores:
            raise CommandError(f"{errores} problema(s). Revisa la OT y los cálculos del dashboard.")
        self.stdout.write("Listo. Diagnóstico OK.")

    @staticmethod
    def saldo_valido(ot):
        saldo = d.saldo(ot)
        if saldo != ot.resumen["saldo"]:
            raise ValueError("El saldo no coincide con el resumen de la OT.")
        return saldo
