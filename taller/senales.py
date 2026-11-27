"""Registra un EventoEstado cada vez que cambia OT.estado.

Cubre vistas, admin y servicios sin modificarlos. Limitaciones:
- QuerySet.update(estado=...) no dispara señales: evítalo para cambiar estado.
- Durante loaddata (raw=True) no se registra nada, para no inventar historial.

Opcional desde una vista, antes de ot.save():
    ot._usuario_cambio = request.user
    ot._motivo_cambio = "Cliente encontró caro el presupuesto"
"""
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from .models import OT
from .models_evento_estado import EventoEstado


@receiver(pre_save, sender=OT)
def recordar_estado_previo(sender, instance, raw=False, using=None, update_fields=None, **kwargs):
    if raw or not instance.pk or (update_fields is not None and "estado" not in update_fields):
        instance._estado_previo = None
        return
    instance._estado_previo = (sender.objects.using(using).filter(pk=instance.pk)
                               .values_list("estado", flat=True).first())


@receiver(post_save, sender=OT)
def registrar_cambio_estado(sender, instance, created, raw=False, using=None, update_fields=None, **kwargs):
    if raw or (update_fields is not None and "estado" not in update_fields):
        return
    previo = getattr(instance, "_estado_previo", None)
    if not created and previo == instance.estado:
        return
    usuario = getattr(instance, "_usuario_cambio", None)
    EventoEstado.objects.using(using).create(
        ot=instance,
        estado_anterior=previo or "",
        estado_nuevo=instance.estado,
        usuario=usuario if getattr(usuario, "is_authenticated", False) else None,
        motivo=getattr(instance, "_motivo_cambio", "")[:200],
    )
