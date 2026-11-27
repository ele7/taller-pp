import hashlib
import json

from django.apps import apps
from django.core import serializers
from django.core.management.base import BaseCommand

from taller.models import OT


class Command(BaseCommand):
    help = "Emite conteos, huellas y totales de Taller para comparar dos bases en mantenimiento."

    def handle(self, *args, **options):
        conteos = {}
        huellas = {}
        for modelo in apps.get_app_config("taller").get_models():
            nombre = modelo._meta.model_name
            registros = modelo._base_manager.order_by("pk")
            conteos[nombre] = registros.count()
            huella = hashlib.sha256()
            for objeto in registros.iterator(chunk_size=50):
                registro = serializers.serialize("python", [objeto])[0]
                canonico = json.dumps(registro, sort_keys=True, default=str, ensure_ascii=False)
                huella.update((canonico + "\n").encode("utf-8"))
            huellas[nombre] = huella.hexdigest()
        totales = {str(ot.numero): ot.resumen for ot in OT.objects.order_by("numero").iterator()}
        self.stdout.write(json.dumps(
            {"conteos": conteos, "huellas": huellas, "totales_por_ot": totales},
            sort_keys=True, indent=2,
        ))
