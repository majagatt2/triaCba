from decimal import Decimal

from django import forms
from django.db.models import Q
from django.core.files.uploadedfile import UploadedFile

from apps.inscripcion.validators import validate_file_size

from . import ejercicio as ej

from .models import Categoria, Comprobante, Cuenta, Gestion, Movimiento, Proveedor, Unidad

FECHA = forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'})


def activos(qs, actual=None):
    """Los activos, mas el que ya estaba elegido (para no perderlo al editar algo viejo)."""
    return qs.filter(Q(activa=True) | Q(pk=actual)) if actual else qs.filter(activa=True)


class _TodosChoice(forms.ModelChoiceField):
    """Para filtrar el historial: estan todos, primero los activos; los inactivos dicen (inactiva)."""
    def label_from_instance(self, obj):
        return str(obj) if obj.activa else f'{obj} (inactiva)'


def _select(qs):
    return _TodosChoice(qs.order_by('-activa', 'nombre'), required=False,
                        widget=forms.Select(attrs={'class': 'form-select'}))


class MovimientoForm(forms.ModelForm):
    """Un ingreso o un gasto. El importe se escribe siempre positivo; el tipo decide el signo."""
    tipo = forms.ChoiceField(choices=[('egreso', 'Gasto / egreso'), ('ingreso', 'Ingreso')], widget=forms.RadioSelect)
    monto = forms.DecimalField(label='Importe', min_value=Decimal('0.01'), max_digits=14, decimal_places=2,
                               widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'inputmode': 'decimal'}))

    class Meta:
        model = Movimiento
        fields = ['cuenta', 'fecha', 'categoria', 'gestion', 'unidad', 'concepto', 'proveedor', 'comprobante_tipo',
                  'comprobante_numero', 'archivo', 'referencia', 'observaciones']
        widgets = {
            'fecha': FECHA,
            'cuenta': forms.Select(attrs={'class': 'form-select'}),
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'gestion': forms.Select(attrs={'class': 'form-select'}),
            'unidad': forms.Select(attrs={'class': 'form-select'}),
            'proveedor': forms.Select(attrs={'class': 'form-select'}),
            'comprobante_tipo': forms.Select(attrs={'class': 'form-select'}),
            'concepto': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Qué se pagó o cobró'}),
            'comprobante_numero': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '0002-00012345'}),
            'referencia': forms.TextInput(attrs={'class': 'form-control'}),
            'observaciones': forms.TextInput(attrs={'class': 'form-control'}),
            'archivo': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/*,application/pdf',
                                                       'capture': 'environment'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # solo se ofrecen los activos; al editar, el valor que ya tenia el movimiento se mantiene aunque este inactivo
        i = self.instance
        self.fields['cuenta'].queryset = activos(Cuenta.objects.all(), i.cuenta_id if i.pk else None)
        self.fields['categoria'].queryset = activos(Categoria.objects.filter(es_movimiento_interno=False), i.categoria_id)
        self.fields['gestion'].queryset = activos(Gestion.objects.all(), i.gestion_id)
        self.fields['unidad'].queryset = activos(Unidad.objects.all(), i.unidad_id)
        self.fields['proveedor'].queryset = activos(Proveedor.objects.all(), i.proveedor_id)
        for nombre in ('categoria', 'gestion', 'unidad'):
            self.fields[nombre].required = True
        if self.instance.pk:
            self.fields['tipo'].initial = 'ingreso' if self.instance.importe > 0 else 'egreso'
            self.fields['monto'].initial = abs(self.instance.importe)

    def clean_archivo(self):
        archivo = self.cleaned_data.get('archivo')
        if isinstance(archivo, UploadedFile):   # solo el archivo recien subido, no el que ya estaba guardado
            validate_file_size(archivo)   # mismo limite de 2 MB que el resto del portal (las fotos se achican antes)
        return archivo

    def save(self, commit=True):
        m = super().save(commit=False)
        monto = self.cleaned_data['monto']
        m.importe = monto if self.cleaned_data['tipo'] == 'ingreso' else -monto
        if commit:
            m.save()
        return m


class TransferenciaForm(forms.Form):
    fecha = forms.DateField(widget=FECHA)
    origen = forms.ModelChoiceField(Cuenta.objects.filter(activa=True), label='Sale de',
                                    widget=forms.Select(attrs={'class': 'form-select'}))
    destino = forms.ModelChoiceField(Cuenta.objects.filter(activa=True), label='Entra a',
                                     widget=forms.Select(attrs={'class': 'form-select'}))
    importe = forms.DecimalField(min_value=Decimal('0.01'), max_digits=14, decimal_places=2,
                                 widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'inputmode': 'decimal'}))
    concepto = forms.CharField(required=False, max_length=200,
                               widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: A rendir Ale Contreras'}))
    referencia = forms.CharField(required=False, max_length=60, label='Nº de operación',
                                 widget=forms.TextInput(attrs={'class': 'form-control'}))

    def clean(self):
        d = super().clean()
        if d.get('origen') and d.get('origen') == d.get('destino'):
            raise forms.ValidationError('La cuenta de origen y la de destino tienen que ser distintas.')
        return d


class ImporteFiltro(forms.CharField):
    """Un importe para filtrar, escrito como se quiera: 100000, 100.000 o $ 100.000,50."""
    widget = forms.TextInput(attrs={'class': 'form-control', 'inputmode': 'decimal', 'autocomplete': 'off', 'placeholder': '$'})

    def clean(self, value):
        from .views import _importe_escrito
        return _importe_escrito(super().clean(value) or '')          # si no es un numero, no filtra


class FiltroForm(forms.Form):
    ejercicio = forms.ChoiceField(required=False, label='Ejercicio', widget=forms.Select(attrs={'class': 'form-select'}))
    cuenta = _select(Cuenta.objects.all())
    desde = forms.DateField(required=False, widget=FECHA)
    hasta = forms.DateField(required=False, widget=FECHA)
    tipo = forms.ChoiceField(required=False, choices=[('', 'Ingresos y egresos'), ('ingresos', 'Solo ingresos'),
                                                      ('egresos', 'Solo egresos')],
                             widget=forms.Select(attrs={'class': 'form-select'}))
    categoria = _select(Categoria.objects.all())
    gestion = _select(Gestion.objects.all())
    unidad = _select(Unidad.objects.all())
    importe_min = ImporteFiltro(required=False, label='Mayor o igual a')
    importe_max = ImporteFiltro(required=False, label='Menor o igual a')
    comprobante = forms.ChoiceField(required=False, choices=[('', 'Comprob.'), ('si', 'Con archivo'), ('no', 'Sin archivo')],
                                    widget=forms.Select(attrs={'class': 'form-select'}))
    orden = forms.ChoiceField(required=False, choices=[('', ''), ('fecha', ''), ('importe', ''), ('-importe', '')], widget=forms.HiddenInput)
    revisar = forms.BooleanField(required=False, label='Solo los que faltan revisar')
    texto = forms.CharField(required=False, widget=forms.TextInput(
        attrs={'class': 'form-control', 'placeholder': 'Buscar concepto…'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre, vacio in (('cuenta', 'Cuenta'), ('categoria', 'Categoría'), ('gestion', 'Gestión'), ('unidad', 'Unidad / evento')):
            self.fields[nombre].empty_label = vacio
        # los filtros van en los titulos de la tabla, pero son de otro formulario (movimientos.html)
        for nombre, campo in self.fields.items():
            campo.widget.attrs.update(form='filtros')
        from datetime import date
        from .models import Movimiento
        primera = Movimiento.objects.order_by('fecha').values_list('fecha', flat=True).first() or date.today()
        anios = range(ej.anio_de(date.today()), ej.anio_de(primera) - 1, -1)
        self.fields['ejercicio'].choices = [(str(a), f'Ejercicio {ej.nombre(a)}') for a in anios] + [('todos', 'Todos los ejercicios')]


class ImportarForm(forms.Form):
    archivo = forms.FileField(label='Planilla "MOVIMIENTO CAJA Y BANCO" (.xlsx)',
                              widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.xlsx'}))


class AsignarForm(forms.Form):
    """Ponerle categoria, gestion y unidad a varios movimientos juntos (los que vinieron de Mercado Pago)."""
    categoria = forms.ModelChoiceField(Categoria.objects.filter(activa=True, es_movimiento_interno=False), required=False,
                                       empty_label='Categoría: no cambiar', widget=forms.Select(attrs={'class': 'form-select form-select-sm'}))
    gestion = forms.ModelChoiceField(Gestion.objects.filter(activa=True), required=False, empty_label='Gestión: no cambiar',
                                     widget=forms.Select(attrs={'class': 'form-select form-select-sm'}))
    unidad = forms.ModelChoiceField(Unidad.objects.filter(activa=True), required=False, empty_label='Unidad: no cambiar',
                                    widget=forms.Select(attrs={'class': 'form-select form-select-sm'}))
