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
    monto = forms.IntegerField(label='Monto total que abonaste', min_value=0, max_value=99_999_999, required=False,
                               widget=forms.NumberInput(attrs={'class': 'form-control'}))
    fecha = forms.DateField(label='Fecha de pago', required=False,
                            widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}))


class MenorForm(forms.Form):
    responsable_tutor = _texto('Nombre y apellido de madre, padre o tutor', 40)
    dni_responsable = forms.IntegerField(label='DNI del responsable', min_value=1_000_000, max_value=99_999_999,
                                         widget=forms.NumberInput(attrs={'class': 'form-control'}))
    telefono_responsable = _texto('Teléfono del responsable', 20, inputmode='tel')
    archivo = _archivo('Autorización firmada (si te la pidieron)', required=False)


class DeslindeForm(forms.Form):
    archivo = _archivo('Deslinde firmado (foto o PDF de hasta 2 MB)')


def form_de_reenvio(r, datos=None, archivos=None):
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
