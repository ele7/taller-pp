"""Historial de cambios de estado de cada OT (aditivo).

Se registra solo con taller/senales.py; no hay que tocar las vistas.
Para que Django lo detecte, al final de taller/models.py agrega:

    from .models_evento_estado import EventoEstado  # noqa: E402,F401
"""
from django.conf import settings
from django.db import models
from django.utils import timezone


class EventoEstado(models.Model):
    ot = models.ForeignKey("taller.OT", on_delete=models.CASCADE,
                           related_name="eventos_estado")
    estado_anterior = models.CharField(max_length=30, blank=True)
    estado_nuevo = models.CharField(max_length=30)
    fecha = models.DateTimeField(default=timezone.now, db_index=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="+")
    motivo = models.CharField(max_length=200, blank=True)

    class Meta:
        app_label = "taller"
        ordering = ["fecha", "id"]
        verbose_name = "evento de estado"
        verbose_name_plural = "eventos de estado"

    def __str__(self):
        return f"OT {self.ot_id}: {self.estado_anterior or '—'} → {self.estado_nuevo}"
