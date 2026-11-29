from django.urls import path
from django.views.generic import TemplateView

from . import views
from .views_dashboard import rentabilidad_dashboard
from . import views_facturacion

app_name = "taller"

urlpatterns = [
    path("rentabilidad/", rentabilidad_dashboard, name="rentabilidad_dashboard"),
    path("facturacion/", views_facturacion.facturacion_lista, name="facturacion"),
    path("facturacion/preparar/", views_facturacion.facturacion_preparar, name="facturacion_preparar"),
    path("facturacion/<int:pk>/", views_facturacion.documento_tributario, name="documento_tributario"),
    path("manifest.webmanifest", TemplateView.as_view(
        template_name="taller/manifest.json", content_type="application/manifest+json"
    ), name="manifest"),
    path("", views.ot_lista, name="lista"),
    path("ordenes/", views.ot_lista, {"template_name": "taller/ot/ot_administracion.html"}, name="ordenes"),
    path("recepcion/", views.recepcion, name="recepcion"),
    path("recepcion/completa/", views.recepcion, {"completa": True}, name="recepcion_completa"),
    path("api/clientes/", views.clientes_api, name="clientes_api"),
    path("api/marcas/<int:pk>/modelos/", views.modelos_marca_api, name="modelos_marca_api"),
    path("ot/<int:numero>/etiquetas/", views.etiquetas_ot, name="etiquetas_ot"),
    path("api/clientes/<int:pk>/maquinas/", views.maquinas_cliente_api, name="maquinas_cliente_api"),
    path("ot/<int:numero>/foto-recepcion/", views.foto_recepcion, name="foto_recepcion"),
    path("ot/<int:numero>/compartir-recepcion/", views.compartir_recepcion, name="compartir_recepcion"),
    path("comprobante/<uuid:token>/", views.comprobante_recepcion, name="comprobante_recepcion"),
    path("ot/<int:numero>/", views.ot_detalle, name="ot"),
    path("ot/<int:numero>/estado/", views.ot_estado, name="ot_estado"),
    path("ot/<int:numero>/notas/", views.ot_nota, name="ot_nota"),
    path("ot/<int:numero>/tecnico/", views.ot_tecnico, name="ot_tecnico"),
    path("ot/<int:numero>/ajustes/", views.ajustar_ot, name="ajustar_ot"),
    path("ot/<int:numero>/documentos/nuevo/", views.documento_previa, name="documento_previa"),
    path("documentos/<uuid:codigo>/", views.documento_detalle, name="documento"),
    path("documentos/<uuid:codigo>/pdf/", views.documento_pdf, name="documento_pdf"),
    path("item/<int:pk>/valorizar/", views.valorizar, name="valorizar"),
    path("item/<int:pk>/verificar/", views.verificar_item, name="verificar_item"),
    path("item/<int:pk>/diagnostico/", views.editar_diagnostico, name="editar_diagnostico"),
    path("ot/<int:numero>/costos/", views.costos_ot, name="costos_ot"),
    path("item/<int:pk>/costos/", views.costos_item, name="costos_item"),
    # Mantenedor de clientes y sus máquinas
    path("clientes/", views.cliente_lista, name="clientes"),
    path("clientes/nuevo/", views.cliente_nuevo, name="cliente_nuevo"),
    path("clientes/<int:pk>/", views.cliente_detalle, name="cliente"),
    path("clientes/<int:pk>/editar/", views.cliente_editar, name="cliente_editar"),
    path("clientes/<int:pk>/eliminar/", views.cliente_eliminar, name="cliente_eliminar"),
    path("clientes/<int:cliente_pk>/maquinas/nueva/", views.maquina_nueva, name="maquina_nueva"),
    path("maquinas/<int:pk>/editar/", views.maquina_editar, name="maquina_editar"),
    path("maquinas/<int:pk>/eliminar/", views.maquina_eliminar, name="maquina_eliminar"),
    path("m/<uuid:codigo>/", views.maquina_detalle, name="maquina"),
    # Maestros
    path("maestros/", views.maestros, name="maestros"),
    path("maestros/fallas/", views.fallas_catalogo, name="fallas_catalogo"),
    path("maestros/fallas/nueva/", views.falla_form, name="falla_nueva"),
    path("maestros/fallas/<int:pk>/editar/", views.falla_form, name="falla_editar"),
    path("maestros/marcas/", views.marca_lista, name="marcas"),
    path("maestros/marcas/<int:pk>/editar/", views.marca_editar, name="marca_editar"),
    path("maestros/marcas/<int:pk>/eliminar/", views.marca_eliminar, name="marca_eliminar"),
    path("maestros/servicios/", views.servicio_lista, name="servicios"),
    path("maestros/servicios/nuevo/", views.servicio_nuevo, name="servicio_nuevo"),
    path("maestros/servicios/<int:pk>/editar/", views.servicio_editar, name="servicio_editar"),
    path("maestros/packs/", views.pack_lista, name="packs"),
    path("maestros/packs/nuevo/", views.pack_form, name="pack_nuevo"),
    path("maestros/packs/<int:pk>/editar/", views.pack_form, name="pack_editar"),
    path("maestros/packs/<int:pk>/eliminar/", views.pack_eliminar, name="pack_eliminar"),
]
