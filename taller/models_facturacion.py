"""Documentos tributarios (factura y boleta) que agrupan OT de un mismo cliente.

Fase 1: el documento se arma como borrador desde las OT entregadas y se
registra a mano con el folio que entrega el facturador del SII.
Fase 2 y 3: el mismo registro guarda el XML firmado, el track ID del envío y
la respuesta del SII. Por eso los datos del receptor y el detalle se copian
al documento: un DTE emitido no puede cambiar si después cambia el cliente o la OT.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

IVA = Decimal("0.19")


class TipoDTE(models.IntegerChoices):
    FACTURA = 33, "Factura electrónica"
    BOLETA = 39, "Boleta electrónica"


class EstadoDTE(models.TextChoices):
    BORRADOR = "borrador", "Borrador"
    REGISTRADO = "registrado", "Registrado a mano"  # emitido fuera del sistema
    # Estados de la Fase 3 (envío directo al SII):
    ENVIADO = "enviado", "Enviado al SII"
    ACEPTADO = "aceptado", "Aceptado por el SII"
    RECHAZADO = "rechazado", "Rechazado por el SII"


class DocumentoTributario(models.Model):
    tipo = models.PositiveSmallIntegerField(choices=TipoDTE.choices, default=TipoDTE.FACTURA)
    estado = models.CharField(max_length=12, choices=EstadoDTE.choices, default=EstadoDTE.BORRADOR)
    cliente = models.ForeignKey("taller.Cliente", on_delete=models.PROTECT, related_name="documentos_tributarios")
    ots = models.ManyToManyField("taller.OT", related_name="documentos_tributarios")

    folio = models.PositiveIntegerField(null=True, blank=True)
    fecha_emision = models.DateField(null=True, blank=True)

    # Receptor: copia al momento de emitir.
    receptor_rut = models.CharField("RUT", max_length=12, blank=True)
    receptor_razon_social = models.CharField("Razón social", max_length=100, blank=True)
    receptor_giro = models.CharField("Giro", max_length=40, blank=True)
    receptor_direccion = models.CharField("Dirección", max_length=70, blank=True)
    receptor_comuna = models.CharField("Comuna", max_length=20, blank=True)

    # Detalle y montos: copia de las líneas de las OT (ver facturacion.armar_detalle).
    detalle = models.JSONField(default=list)
    descuento = models.PositiveIntegerField(default=0)
    neto = models.PositiveIntegerField(default=0)
    iva = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField(default=0)

    # Fase 2 y 3.
    xml = models.TextField(blank=True, editable=False)
    track_id = models.CharField(max_length=30, blank=True, editable=False)
    respuesta_sii = models.TextField(blank=True, editable=False)

    notas = models.TextField(blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "taller"
        ordering = ["-creado", "-id"]
        verbose_name = "documento tributario"
        verbose_name_plural = "documentos tributarios"
        constraints = [
            models.UniqueConstraint(fields=["tipo", "folio"], condition=Q(folio__isnull=False),
                                    name="documento_tributario_folio_unico"),
        ]

    def __str__(self):
        folio = f" N° {self.folio}" if self.folio else ""
        return f"{self.get_tipo_display()}{folio} · {self.cliente}"

    @property
    def es_borrador(self):
        return self.estado == EstadoDTE.BORRADOR

    def calcular_montos(self):
        """Neto = líneas - descuento; IVA sobre el neto total, como lo calcula el SII."""
        suma = sum(linea["monto"] for linea in self.detalle)
        self.neto = max(suma - self.descuento, 0)
        self.iva = int((Decimal(self.neto) * IVA).quantize(Decimal(1), ROUND_HALF_UP))
        self.total = self.neto + self.iva

    def faltantes_receptor(self):
        """Campos que el SII exige para una factura y todavía están vacíos."""
        if self.tipo != TipoDTE.FACTURA:
            return []
        campos = ["receptor_rut", "receptor_razon_social", "receptor_giro",
                  "receptor_direccion", "receptor_comuna"]
        return [self._meta.get_field(c).verbose_name for c in campos if not getattr(self, c).strip()]

    def clean(self):
        if self.estado == EstadoDTE.REGISTRADO and not self.folio:
            raise ValidationError({"folio": "Ingresa el folio del documento emitido."})
