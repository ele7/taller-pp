import re
import uuid
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

IVA = Decimal("0.19")


def _dec(valor):
    """Decimal seguro: acepta int, float o str sin arrastrar error binario."""
    return valor if isinstance(valor, Decimal) else Decimal(str(valor))


class Folio(models.Model):
    """Contador de documentos. Una fila por serie, bloqueada al pedir número.

    Evita la carrera de `Max(numero) + 1`: ese cálculo no se puede bloquear
    (un aggregate sobre tabla vacía no toma filas) y además dejaba reutilizar
    números al borrar la última OT.
    """

    nombre = models.CharField(max_length=20, primary_key=True)
    ultimo = models.PositiveIntegerField()

    class Meta:
        verbose_name = "folio"
        verbose_name_plural = "folios"

    def __str__(self):
        return f"{self.nombre}: {self.ultimo}"

    @classmethod
    def siguiente(cls, nombre, inicio=1):
        with transaction.atomic():
            cls.objects.get_or_create(nombre=nombre, defaults={"ultimo": inicio - 1})
            cls.objects.filter(pk=nombre).update(ultimo=F("ultimo") + 1)
            folio = cls.objects.get(pk=nombre)
            return folio.ultimo


def normalizar_rut(rut):
    """Deja el RUT como 12345678-K. Devuelve cadena vacía si no viene nada."""
    limpio = re.sub(r"[^0-9kK]", "", rut or "").upper()
    if not limpio:
        return ""
    return f"{limpio[:-1]}-{limpio[-1]}"


def validar_rut(rut):
    if not rut:
        return
    normalizado = normalizar_rut(rut)
    if not re.fullmatch(r"[1-9][0-9]{6,7}-[0-9K]", normalizado):
        raise ValidationError("Ingresa un RUT válido.")
    cuerpo, dv = normalizado.split("-")
    suma = sum(int(d) * (2 + i % 6) for i, d in enumerate(reversed(cuerpo)))
    esperado = "0123456789K0"[11 - suma % 11]
    if dv != esperado:
        raise ValidationError("El dígito verificador del RUT no es válido.")


class Cliente(models.Model):
    nombre = models.CharField(max_length=120)
    rut = models.CharField(max_length=12, blank=True, db_index=True)
    telefono = models.CharField(max_length=20, blank=True)  # para WhatsApp
    correo = models.EmailField(blank=True)
    direccion = models.CharField(max_length=200, blank=True)
    comuna = models.CharField(max_length=80, blank=True)
    # Datos para factura (opcionales: los clientes con boleta no los necesitan).
    razon_social = models.CharField("Razón social", max_length=100, blank=True)
    giro = models.CharField(max_length=40, blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nombre"]
        constraints = [
            # RUT único cuando se llena; varios clientes sin RUT siguen siendo válidos.
            models.UniqueConstraint(
                fields=["rut"], condition=~Q(rut=""), name="cliente_rut_unico"
            )
        ]

    def __str__(self):
        return self.nombre

    def clean(self):
        self.rut = normalizar_rut(self.rut)
        self.nombre = " ".join(self.nombre.split())
        try:
            validar_rut(self.rut)
        except ValidationError as error:
            raise ValidationError({"rut": error.messages})

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    @property
    def telefono_whatsapp(self):
        """Número en formato wa.me (asume Chile si vienen 9 u 8 dígitos)."""
        digitos = re.sub(r"\D", "", self.telefono or "")
        if not digitos:
            return ""
        if len(digitos) == 9:
            digitos = "56" + digitos
        elif len(digitos) == 8:
            digitos = "569" + digitos
        return digitos


class TipoMaquina(models.TextChoices):
    ORILLADORA = "orilladora", "Orilladora"
    CORTACESPED = "cortacesped", "Cortadora de pasto"
    SOPLADORA = "sopladora", "Sopladora"
    MOTOSIERRA = "motosierra", "Motosierra"
    TRACTOR = "tractor", "Tractor"
    OTRO = "otro", "Otro"


class Marca(models.Model):
    """Catálogo para evitar STILH contra STIHL."""

    nombre = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "marca"
        verbose_name_plural = "marcas"

    def __str__(self):
        return self.nombre

    def clean(self):
        self.nombre = " ".join(self.nombre.split()).upper()

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)


