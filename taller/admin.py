from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.db import transaction
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.html import format_html, format_html_join
from .forms import LineaOTBaseFormSet

from .models import (
    Cliente,
    Folio,
    DocumentoOT,
    ItemOT,
    LineaOT,
    Maquina,
    Marca,
    OT,
    PackLinea,
    PackMantencion,
    Servicio,
)


def pesos(valor):
    if valor is None:
        return "—"
    return f"${valor:,.0f}".replace(",", ".")


@admin.register(Marca)
class MarcaAdmin(admin.ModelAdmin):
    search_fields = ["nombre"]


@admin.register(Servicio)
class ServicioAdmin(admin.ModelAdmin):
    list_display = ["codigo", "nombre", "tipo", "precio_sugerido", "activo"]
    list_filter = ["tipo", "activo"]
    list_editable = ["precio_sugerido", "activo"]
    search_fields = ["nombre"]


class MaquinaInline(admin.TabularInline):
    model = Maquina
    extra = 0
    fields = ["tipo", "marca", "modelo", "n_serie"]
    autocomplete_fields = ["marca"]
    show_change_link = True


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ["nombre", "rut", "telefono", "comuna", "n_maquinas"]
    search_fields = ["nombre", "rut", "telefono"]
    inlines = [MaquinaInline]

    def get_actions(self, request):
        acciones = super().get_actions(request)
        if request.user.is_superuser:
            acciones["fusionar_clientes"] = (
                type(self).fusionar_clientes, "fusionar_clientes", "Fusionar dos clientes"
            )
        return acciones

    def fusionar_clientes(self, request, queryset):
        ids = list(queryset.values_list("pk", flat=True)[:3])
        if not request.user.is_superuser or len(ids) != 2:
            self.message_user(request, "Selecciona exactamente dos clientes.", messages.ERROR)
            return None
        clientes = list(Cliente.objects.filter(pk__in=ids))
        if request.POST.get("confirmar_fusion") != "1":
            return TemplateResponse(request, "admin/taller/confirmar_fusion.html", {
                **self.admin_site.each_context(request), "title": "Fusionar clientes",
                "clientes": clientes, "casilla": ACTION_CHECKBOX_NAME, "opts": self.model._meta,
            })
        destino_id = request.POST.get("destino")
        if destino_id not in {str(pk) for pk in ids}:
            self.message_user(request, "Elige qué ficha quieres conservar.", messages.ERROR)
            return None
        with transaction.atomic():
            filas = {str(c.pk): c for c in Cliente.objects.select_for_update().filter(pk__in=ids)}
            if len(filas) != 2:
                self.message_user(request, "Una ficha ya no está disponible.", messages.ERROR)
                return None
            destino = filas.pop(destino_id)
            origen = next(iter(filas.values()))
            if destino.rut and origen.rut and destino.rut != origen.rut:
                self.message_user(request, "Las fichas tienen RUT distintos. Revisa su identidad antes de fusionarlas.", messages.ERROR)
                return None
            for campo in ("rut", "telefono", "correo", "direccion", "comuna"):
                if not getattr(destino, campo):
                    setattr(destino, campo, getattr(origen, campo))
            origen.maquinas.update(cliente=destino)
            origen.ots.update(cliente=destino)
            origen.delete()
            destino.save()
        self.message_user(request, f"Fichas fusionadas en «{destino}».", messages.SUCCESS)
        return None

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("maquinas")

    @admin.display(description="máquinas")
    def n_maquinas(self, obj):
        return obj.maquinas.count()


