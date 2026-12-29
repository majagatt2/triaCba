"""Formularios del atleta para reenviar un requisito rechazado."""
from django import forms

from apps.inscripcion.models import Eventos
from apps.requisitos.models import Requisito
from apps.socio.forms import EMMAC_ACCEPT, EmmacAtletaForm, validar_archivo_emmac


def _archivo(etiqueta, required=True):
    return forms.FileField(label=etiqueta, required=required, validators=[validar_archivo_emmac],
                           widget=forms.FileInput(attrs={'class': 'form-control', 'accept': EMMAC_ACCEPT}))


def _texto(etiqueta, largo, **attrs):
    return forms.CharField(label=etiqueta, max_length=largo, widget=forms.TextInput(attrs={'class': 'form-control', **attrs}))


class PagoForm(forms.Form):
    archivo = _archivo('Comprobante de pago (foto o PDF de hasta 2 MB)')
    monto = forms.IntegerField(label='Monto total que abonaste', min_value=1, max_value=99_999_999,
                               error_messages={'required': 'Escribí el importe que pagaste.',
                                               'min_value': 'Escribí el importe que pagaste.'},
                               widget=forms.NumberInput(attrs={'class': 'form-control'}))
    fecha = forms.DateField(label='Fecha de pago', required=False,
                            widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}))

    def __init__(self, *args, persona=None, menos=None, **kwargs):
        """Con `persona` no acepta un comprobante que ya cargo en otro pago (`menos`: el pago que se corrige)."""
        super().__init__(*args, **kwargs)
        self.persona, self.menos = persona, menos

    def clean_archivo(self):
        archivo = self.cleaned_data['archivo']
        if self.persona and archivo:
            from apps.socio.condicion import comprobante_repetido
            repetido = comprobante_repetido(self.persona, archivo, self.menos)
            if repetido:
                raise forms.ValidationError(f'Ese comprobante ya lo cargaste antes ({repetido}). Subí el del pago nuevo.')
            from apps.socio.lector_comprobante import leer
            self.monto_leido = leer(archivo)['monto']
        return archivo

    def clean(self):
        datos = super().clean()
        datos['monto_leido'] = getattr(self, 'monto_leido', None)
        return datos


class MenorForm(forms.Form):
    responsable_tutor = _texto('Nombre y apellido de madre, padre o tutor', 40)
    dni_responsable = forms.IntegerField(label='DNI del responsable', min_value=1_000_000, max_value=99_999_999,
                                         widget=forms.NumberInput(attrs={'class': 'form-control'}))
    telefono_responsable = _texto('Teléfono del responsable', 20, inputmode='tel')
    archivo = _archivo('Autorización firmada (si te la pidieron)', required=False)


class DeslindeForm(forms.Form):
    archivo = _archivo('Deslinde firmado (foto o PDF de hasta 2 MB)')


class EntrenadorForm(forms.Form):
    entrenador = forms.ModelChoiceField(label='Tu entrenador en el Kempes', queryset=None, empty_label='Elegí tu entrenador',
                                        widget=forms.Select(attrs={'class': 'form-select'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.socio.condicion import entrenadores
        self.fields['entrenador'].queryset = entrenadores()


def _form_de_asociado(r, datos, archivos):
    from apps.requisitos.asociados import fecha_necesaria
    if r.tipo == Requisito.CERTIFICADO:
        return EmmacAtletaForm(datos, archivos, fecha_evento=fecha_necesaria(r.asociado), solo_emmac=True, para_asociarse=True)
    if r.tipo == Requisito.PAGO:
        c = r.cuota
        return PagoForm(datos, archivos, initial={'monto': c.montoAbonado, 'fecha': c.fechaPago} if c else None,
                        persona=r.asociado.persona, menos=c.pk if c else None)
    return MenorForm(datos, archivos) if r.tipo == Requisito.MENOR else EntrenadorForm(datos, archivos)


def form_de_reenvio(r, datos=None, archivos=None):
    if r.asociado_id:
        return _form_de_asociado(r, datos, archivos)
    insc = r.inscripcion
    if r.tipo == Requisito.CERTIFICADO:
        evento = insc.eventoRelacionado
        return EmmacAtletaForm(datos, archivos, fecha_evento=evento.fechaEvento,
                               solo_emmac=evento.pide_certificado == Eventos.CERTIFICADO_EMMAC)
    if r.tipo == Requisito.PAGO:
        return PagoForm(datos, archivos, initial={'monto': insc.montoAbonado, 'fecha': insc.fechaPago})
    if r.tipo == Requisito.MENOR:
        return MenorForm(datos, archivos)       # no se precargan los datos del adulto: la pagina no pide ingresar
    return DeslindeForm(datos, archivos)