class Maquina(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="maquinas")
    tipo = models.CharField(max_length=20, choices=TipoMaquina.choices)
    marca = models.ForeignKey(Marca, on_delete=models.PROTECT, null=True, blank=True)
    modelo = models.CharField(max_length=60, blank=True)  # "FS 120"
    n_serie = models.CharField(max_length=60, blank=True, db_index=True)
    codigo = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)  # va en el QR
    notas = models.TextField(blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["cliente__nombre", "tipo", "modelo"]
        verbose_name = "máquina"
        verbose_name_plural = "máquinas"

    def __str__(self):
        return " ".join(
            filter(None, [self.get_tipo_display(), str(self.marca or ""), self.modelo])
        )

    def get_absolute_url(self):
        return reverse("taller:maquina", args=[self.codigo])

    def historial(self, excluir_ot=None):
        """Ítems de OT anteriores de esta máquina, más reciente primero."""
        qs = (
            self.items.select_related("ot", "ot__cliente")
            .prefetch_related("lineas")
            .order_by("-ot__fecha_recepcion", "-ot__numero")
        )
        if excluir_ot is not None:
            qs = qs.exclude(ot_id=getattr(excluir_ot, "pk", excluir_ot))
        return qs


class TipoLinea(models.TextChoices):
    REPUESTO = "repuesto", "Repuesto"
    MANO_OBRA = "mano_obra", "Mano de obra"


class Servicio(models.Model):
    """Catálogo de líneas frecuentes con precio sugerido (mantención, afilado, etc.)."""

    nombre = models.CharField(max_length=100, unique=True)
    codigo = models.CharField(max_length=40, blank=True)
    tipo = models.CharField(max_length=10, choices=TipoLinea.choices)
    precio_sugerido = models.PositiveIntegerField(null=True, blank=True)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["tipo", "nombre"]
        verbose_name = "servicio"
        verbose_name_plural = "servicios"

    def __str__(self):
        return self.nombre


class PackMantencion(models.Model):
    """Maestro: el conjunto de líneas que lleva una mantención típica.

    Se arma una vez por tipo de máquina (y marca, si cambia) y después se
    aplica a la máquina de una OT con un toque, en vez de escribir las mismas
    seis líneas cada vez.
    """

    nombre = models.CharField(max_length=100, unique=True)
    codigo = models.CharField(max_length=40, blank=True)
    tipo_maquina = models.CharField(
        max_length=20,
        choices=TipoMaquina.choices,
        blank=True,
        help_text="Vacío = sirve para cualquier tipo de máquina.",
    )
    marca = models.ForeignKey(
        Marca,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="Vacío = sirve para cualquier marca.",
    )
    descripcion = models.CharField(max_length=200, blank=True)
    activo = models.BooleanField(default=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["tipo_maquina", "nombre"]
        verbose_name = "pack de mantención"
        verbose_name_plural = "packs de mantención"

    def __str__(self):
        return self.nombre

    @property
    def alcance(self):
        partes = [self.get_tipo_maquina_display() if self.tipo_maquina else "Cualquier máquina"]
        if self.marca:
            partes.append(str(self.marca))
        return " · ".join(partes)

    def aplica_a(self, maquina):
        if self.tipo_maquina and self.tipo_maquina != maquina.tipo:
            return False
        if self.marca_id and self.marca_id != maquina.marca_id:
            return False
        return True

    @classmethod
    def para(cls, maquina):
        """Packs activos que sirven para esta máquina, del más específico al genérico."""
        packs = cls.objects.filter(activo=True).select_related("marca").prefetch_related("lineas")
        return sorted(
            (p for p in packs if p.aplica_a(maquina)),
            key=lambda p: (not p.marca_id, not p.tipo_maquina, p.nombre),
        )

    @property
    def total_sugerido(self):
        return sum(linea.valor for linea in self.lineas.all())

    @property
    def tiene_pendientes(self):
        return any(linea.precio_efectivo is None for linea in self.lineas.all())

    @transaction.atomic
    def aplicar_a(self, item, cantidad=1):
        """Copia las líneas del pack a una máquina de la OT. Devuelve cuántas creó.

        Se copia el precio, no se referencia: cambiar el pack después no debe
        mover el valor de una OT ya tomada.
        """
        cantidad = _dec(cantidad)
        aplicado = PackAplicado(
            item=item, pack=self, codigo=self.codigo, nombre=self.nombre,
            descripcion=self.descripcion, cantidad=cantidad,
        )
        aplicado.full_clean()
        if not self.activo or not self.aplica_a(item.maquina):
            raise ValidationError("El pack no está disponible para esta máquina.")
        componentes = list(self.lineas.select_related("servicio"))
        if not componentes:
            raise ValidationError("El pack no tiene componentes.")
        ItemOT.objects.select_for_update().get(pk=item.pk)
        desde = (item.lineas.aggregate(m=models.Max("orden"))["m"] or 0) + 1
        aplicado.save()
        nuevas = [
            LineaOT(
                item=item,
                pack_aplicado=aplicado,
                tipo=linea.tipo,
                servicio=linea.servicio,
                codigo=linea.codigo,
                descripcion=linea.descripcion,
                cantidad=linea.cantidad * cantidad,
                procedencia=linea.procedencia if linea.tipo == TipoLinea.REPUESTO else "",
                valor_unitario=linea.precio_efectivo,
                orden=desde + i,
            )
            for i, linea in enumerate(componentes)
        ]
        for linea in nuevas:
            linea.full_clean()
        item.ot.validar_importes(list(item.ot._lineas()) + nuevas)
        LineaOT.objects.bulk_create(nuevas)
        ItemOT.objects.filter(pk=item.pk).update(costos_confirmados=False)
        return len(nuevas)


class ProcedenciaRepuesto(models.TextChoices):
    POR_DEFINIR = "por_definir", "Por definir"
    STOCK = "stock", "Stock del taller"
    ENCARGO = "encargo", "Compra por encargo"


class PackLinea(models.Model):
    """Una línea del maestro. Misma forma que LineaOT, pero sin OT."""

    pack = models.ForeignKey(PackMantencion, on_delete=models.CASCADE, related_name="lineas")
    tipo = models.CharField(max_length=10, choices=TipoLinea.choices)
    servicio = models.ForeignKey(Servicio, on_delete=models.SET_NULL, null=True, blank=True)
    codigo = models.CharField(max_length=40, blank=True)
    procedencia = models.CharField(max_length=12, choices=ProcedenciaRepuesto.choices, blank=True, default="")
    descripcion = models.CharField(max_length=150)
    cantidad = models.DecimalField(
        max_digits=8, decimal_places=2, default=1,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    valor_unitario = models.PositiveIntegerField(
        null=True, blank=True, help_text="Vacío = usa el precio sugerido del servicio."
    )
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "línea del pack"
        verbose_name_plural = "líneas del pack"
        constraints = [
            models.CheckConstraint(condition=Q(cantidad__gt=0), name="packlinea_cantidad_positiva")
        ]

    def __str__(self):
        return self.descripcion

    @property
    def precio_efectivo(self):
        """El precio de la línea, o el sugerido del servicio, o None (por definir)."""
        if self.valor_unitario is not None:
            return self.valor_unitario
        return self.servicio.precio_sugerido if self.servicio_id else None

    @property
    def valor(self):
        precio = self.precio_efectivo
        if precio is None:
            return 0
        return int((_dec(self.cantidad) * precio).quantize(Decimal("1"), ROUND_HALF_UP))


class TipoOT(models.TextChoices):
    PRESUPUESTO = "presupuesto", "Presupuesto"
    REPARACION = "reparacion", "Reparación"
    GARANTIA = "garantia", "Solicitud garantía"


class EstadoOT(models.TextChoices):
    RECIBIDA = "recibida", "Recibida"
    PRESUPUESTADA = "presupuestada", "Presupuestada"
    APROBADA = "aprobada", "Aprobada"
    RECHAZADA = "rechazada", "Rechazada"
    EN_PROCESO = "en_proceso", "En proceso"
    LISTA = "lista", "Lista para retiro"
    ENTREGADA = "entregada", "Entregada"
    FACTURADA = "facturada", "Facturada"


class OT(models.Model):
    numero = models.PositiveIntegerField(unique=True, editable=False)
    tecnico = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="ot_asignadas")
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="ots")
    tipo = models.CharField(max_length=12, choices=TipoOT.choices, default=TipoOT.REPARACION)
    estado = models.CharField(
        max_length=14, choices=EstadoOT.choices, default=EstadoOT.RECIBIDA, db_index=True
    )
    fecha_recepcion = models.DateField(db_index=True)
    fecha_trabajo = models.DateField(null=True, blank=True)
    observaciones = models.TextField(blank=True)

    # Campos de la planilla que casi nunca se llenan: opcionales, ocultos en el form móvil
    monto_autorizado = models.PositiveIntegerField(null=True, blank=True)  # acepta sin presupuesto hasta $
    abono = models.PositiveIntegerField(null=True, blank=True)
    descuento = models.PositiveIntegerField(default=0)

    creado = models.DateTimeField(auto_now_add=True)
    modificado = models.DateTimeField(auto_now=True)
    lista_desde = models.DateTimeField(null=True, blank=True, editable=False)

    PRIMER_NUMERO = 764  # continúa la numeración de las planillas
    SERIE = "ot"

    class Meta:
        ordering = ["-numero"]
        verbose_name = "OT"
        verbose_name_plural = "OTs"

    def __str__(self):
        return f"OT {self.numero}"

    def get_absolute_url(self):
        return reverse("taller:ot", args=[self.numero])

    def save(self, *args, **kwargs):
        self.clean()
        campos = kwargs.get("update_fields")
        if campos is None or "estado" in campos:
            anterior = OT.objects.filter(pk=self.pk).values_list("estado", flat=True).first() if self.pk else None
            if anterior != self.estado:
                self.lista_desde = timezone.now() if self.estado == EstadoOT.LISTA else None
                if campos is not None:
                    kwargs["update_fields"] = set(campos) | {"lista_desde"}
        if not self.numero:
            with transaction.atomic():
                self.numero = Folio.siguiente(self.SERIE, self.PRIMER_NUMERO)
                try:
                    return super().save(*args, **kwargs)
                except Exception:
                    self.numero = None
                    raise
        return super().save(*args, **kwargs)

    def clean(self):
        if self.pk:
            if self.items.exclude(maquina__cliente_id=self.cliente_id).exists():
                raise ValidationError({"cliente": "El cliente debe corresponder a las máquinas de la OT."})
            self.validar_importes()

    def validar_importes(self, lineas=None):
        lineas = list(self._lineas() if lineas is None else lineas)
        suma = sum(linea.valor for linea in lineas)
        errores = {}
        if self.descuento > suma:
            errores["descuento"] = "El descuento no puede superar la suma de las líneas."
        total = int((_dec(suma - self.descuento) * (1 + IVA)).quantize(Decimal("1"), ROUND_HALF_UP))
        # Durante la recepción todavía no se conoce el precio del trabajo.
        if lineas and all(l.valor_unitario is not None for l in lineas):
            if (self.abono or 0) > total:
                errores["abono"] = "El abono no puede superar el total."
        if errores:
            raise ValidationError(errores)

    # --- Totales (siempre calculados, nunca escritos a mano) ---
    def _lineas(self):
        return LineaOT.objects.filter(item__ot=self)

    def _suma_lineas(self):
        return sum(linea.valor for linea in self._lineas())

    @property
    def resumen(self):
        """Totales de la OT en una sola consulta.

        Las líneas con `valor_unitario` nulo (por definir) suman 0, así que
        mientras `pendientes` sea mayor que 0 el total es un piso, no el precio
        final. El redondeo es por línea, para que el total cuadre con lo impreso.
        """
        repuestos = mano_obra = pendientes = 0
        for linea in self._lineas():
            if linea.valor_unitario is None:
                pendientes += 1
                continue
            if linea.tipo == TipoLinea.REPUESTO:
                repuestos += linea.valor
            else:
                mano_obra += linea.valor

        suma = repuestos + mano_obra
        descuento = self.descuento
        neto = _dec(suma - descuento)
        total = (neto * (1 + IVA)).quantize(Decimal("1"), ROUND_HALF_UP)
        return {
            "repuestos": repuestos,
            "mano_obra": mano_obra,
            "descuento": descuento,
            "subtotal": suma,
            "neto": int(neto),
            "iva": int(total - neto),
            "total": int(total),
            "abono": self.abono or 0,
            "saldo": int(total) - (self.abono or 0),
            "pendientes": pendientes,
        }

    @property
    def tiene_pendientes(self):
        return self.resumen["pendientes"] > 0

    @property
    def total_repuestos(self):
        return self.resumen["repuestos"]

    @property
    def total_mano_obra(self):
        return self.resumen["mano_obra"]

    @property
    def total(self):
        return self.resumen["total"]


class NotaInternaOT(models.Model):
    ot = models.ForeignKey(OT, on_delete=models.CASCADE, related_name="notas_internas")
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    texto = models.TextField(max_length=1000)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado", "-pk"]


class CondicionIngreso(models.TextChoices):
    COMPLETA = "completa", "Completa"
    ACCESORIOS = "accesorios", "Con accesorios"
    CAJA = "caja", "Con caja"
    MANUAL = "manual", "Con manual"
    DANOS = "danos", "Daños visibles"
    DESARMADA = "desarmada", "Desarmada"


class FallaFrecuente(models.Model):
    nombre = models.CharField(max_length=90)
    tipo_maquina = models.CharField(max_length=20, choices=TipoMaquina.choices, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["orden", "nombre", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["tipo_maquina", "nombre"], name="falla_nombre_tipo_unico")
        ]

    def __str__(self):
        return self.nombre


class ItemOT(models.Model):
    """Una máquina dentro de la OT (la OT 763 tenía 3)."""

    ot = models.ForeignKey(OT, on_delete=models.CASCADE, related_name="items")
    maquina = models.ForeignKey(Maquina, on_delete=models.PROTECT, related_name="items")
    falla_reportada = models.CharField(max_length=200, blank=True)
    fallas_frecuentes = models.ManyToManyField(FallaFrecuente, blank=True)
    funcionando_al_recibir = models.BooleanField(null=True, blank=True)
    verificado_por_tecnico = models.BooleanField(null=True, blank=True)
    condicion_ingreso = models.JSONField(default=list, blank=True)
    ingreso_completa = models.BooleanField(default=False)
    ingreso_accesorios = models.BooleanField(default=False)
    ingreso_caja = models.BooleanField(default=False)
    ingreso_manual = models.BooleanField(default=False)
    ingreso_danos = models.BooleanField(default=False)
    ingreso_desarmada = models.BooleanField(default=False)
    danos_observados = models.CharField(max_length=200, blank=True)
    diagnostico = models.TextField(max_length=1000, blank=True)
    trabajo_recomendado = models.TextField(max_length=1000, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)
    costos_confirmados = models.BooleanField(default=False)

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "máquina de la OT"
        verbose_name_plural = "máquinas de la OT"
        constraints = [
            models.UniqueConstraint(fields=["ot", "maquina"], name="itemot_maquina_unica")
        ]

    @property
    def condiciones_ingreso(self):
        return [etiqueta for clave, etiqueta in CondicionIngreso.choices
                if getattr(self, f"ingreso_{clave}") or clave in self.condicion_ingreso]

    def clean(self):
        if self.ot_id and self.maquina_id and self.ot.cliente_id != self.maquina.cliente_id:
            raise ValidationError({"maquina": "La máquina debe pertenecer al cliente de la OT."})

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.ot} · {self.maquina}"

    @property
    def subtotal(self):
        return sum(linea.valor for linea in self.lineas.all())


