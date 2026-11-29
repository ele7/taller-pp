"""Formularios del taller. El de recepción está pensado para el celular:
pocos campos visibles, el resto plegado en "Más datos".
"""
from django import forms
from decimal import Decimal
from io import BytesIO
from PIL import Image, ImageOps
from django.core.exceptions import ValidationError
from django.forms import formset_factory, inlineformset_factory
from django.utils import timezone

from .models import (
    Cliente,
    CondicionIngreso,
    FallaFrecuente,
    CostoAdicionalOT,
    DocumentoTributario,
    ItemOT,
    LineaOT,
    Maquina,
    Marca,
    OT,
    PackLinea,
    PackMantencion,
    Servicio,
    TipoMaquina,
    TipoDocumento,
    normalizar_rut,
    validar_rut,
)

TRI_ESTADO = [("", "No se sabe"), ("si", "Sí"), ("no", "No")]


def tri_a_bool(valor):
    """'si'/'no'/'' -> True/False/None."""
    return {"si": True, "no": False}.get(valor)


class OTForm(forms.ModelForm):
    """Cabecera de la OT. El cliente lo resuelve la vista."""
    descuento = forms.IntegerField(required=False, min_value=0, initial=0, label="Descuento neto")

    class Meta:
        model = OT
        fields = [
            "tipo",
            "fecha_recepcion",
            "observaciones",
            "monto_autorizado",
            "abono",
            "descuento",
        ]
        widgets = {
            "fecha_recepcion": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "observaciones": forms.Textarea(attrs={"rows": 2, "placeholder": "Opcional"}),
            "monto_autorizado": forms.NumberInput(
                attrs={"inputmode": "numeric", "placeholder": "Autoriza trabajar hasta $"}
            ),
            "abono": forms.NumberInput(attrs={"inputmode": "numeric", "placeholder": "$"}),
        }
        labels = {
            "tipo": "Tipo de orden",
            "fecha_recepcion": "Fecha de recepción",
            "monto_autorizado": "Monto autorizado sin presupuesto",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fecha_recepcion"].initial = timezone.localdate()
        self.fields["fecha_recepcion"].input_formats = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"]

    def clean_descuento(self):
        return self.cleaned_data.get("descuento") or 0


class AjustesOTForm(forms.ModelForm):
    descuento = forms.IntegerField(required=False, min_value=0, label="Descuento neto")

    class Meta:
        model = OT
        fields = ("descuento", "abono")
        widgets = {"abono": forms.NumberInput(attrs={"inputmode": "numeric"})}

    def clean_descuento(self):
        return self.cleaned_data["descuento"] or 0


class ClienteForm(forms.Form):
    """Cliente existente o uno nuevo, en el mismo bloque."""

    cliente = forms.ModelChoiceField(
        queryset=Cliente.objects.all(),
        required=False,
        label="Cliente ya registrado",
        empty_label="— Cliente nuevo —",
    )
    nombre = forms.CharField(
        max_length=120,
        required=False,
        label="Nombre",
        widget=forms.TextInput(attrs={"autocomplete": "name"}),
    )
    telefono = forms.CharField(
        max_length=20,
        required=False,
        label="Teléfono (WhatsApp)",
        widget=forms.TextInput(attrs={"inputmode": "tel", "placeholder": "9 1234 5678"}),
    )
    rut = forms.CharField(max_length=12, required=False, label="RUT")
    comuna = forms.CharField(max_length=80, required=False, label="Comuna")

    def clean_rut(self):
        rut = normalizar_rut(self.cleaned_data.get("rut"))
        validar_rut(rut)
        return rut

    def clean(self):
        datos = super().clean()
        if not datos.get("cliente") and not (datos.get("nombre") or "").strip():
            raise forms.ValidationError(
                "Elige un cliente registrado o escribe el nombre del cliente nuevo."
            )
        rut = datos.get("rut")
        if not datos.get("cliente") and rut:
            existente = Cliente.objects.filter(rut=rut).first()
            if existente:
                raise forms.ValidationError(
                    f"Ese RUT ya está registrado como «{existente}». Selecciónalo arriba."
                )
        return datos

    def obtener_cliente(self):
        """Devuelve el cliente elegido o crea el nuevo. Requiere is_valid()."""
        datos = self.cleaned_data
        if datos.get("cliente"):
            cliente = datos["cliente"]
            # Completa datos que faltaban sin pisar lo que ya había.
            cambios = []
            for campo in ("telefono", "rut", "comuna"):
                if datos.get(campo) and not getattr(cliente, campo):
                    setattr(cliente, campo, datos[campo])
                    cambios.append(campo)
            if cambios:
                cliente.save(update_fields=cambios)
            return cliente
        cliente = Cliente(
            nombre=datos["nombre"],
            telefono=datos.get("telefono", ""),
            rut=datos.get("rut", ""),
            comuna=datos.get("comuna", ""),
        )
        cliente.full_clean()
        cliente.save()
        return cliente


class FotoRecepcionForm(forms.Form):
    foto = forms.ImageField(
        required=False, label="Foto al recibir",
        widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png"}),
    )

    def clean_foto(self):
        foto = self.cleaned_data.get("foto")
        if foto and (foto.size > 5 * 1024 * 1024 or foto.image.format not in {"JPEG", "PNG"}):
            raise forms.ValidationError("Usa una foto JPEG o PNG de hasta 5 MB.")
        if not foto:
            return None
        try:
            with Image.open(foto) as original:
                original.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                imagen = ImageOps.exif_transpose(original).convert("RGBA")
                fondo = Image.new("RGB", imagen.size, "white")
                fondo.paste(imagen, mask=imagen.getchannel("A"))
                salida = BytesIO()
                fondo.save(salida, format="JPEG", quality=80, optimize=True)
                return salida.getvalue()
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise forms.ValidationError("No se pudo preparar la foto.") from error


class MaquinaItemForm(forms.Form):
    """Una máquina de la OT: existente del cliente, o nueva."""

    maquina = forms.ModelChoiceField(
        queryset=Maquina.objects.select_related("cliente", "marca"),
        required=False,
        label="Máquina ya registrada",
        empty_label="— Máquina nueva —",
    )
    tipo = forms.ChoiceField(
        choices=[("", "—")] + list(TipoMaquina.choices), required=False, label="Tipo"
    )
    marca = forms.ModelChoiceField(
        queryset=Marca.objects.all(), required=False, label="Marca", empty_label="— Otra —"
    )
    marca_nueva = forms.CharField(
        max_length=60,
        required=False,
        label="Marca nueva",
        widget=forms.TextInput(attrs={"placeholder": "Solo si no está en la lista"}),
    )
    modelo = forms.CharField(
        max_length=60, required=False, widget=forms.TextInput(attrs={"placeholder": "FS 120"})
    )
    n_serie = forms.CharField(max_length=60, required=False, label="N° de serie")
    falla_reportada = forms.CharField(
        max_length=200,
        required=False,
        label="Falla que reporta el cliente",
        widget=forms.TextInput(attrs={"placeholder": "No parte, pierde fuerza..."}),
    )
    funcionando_al_recibir = forms.ChoiceField(
        choices=TRI_ESTADO, required=False, label="¿Funciona al recibirla?"
    )
    fallas_frecuentes = forms.ModelMultipleChoiceField(
        queryset=FallaFrecuente.objects.all(), required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    condicion_ingreso = forms.MultipleChoiceField(
        choices=CondicionIngreso.choices, required=False, widget=forms.CheckboxSelectMultiple,
    )
    danos_observados = forms.CharField(
        max_length=200, required=False, label="Daños observados",
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    pack = forms.ModelChoiceField(queryset=PackMantencion.objects.filter(activo=True), required=False, label="Pack de mantención (opcional)", empty_label="— Sin pack —")
    cantidad_pack = forms.DecimalField(required=False, initial=1, min_value=Decimal("0.01"), max_digits=8, decimal_places=2, label="Cantidad de packs")

    def __init__(self, *args, detalle_data=None, **kwargs):
        super().__init__(*args, **kwargs)
        prefijo = f"{self.prefix}-lineas"
        enviado = detalle_data is not None and any(clave.startswith(prefijo + "-") for clave in detalle_data)
        self.lineas = RecepcionLineasFormSet(detalle_data if enviado else None, prefix=prefijo)

    def tiene_lineas(self):
        return self.lineas.is_bound and any(form.has_changed() for form in self.lineas.forms)

    def clean(self):
        datos = super().clean()
        sintomas = list(dict.fromkeys(falla.nombre for falla in datos.get("fallas_frecuentes", [])))
        if detalle := datos.get("falla_reportada"):
            sintomas.append(detalle)
        falla = "; ".join(sintomas)
        if len(falla) > 200:
            self.add_error("falla_reportada", "Resume las fallas y el detalle en un máximo de 200 caracteres.")
        elif "falla_reportada" in datos:
            datos["falla_reportada"] = falla
        if self.lineas.is_bound and not self.lineas.is_valid():
            self.add_error(None, "Revisa los repuestos y servicios de esta máquina.")
        if datos.get("maquina"):
            return datos
        if self.tiene_datos_nuevos(datos) or self.tiene_lineas():
            if not datos.get("tipo"):
                self.add_error("tipo", "Indica el tipo de máquina.")
        return datos

    @staticmethod
    def tiene_datos_nuevos(datos):
        return any(
            (datos.get(campo) or "")
            for campo in ("tipo", "marca_nueva", "modelo", "n_serie", "falla_reportada", "pack")
        ) or bool(datos.get("marca"))

    @property
    def vacio(self):
        """Fila que el usuario no tocó: se ignora al guardar."""
        if not self.is_valid():
            return False
        datos = self.cleaned_data
        return not datos.get("maquina") and not self.tiene_datos_nuevos(datos) and not self.tiene_lineas()

    def obtener_maquina(self, cliente):
        """Devuelve la máquina elegida o crea la nueva para este cliente."""
        datos = self.cleaned_data
        if datos.get("maquina"):
            return datos["maquina"]
        marca = datos.get("marca")
        if not marca and datos.get("marca_nueva"):
            nombre = " ".join(datos["marca_nueva"].split()).upper()
            marca, _ = Marca.objects.get_or_create(nombre=nombre)
        maquina = Maquina(
            cliente=cliente,
            tipo=datos["tipo"],
            marca=marca,
            modelo=datos.get("modelo", ""),
            n_serie=datos.get("n_serie", ""),
        )
        maquina.full_clean(exclude=["codigo"])
        maquina.save()
        return maquina


class MaquinaItemBaseFormSet(forms.BaseFormSet):
    def get_form_kwargs(self, index):
        return {**super().get_form_kwargs(index), "detalle_data": self.data if self.is_bound and index is not None else None}

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        utiles = [f for f in self.forms if not f.vacio]
        if not utiles:
            raise forms.ValidationError("Agrega al menos una máquina.")
        # Una misma máquina registrada no puede ir dos veces en la OT.
        vistas = set()
        for form in utiles:
            maquina = form.cleaned_data.get("maquina")
            if maquina and maquina.pk in vistas:
                raise forms.ValidationError(f"«{maquina}» está repetida en esta orden.")
            if maquina:
                vistas.add(maquina.pk)


MaquinaItemFormSet = formset_factory(
    MaquinaItemForm, formset=MaquinaItemBaseFormSet, extra=1, max_num=10, validate_max=True
)


# --- Mantenedores -------------------------------------------------------------

PESOS = {"inputmode": "numeric", "min": 0, "step": 1}


class FallaFrecuenteForm(forms.ModelForm):
    class Meta:
        model = FallaFrecuente
        fields = ("nombre", "tipo_maquina", "orden")
        labels = {"tipo_maquina": "Tipo de máquina (vacío para todos)"}


class ClienteModelForm(forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ["nombre", "rut", "telefono", "correo", "direccion", "comuna"]
        widgets = {
            "telefono": forms.TextInput(
                attrs={"inputmode": "tel", "placeholder": "9 1234 5678"}
            ),
            "rut": forms.TextInput(attrs={"placeholder": "12.345.678-5"}),
        }
        labels = {"telefono": "Teléfono (WhatsApp)", "rut": "RUT"}

    def clean_rut(self):
        rut = normalizar_rut(self.cleaned_data.get("rut"))
        if rut:
            otros = Cliente.objects.filter(rut=rut).exclude(pk=self.instance.pk)
            if otros.exists():
                raise forms.ValidationError(
                    f"Ese RUT ya está registrado como «{otros.first()}»."
                )
        return rut


class MaquinaModelForm(forms.ModelForm):
    marca_nueva = forms.CharField(
        max_length=60,
        required=False,
        label="Marca nueva",
        help_text="Solo si no está en la lista.",
    )

    class Meta:
        model = Maquina
        fields = ["tipo", "marca", "modelo", "n_serie", "notas"]
        widgets = {
            "modelo": forms.TextInput(attrs={"placeholder": "FS 120"}),
            "notas": forms.Textarea(attrs={"rows": 2}),
        }
        labels = {"n_serie": "N° de serie"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["marca"].empty_label = "— Sin marca —"

    def clean(self):
        datos = super().clean()
        if not datos.get("marca") and datos.get("marca_nueva"):
            nombre = " ".join(datos["marca_nueva"].split()).upper()
            datos["marca"], _ = Marca.objects.get_or_create(nombre=nombre)
            self.instance.marca = datos["marca"]
        return datos


class MarcaForm(forms.ModelForm):
    class Meta:
        model = Marca
        fields = ["nombre"]

    def clean_nombre(self):
        nombre = " ".join(self.cleaned_data["nombre"].split()).upper()
        if Marca.objects.filter(nombre=nombre).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Esa marca ya está en el catálogo.")
        return nombre


class ServicioForm(forms.ModelForm):
    class Meta:
        model = Servicio
        fields = ["codigo", "nombre", "tipo", "precio_sugerido", "activo"]
        widgets = {"precio_sugerido": forms.NumberInput(attrs=PESOS)}
        labels = {"precio_sugerido": "Precio sugerido"}


class PackForm(forms.ModelForm):
    class Meta:
        model = PackMantencion
        fields = ["codigo", "nombre", "tipo_maquina", "marca", "descripcion", "activo"]
        widgets = {
            "nombre": forms.TextInput(attrs={"placeholder": "Mantención orilladora 2T"}),
            "descripcion": forms.TextInput(attrs={"placeholder": "Qué incluye, en una línea"}),
        }
        labels = {"tipo_maquina": "Tipo de máquina"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tipo_maquina"].choices = [("", "Cualquier tipo")] + list(
            TipoMaquina.choices
        )
        self.fields["marca"].empty_label = "Cualquier marca"


class LineaBaseForm(forms.ModelForm):
    """Base común de las líneas del pack y de las líneas de la OT."""

    class Meta:
        fields = ["tipo", "servicio", "codigo", "descripcion", "cantidad", "valor_unitario", "procedencia"]
        widgets = {
            "codigo": forms.TextInput(attrs={"placeholder": "Código"}),
            "descripcion": forms.TextInput(attrs={"placeholder": "Detalle"}),
            "cantidad": forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01"}),
            "valor_unitario": forms.NumberInput(
                attrs={**PESOS, "placeholder": "Por definir"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["servicio"].queryset = Servicio.objects.filter(activo=True)
        self.fields["servicio"].empty_label = "— Libre —"
        # Se heredan del servicio elegido, así que no se exigen en el formulario.
        self.fields["descripcion"].required = False
        self.fields["tipo"].required = False
        if not self.instance.pk and not self.initial.get("tipo"):
            self.initial["tipo"] = "repuesto"
        self.fields["procedencia"].label = "Procedencia del repuesto"

    def clean(self):
        datos = super().clean()
        servicio = datos.get("servicio")
        if servicio:
            datos["descripcion"] = datos.get("descripcion") or servicio.nombre
            datos["tipo"] = datos.get("tipo") or servicio.tipo
            self.instance.descripcion = datos["descripcion"]
            self.instance.tipo = datos["tipo"]
            datos["codigo"] = datos.get("codigo") or servicio.codigo
            if datos["tipo"] != servicio.tipo:
                self.add_error("tipo", "El tipo debe coincidir con el servicio elegido.")
        if not datos.get("descripcion"):
            self.add_error("descripcion", "Escribe el detalle o elige un servicio.")
        if not datos.get("tipo"):
            self.add_error("tipo", "Indica si es repuesto o mano de obra.")
        if datos.get("tipo") != "repuesto":
            datos["procedencia"] = ""
        return datos


class PackLineaForm(LineaBaseForm):
    class Meta(LineaBaseForm.Meta):
        model = PackLinea


class LineaOTForm(LineaBaseForm):
    class Meta(LineaBaseForm.Meta):
        model = LineaOT


class LineaRecepcionForm(LineaOTForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tipo"].initial = "repuesto"
        self.initial["tipo"] = "repuesto"


class RecepcionLineasBaseFormSet(forms.BaseFormSet):
    @property
    def empty_form(self):
        form = super().empty_form
        form.prefix = self.add_prefix("__linea__")
        return form


RecepcionLineasFormSet = formset_factory(LineaRecepcionForm, formset=RecepcionLineasBaseFormSet, extra=1, can_delete=True, max_num=100, validate_max=True)


class LineaOTBaseFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors) or not self.instance.ot_id:
            return
        otras = list(LineaOT.objects.filter(item__ot_id=self.instance.ot_id).exclude(item=self.instance))
        actuales = [
            form.instance for form in self.forms
            if form.cleaned_data and not form.cleaned_data.get("DELETE")
            and (form.instance.pk or form.has_changed())
        ]
        try:
            self.instance.ot.validar_importes(otras + actuales)
        except ValidationError as error:
            raise forms.ValidationError(error.messages)


PackLineaFormSet = inlineformset_factory(
    PackMantencion, PackLinea, form=PackLineaForm, extra=3, can_delete=True
)

LineaOTFormSet = inlineformset_factory(
    ItemOT, LineaOT, form=LineaOTForm, formset=LineaOTBaseFormSet, extra=3, can_delete=True
)


class AplicarPackForm(forms.Form):
    cantidad = forms.DecimalField(required=False, min_value=Decimal("0.01"), max_digits=8, decimal_places=2, initial=1, label="Cantidad de packs")
    pack = forms.ModelChoiceField(
        queryset=PackMantencion.objects.filter(activo=True),
        label="Pack de mantención",
        empty_label="— Elegir pack —",
    )

    def __init__(self, *args, maquina=None, **kwargs):
        super().__init__(*args, **kwargs)
        if maquina is not None:
            disponibles = [p.pk for p in PackMantencion.para(maquina)]
            self.fields["pack"].queryset = PackMantencion.objects.filter(pk__in=disponibles)


class EmitirDocumentoForm(forms.Form):
    tipo = forms.ChoiceField(choices=TipoDocumento.choices, label="Tipo de documento")
    codigo = forms.UUIDField(widget=forms.HiddenInput)


class CostoLineaForm(forms.ModelForm):
    def save(self, commit=True):
        linea = super().save(commit=False)
        if commit:
            linea.save(update_fields=["costo_unitario", "referencia_costo"])
        return linea

    class Meta:
        model = LineaOT
        fields = ["costo_unitario", "referencia_costo"]
        labels = {"costo_unitario": "Costo unitario neto real", "referencia_costo": "Factura, proveedor o referencia"}
        widgets = {"costo_unitario": forms.NumberInput(attrs={"min": 0, "step": "0.01", "inputmode": "decimal", "placeholder": "Costo pendiente"})}


class CostosLineasBaseFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        for form in self.forms:
            linea = form.cleaned_data.get("id")
            if linea and linea.item_id != self.instance.pk:
                raise forms.ValidationError("Las líneas deben pertenecer a esta máquina de la OT.")


CostosLineasFormSet = inlineformset_factory(
    ItemOT, LineaOT, form=CostoLineaForm, formset=CostosLineasBaseFormSet,
    extra=0, can_delete=False, edit_only=True,
)


class CostoAdicionalForm(forms.ModelForm):
    class Meta:
        model = CostoAdicionalOT
        fields = ["descripcion", "categoria", "cantidad", "costo_unitario", "procedencia", "referencia_costo"]
        labels = {"costo_unitario": "Costo unitario neto real", "referencia_costo": "Factura, proveedor o referencia"}
        widgets = {"costo_unitario": forms.NumberInput(attrs={"min": 0, "step": "0.01", "inputmode": "decimal", "placeholder": "Costo pendiente"})}


CostosAdicionalesFormSet = inlineformset_factory(ItemOT, CostoAdicionalOT, form=CostoAdicionalForm, formset=CostosLineasBaseFormSet, extra=1, can_delete=True)


class ConfirmarCostosForm(forms.Form):
    completos = forms.BooleanField(required=False, label="He registrado todos los costos reales de esta máquina, incluidos materiales y servicios.")


class DocumentoTributarioForm(forms.ModelForm):
    """Tipo y datos del receptor de un borrador."""

    class Meta:
        model = DocumentoTributario
        fields = ("tipo", "receptor_rut", "receptor_razon_social", "receptor_giro",
                  "receptor_direccion", "receptor_comuna", "notas")
        widgets = {"notas": forms.Textarea(attrs={"rows": 2})}

    def clean_receptor_rut(self):
        rut = normalizar_rut(self.cleaned_data["receptor_rut"])
        validar_rut(rut)
        return rut


class RegistroManualForm(forms.Form):
    folio = forms.IntegerField(min_value=1, label="Folio")
    fecha_emision = forms.DateField(label="Fecha de emisión", widget=forms.DateInput(attrs={"type": "date"}))