@admin.register(Maquina)
class MaquinaAdmin(admin.ModelAdmin):
    list_display = ["__str__", "cliente", "n_serie", "ficha"]
    list_filter = ["tipo", "marca"]
    search_fields = ["modelo", "n_serie", "cliente__nombre", "marca__nombre"]
    autocomplete_fields = ["cliente", "marca"]
    readonly_fields = ["codigo", "creado"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("cliente", "marca")

    @admin.display(description="ficha / QR")
    def ficha(self, obj):
        return format_html('<a href="{}" target="_blank">abrir</a>', obj.get_absolute_url())


class LineaInline(admin.TabularInline):
    model = LineaOT
    formset = LineaOTBaseFormSet
    extra = 2
    fields = ["orden", "tipo", "servicio", "codigo", "descripcion", "cantidad", "valor_unitario", "procedencia", "costo_unitario", "referencia_costo"]
    autocomplete_fields = ["servicio"]


@admin.register(ItemOT)
class ItemOTAdmin(admin.ModelAdmin):
    """Aquí se valoriza: una máquina de la OT con sus líneas."""

    list_display = ["ot", "maquina", "falla_reportada", "subtotal_pesos"]
    list_select_related = ["ot", "maquina"]
    search_fields = ["ot__numero", "maquina__n_serie", "maquina__cliente__nombre"]
    autocomplete_fields = ["ot", "maquina"]
    inlines = [LineaInline]

    @admin.display(description="subtotal")
    def subtotal_pesos(self, obj):
        return pesos(obj.subtotal)


class ItemInline(admin.TabularInline):
    model = ItemOT
    extra = 0
    fields = [
        "orden",
        "maquina",
        "falla_reportada",
        "funcionando_al_recibir",
        "verificado_por_tecnico",
        "lineas_link",
    ]
    readonly_fields = ["lineas_link"]
    autocomplete_fields = ["maquina"]

    @admin.display(description="líneas")
    def lineas_link(self, obj):
        if not obj.pk:
            return "guarda primero"
        url = reverse("admin:taller_itemot_change", args=[obj.pk])
        return format_html('<a href="{}">valorizar ({})</a>', url, obj.lineas.count())


@admin.register(OT)
class OTAdmin(admin.ModelAdmin):
    list_display = ["numero", "fecha_recepcion", "cliente", "tipo", "estado", "total_pesos"]
    list_filter = ["estado", "tipo", "fecha_recepcion"]
    search_fields = ["numero", "cliente__nombre", "cliente__rut"]
    date_hierarchy = "fecha_recepcion"
    autocomplete_fields = ["cliente"]
    inlines = [ItemInline]
    readonly_fields = ["numero", "detalle_totales", "creado", "modificado"]
    fieldsets = [
        (None, {"fields": ["numero", "cliente", "tipo", "estado", "fecha_recepcion", "fecha_trabajo"]}),
        ("Detalle", {"fields": ["observaciones", "detalle_totales"]}),
        (
            "Dinero",
            {
                "fields": [
                    "descuento",
                    "abono",
                    "monto_autorizado",
                ]
            },
        ),
        ("Registro", {"classes": ["collapse"], "fields": ["creado", "modificado"]}),
    ]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("cliente")

    @admin.display(description="total")
    def total_pesos(self, obj):
        marca = " (+ pendientes)" if obj.tiene_pendientes else ""
        return f"{pesos(obj.resumen['total'])}{marca}"

    @admin.display(description="Totales")
    def detalle_totales(self, obj):
        if not obj.pk:
            return "—"
        r = obj.resumen
        filas = [
            ("Repuestos", pesos(r["repuestos"])),
            ("Mano de obra", pesos(r["mano_obra"])),
            ("Descuento", f"-{pesos(r['descuento'])}"),
            ("Neto", pesos(r["neto"])),
            ("IVA 19%", pesos(r["iva"])),
            ("Total", pesos(r["total"])),
            ("Abono", pesos(r["abono"])),
            ("Saldo", pesos(r["saldo"])),
        ]
        aviso = ""
        if r["pendientes"]:
            aviso = format_html(
                '<p style="color:#b45309"><b>{} línea(s) sin valor.</b> '
                "El total es un piso, no el precio final.</p>",
                r["pendientes"],
            )
        cuerpo = format_html_join(
            "",
            '<tr><th style="text-align:left;padding-right:1rem">{}</th><td>{}</td></tr>',
            filas,
        )
        return format_html("{}<table>{}</table>", aviso, cuerpo)


class PackLineaInline(admin.TabularInline):
    model = PackLinea
    extra = 2
    fields = ["orden", "tipo", "servicio", "codigo", "descripcion", "cantidad", "valor_unitario", "procedencia"]
    autocomplete_fields = ["servicio"]


@admin.register(PackMantencion)
class PackMantencionAdmin(admin.ModelAdmin):
    list_display = ["codigo", "nombre", "alcance", "total_pesos", "activo"]
    list_filter = ["activo", "tipo_maquina", "marca"]
    search_fields = ["nombre", "descripcion"]
    autocomplete_fields = ["marca"]
    inlines = [PackLineaInline]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("marca").prefetch_related("lineas")

    @admin.display(description="precio de referencia")
    def total_pesos(self, obj):
        return f"{pesos(obj.total_sugerido)}{' + por definir' if obj.tiene_pendientes else ''}"


@admin.register(Folio)
class FolioAdmin(admin.ModelAdmin):
    list_display = ["nombre", "ultimo"]
    readonly_fields = ["nombre", "ultimo"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DocumentoOT)
class DocumentoOTAdmin(admin.ModelAdmin):
    list_display = ["ot", "tipo", "version", "creado"]
    list_filter = ["tipo"]
    fields = ["ot", "codigo", "tipo", "version", "creado", "datos"]
    readonly_fields = fields

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.site_header = "Taller · Órdenes de trabajo"
admin.site.site_title = "Taller"
admin.site.index_title = "Administración"