class ActividadEquipoOT(models.Model):
    class Accion(models.TextChoices):
        VERIFICADA = "verificada", "Equipo verificado"
        SIN_VERIFICAR = "sin_verificar", "Verificación retirada"
        COSTOS = "costos", "Costos registrados"
        DIAGNOSTICO = "diagnostico", "Diagnóstico actualizado"

    item = models.ForeignKey(ItemOT, on_delete=models.CASCADE, related_name="actividades")
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    accion = models.CharField(max_length=16, choices=Accion.choices)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-pk"]


class LineaOT(models.Model):
    item = models.ForeignKey(ItemOT, on_delete=models.CASCADE, related_name="lineas")
    tipo = models.CharField(max_length=10, choices=TipoLinea.choices)
    servicio = models.ForeignKey(Servicio, on_delete=models.SET_NULL, null=True, blank=True)
    codigo = models.CharField(max_length=40, blank=True)  # código del repuesto, opcional
    procedencia = models.CharField(max_length=12, choices=ProcedenciaRepuesto.choices, blank=True, default="")
    pack_aplicado = models.ForeignKey("PackAplicado", on_delete=models.PROTECT, null=True, blank=True, related_name="lineas")
    descripcion = models.CharField(max_length=150)
    cantidad = models.DecimalField(
        max_digits=8, decimal_places=2, default=1,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    valor_unitario = models.PositiveIntegerField(null=True, blank=True)  # null = por definir
    costo_unitario = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal("0"))])
    referencia_costo = models.CharField(max_length=150, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "línea"
        verbose_name_plural = "líneas"
        constraints = [
            models.CheckConstraint(condition=Q(cantidad__gt=0), name="lineaot_cantidad_positiva"),
            models.CheckConstraint(condition=Q(costo_unitario__isnull=True) | Q(costo_unitario__gte=0), name="lineaot_costo_no_negativo"),
        ]

    def __str__(self):
        return self.descripcion

    def clean(self):
        if self.pack_aplicado_id and self.pack_aplicado.item_id != self.item_id:
            raise ValidationError({"pack_aplicado": "El pack debe pertenecer a la misma máquina de la OT."})

    def save(self, *args, **kwargs):
        with transaction.atomic():
            resultado = super().save(*args, **kwargs)
            ItemOT.objects.filter(pk=self.item_id).update(costos_confirmados=False)
            return resultado

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            ItemOT.objects.filter(pk=self.item_id).update(costos_confirmados=False)
            return super().delete(*args, **kwargs)

    @property
    def valor(self):
        if self.valor_unitario is None:
            return 0
        return int(
            (_dec(self.cantidad) * self.valor_unitario).quantize(Decimal("1"), ROUND_HALF_UP)
        )


class FotoRecepcion(models.Model):
    ot = models.OneToOneField(OT, on_delete=models.CASCADE, related_name="foto_recepcion")
    contenido = models.BinaryField(editable=False)
    formato = models.CharField(max_length=10)


class EnlaceRecepcion(models.Model):
    ot = models.OneToOneField(OT, on_delete=models.CASCADE)
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    vence = models.DateTimeField()


class PackAplicado(models.Model):
    item = models.ForeignKey(ItemOT, on_delete=models.CASCADE, related_name="packs_aplicados")
    pack = models.ForeignKey(PackMantencion, on_delete=models.SET_NULL, null=True, blank=True)
    codigo = models.CharField(max_length=40, blank=True)
    nombre = models.CharField(max_length=100)
    descripcion = models.CharField(max_length=200, blank=True)
    cantidad = models.DecimalField(max_digits=8, decimal_places=2, default=1, validators=[MinValueValidator(Decimal("0.01"))])

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(cantidad__gt=0), name="packaplicado_cantidad_positiva")]

    def __str__(self):
        return self.nombre

    @property
    def subtotal(self):
        return sum(linea.valor for linea in self.lineas.all())


class TipoDocumento(models.TextChoices):
    PRESUPUESTO = "presupuesto", "Presupuesto"
    COMPROBANTE = "comprobante", "Comprobante de trabajo / entrega"


class CostoAdicionalOT(models.Model):
    """Consumo interno no cobrado como línea. No se agrega a la venta ni al PDF."""
    item = models.ForeignKey(ItemOT, on_delete=models.CASCADE, related_name="costos_adicionales")
    categoria = models.CharField(max_length=12, choices=[("material", "Material"), ("repuesto", "Repuesto"), ("servicio", "Servicio / mano de obra")], default="material")
    descripcion = models.CharField(max_length=150)
    cantidad = models.DecimalField(max_digits=8, decimal_places=2, default=1, validators=[MinValueValidator(Decimal("0.01"))])
    costo_unitario = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal("0"))])
    procedencia = models.CharField(max_length=12, choices=ProcedenciaRepuesto.choices, default="", blank=True)
    referencia_costo = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=Q(cantidad__gt=0), name="costoadicional_cantidad_positiva"),
            models.CheckConstraint(condition=Q(costo_unitario__isnull=True) | Q(costo_unitario__gte=0), name="costoadicional_costo_no_negativo"),
        ]

    def __str__(self):
        return self.descripcion

    def save(self, *args, **kwargs):
        with transaction.atomic():
            resultado = super().save(*args, **kwargs)
            ItemOT.objects.filter(pk=self.item_id).update(costos_confirmados=False)
            return resultado

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            ItemOT.objects.filter(pk=self.item_id).update(costos_confirmados=False)
            return super().delete(*args, **kwargs)


class DocumentoOT(models.Model):
    ot = models.ForeignKey(OT, on_delete=models.PROTECT, related_name="documentos")
    codigo = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    tipo = models.CharField(max_length=12, choices=TipoDocumento.choices)
    version = models.PositiveIntegerField()
    creado = models.DateTimeField(auto_now_add=True)
    datos = models.JSONField(editable=False)
    pdf = models.BinaryField(editable=False)

    class Meta:
        ordering = ["-creado", "-id"]
        constraints = [models.UniqueConstraint(fields=["ot", "tipo", "version"], name="documentoot_version_unica")]

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.ot} · v{self.version}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Un documento emitido no se modifica. Emite una nueva versión.")
        return super().save(*args, **kwargs)


class FacturaOT(models.Model):
    """Registro de facturación para una OT entregada."""

    ot = models.OneToOneField(OT, on_delete=models.PROTECT, related_name="factura")
    numero = models.CharField(max_length=40, verbose_name="N° de factura")
    fecha = models.DateField(verbose_name="Fecha de factura")
    notas = models.TextField(blank=True, verbose_name="Notas")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "factura"
        verbose_name_plural = "facturas"

    def __str__(self):
        return f"Factura {self.numero} · {self.ot}"


from .models_evento_estado import EventoEstado  # noqa: E402,F401
from .models_facturacion import DocumentoTributario, EstadoDTE, TipoDTE  # noqa: E402,F401
