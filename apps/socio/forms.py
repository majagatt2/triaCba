from django import forms
from apps.socio.models import *
from django.forms.fields import DateField, ImageField





class SocioForm(forms.ModelForm):
   #fecha = DateField(widget=forms.widgets.DateInput(attrs={'type': 'date'}), )
    emmac_file = forms.FileField(widget=forms.FileInput(attrs={'class': 'form-control','accept': 'image/jpg,image/jpeg,image/png'}), label="Adjuntar foto de emmac. Sólo formato jpg o png hasta 2Mb", required=False)

    entrenador = forms.ModelChoiceField(widget=forms.Select(attrs={'class': 'form-control'}), required=True, queryset=EntrenadoresKempe.objects.filter(
        habilitado=True), label="Selecciona tu entrenador en Kempes*. Si no tienes, selecciona 'Sin Entrenador'", initial=12)

    fecha_emision_emmac = DateField(widget=forms.widgets.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}), required=False)

    #fechaPago = DateField(widget=forms.widgets.DateInput(attrs={'type': 'date', 'class': 'form-control'}), label='Fecha de Pago del Comprobante*:')

    mail_responsable = forms.EmailField(
        widget=forms.EmailInput(attrs={'class': 'form-control'}), required=False, )

    numero_emmac = forms.CharField(widget=forms.TextInput(attrs={
        'class': 'form-control', 'placeholder': 'Ingrese su número de emmac '}), max_length=8, required=False, label='Numero de Emmac*')

    obra_social = forms.CharField(widget=forms.TextInput(attrs={
        'class': 'form-control', 'placeholder': 'Siglas de su obra social actual'}), max_length=60, required=True, label='Obra Social*', error_messages={'required':'Este dato es requerido','max_length': 'Hasta 60 caracteres'})




    class Meta:
        model = Asociado
        fields = ( 'con_entrenador','entrenador','fecha_emision_emmac', 'emmac_file','numero_emmac','obra_social', 'responsable_tutor','relacion_legal', 'dni_responsable', 'mail_responsable','telefono_responsable')

        labels = {
                #'fecha':'Fecha: se toma como referecia fecha pago contado o primera cuota',
                #'tipoAsociado': 'Tipo de Asociado*',
                'fecha_emision_emmac': 'Fecha emisión Emmac*',
                #'emmac_file': 'Adjuntar foto de emmac. Sólo formato jpg o png hasta 2Mb',
                'obra_social':'Obra Social*',
                'con_entrenador':'Tenes entrenador en el Kempes?:*',
                #'entrenador':"Selecciona tu entrenador en polo Kempes. Si no tienes, seleccion 'Sin Entrenador'",
                'responsable_tutor': 'Responsable Tutor',
                'relacion_legal: Relación legal con responsable tutor'
                'dni_responsable':' DNI responsable tutor',
                'mail_responsable':' email responsable tutor',
                'telefono_responsable':' Teléfono responsable tutor',
                  }

        widgets = {
            'tipoAsociado': forms.Select(attrs={'class': 'form-control'}),
            'con_entrenador': forms.Select(attrs={'class': 'form-control'}),
            'entrenador': forms.Select(attrs={'class': 'form-control'}),
            #'fecha_emision_emmac': forms.DateInput(attrs={'class': 'form-control'}),
            'numero_emmac': forms.TextInput(attrs={'class': 'form-control'}),
            'obra_social': forms.TextInput(attrs={'class': 'form-control'}),
            'responsable_tutor': forms.TextInput(attrs={'class': 'form-control'}),
            'relacion_legal': forms.Select(attrs={'class': 'form-control'}),
            'dni_responsable': forms.NumberInput(attrs={'class': 'form-control'}),
            'telefono_responsable': forms.TextInput(attrs={'class': 'form-control'}),

        }



class PagosSocioForm(forms.ModelForm):

    fechaPago = DateField(widget=forms.widgets.DateInput(
        attrs={'type': 'date', 'class': 'form-control'}), label='Fecha de Pago del Comprobante*:')
    comentario = forms.CharField(widget=forms.TextInput(attrs={
        'class': 'form-control', 'placeholder': 'Breve comentario si necesitas'}), max_length=150, required=False, label='Comentario')


    comprobPago = forms.FileField(widget=forms.FileInput(
        attrs={'accept': 'application/pdf,image/jpg,image/jpeg,image/png', 'class': 'form-control'}), label="Adjunte el comprobante de Pago* - Sólo jpg, jpeg, png y pdf hasta 2Mb*", required=True)

    def __init__(self, *args, persona=None, exigir_monto=True, **kwargs):
        """Con `persona` controla que el comprobante no este ya cargado y, salvo exigir_monto=False (asociarse: depende
        del precio de la opcion, ver controlar_pedido), que escriba el importe."""
        super().__init__(*args, **kwargs)
        self.persona, self.exigir_monto = persona, exigir_monto
        if persona:
            self.fields['montoAbonado'].required = False      # lo controlan clean_montoAbonado o controlar_pedido, con mensaje claro

    def clean_montoAbonado(self):
        monto = self.cleaned_data.get('montoAbonado')
        if monto is not None and monto < 0:
            raise forms.ValidationError('El importe no puede ser negativo. Si te equivocaste en un pago anterior, escribinos y lo corregimos.')
        if self.persona and self.exigir_monto and not monto:
            raise forms.ValidationError('Escribí el importe que pagaste.')
        return monto

    def clean(self):
        datos = super().clean()
        if self.persona and datos.get('comprobPago') and not (datos.get('comentario') or '').strip():
            from apps.socio.condicion import comprobante_repetido
            repetido = comprobante_repetido(self.persona, datos['comprobPago'])
            if repetido:
                self.add_error('comprobPago', f'Ese comprobante ya lo cargaste: {repetido}. Si con una sola transferencia pagaste '
                                              'dos cosas, contalo en Comentario y volvé a confirmar.')
        return datos

    class Meta:
        model = AsociadoPagos

        fields = ('opcionElegida', 'tipoAsociadoPago', 'formaPago', 'montoDebeAbonar',
                  'montoAbonado', 'comentario', 'fechaPago', 'comprobPago')

        labels = {
            'opcionElegida': 'Seleccione el tipo de Asociado y la forma de pago elegida*:',
            'tipoAsociadoPago': 'Tipo Asociado actual*:',
            'formaPago': 'Forma de Pago elegida*:',
            'montoDebeAbonar': 'Monto que corresponde abonar*:',
            'montoAbonado': 'Monto que Usted abonó*:',

        }

        widgets = {
            'opcionElegida': forms.Select(attrs={'class': 'form-control'}),

            'formaPago': forms.Select(attrs={'class': 'form-control'}),
            'montoDebeAbonar': forms.Select(attrs={'class': 'form-control'}),
            'montoAbonado': forms.NumberInput(attrs={'class': 'form-control'}),
            'fechaPago': forms.DateInput(attrs={'class': 'form-control'}),


        }



class EditSocioForm(forms.ModelForm):

    mail_responsable = forms.EmailField(
       widget=forms.EmailInput(attrs={'class': 'form-control'}), required=False, )


    class Meta:
        model = Asociado
        fields = ( 'emmac_file', 'numero_emmac','obra_social','con_entrenador',
                   'responsable_tutor', 'dni_responsable', 'telefono_responsable')

        labels = {
            #'fecha':'Fecha: se toma como referecia fecha pago contado o primera cuota',
            'emmac_file': 'Foto Emmac',
            'obra_social': 'Obra Social*',
            'con_entrenador': 'Tenes entrenador en el Kempes?:',
            'responsable_tutor': 'Responsable Tutor',
            'relacion_legal: Relación legal con responsable tutor'
            'dni_responsable': ' DNI responsable tutor',
            'mail_responsable': ' email responsable tutor',
            'telefono_responsable': ' Teléfono responsable tutor',
        }

        widgets = {

            'con_entrenador': forms.Select(attrs={'class': 'form-control'}),
            'numero_emmac': forms.TextInput(attrs={'class': 'form-control'}),
            'obra_social': forms.TextInput(attrs={'class': 'form-control'}),
            'responsable_tutor': forms.TextInput(attrs={'class': 'form-control'}),
            'relacion_legal': forms.Select(attrs={'class': 'form-control'}),
            'dni_responsable': forms.NumberInput(attrs={'class': 'form-control'}),
            'telefono_responsable': forms.TextInput(attrs={'class': 'form-control'}),


        }





# ---------------------------------------------------------------------------------------------
# EMMAC que sube el atleta (desde "Mis certificados medicos" o al inscribirse). 18/12/2026.
# ---------------------------------------------------------------------------------------------
from datetime import timedelta as _td

LIMITE_MB = 2

EMMAC_EXTENSIONES = ('.jpg', '.jpeg', '.png', '.webp', '.pdf')
EMMAC_ACCEPT = 'image/jpeg,image/png,image/webp,application/pdf'


def validar_archivo_emmac(archivo):
    nombre = (getattr(archivo, 'name', '') or '').lower()
    if not nombre.endswith(EMMAC_EXTENSIONES):
        raise forms.ValidationError('Subí una foto (jpg o png) o un PDF del certificado.')
    tam = getattr(archivo, 'size', None) or 0
    if tam > LIMITE_MB * 1024 * 1024:
        raise forms.ValidationError(f'El tamaño máximo es de {LIMITE_MB} MB y el archivo pesa {tam / 1024 / 1024:.1f} MB.'.replace('.', ',', 1))


def validar_fechas_emmac(emision, vencimiento, hoy, vencido_ok=False):
    """Errores por campo (dict) de las fechas que declara el atleta."""
    errores = {}
    if emision and emision > hoy:
        errores['emision'] = 'La fecha de emisión no puede ser posterior a hoy.'
    if emision and vencimiento:
        if vencimiento <= emision:
            errores['vencimiento'] = 'El vencimiento tiene que ser posterior a la emisión.'
        elif vencimiento > emision + _td(days=731):
            # En el EMMAC manda la vigencia impresa por la Provincia, que puede pasar el año (Mariano,
            # 21/12/2026: uno del 13/10/2026 al 13/12/2027). Este tope solo ataja errores de tipeo en el año.
            errores['vencimiento'] = 'Son más de 2 años desde la emisión: revisá el año del vencimiento.'
    if vencimiento and vencimiento < hoy and not vencido_ok and 'vencimiento' not in errores:
        errores['vencimiento'] = 'Este certificado ya está vencido: hace falta uno vigente.'
    return errores


def validar_certificado(datos, hoy, fecha_evento=None, solo_emmac=False, vencido_ok=False, para_asociarse=False):
    """Errores por campo de un certificado (tipo, emision, vencimiento). Si no es EMMAC, completa el
    vencimiento en `datos`: 1 año desde la emision (no lo carga el atleta)."""
    from apps.socio.emmac import vencimiento_otro
    emmac = datos.get('tipo') != Emmac.TIPO_OTRO
    emision = datos.get('emision')
    if not emmac:
        datos['vencimiento'] = vencimiento_otro(emision) if emision else None
    vence = datos.get('vencimiento')
    errores = {}
    if solo_emmac and not emmac:
        errores['tipo'] = 'Para tener acceso al Kempes hace falta el EMMAC.' if para_asociarse else 'Para este evento hace falta el EMMAC.'
    if not emision:
        errores['emision'] = 'Cargá la fecha de emisión que figura en el certificado.'
    if emmac and not vence:
        errores['vencimiento'] = 'Cargá el vencimiento que figura en el certificado.'
    for campo, error in validar_fechas_emmac(emision, vence, hoy, vencido_ok).items():
        errores.setdefault(campo, error)
    if vence and fecha_evento and vence < fecha_evento and 'vencimiento' not in errores:
        errores['vencimiento'] = (f'Este {"EMMAC" if emmac else "certificado"} vence antes {"de que empiece tu período" if para_asociarse else "del evento"} '
                                  f'({fecha_evento:%d/%m/%Y}): hace falta uno vigente ese día.')
    if not emmac and 'vencimiento' in errores:       # ese campo no se ve: el error va en la emision
        errores.setdefault('emision', errores.pop('vencimiento') + ' Vale 1 año desde la emisión.')
        errores.pop('vencimiento', None)
    return errores


def campo_tipo(**attrs):
    return forms.ChoiceField(label='¿Qué certificado es?', choices=Emmac.TIPOS, required=False,
                             widget=forms.Select(attrs={'class': 'form-select', 'data-emmac': 'tipo', **attrs}))


def campo_nombre_tipo():
    return forms.CharField(label='¿Cuál? (opcional)', max_length=60, required=False,
                           widget=forms.TextInput(attrs={'class': 'form-control', 'data-emmac': 'nombre',
                                                         'placeholder': 'Ej: médico particular, oficial de otra provincia'}))


class _Fecha(forms.DateInput):
    input_type = 'date'

    def __init__(self, **kw):
        super().__init__(format='%Y-%m-%d', attrs={'class': 'form-control', **kw})


class EmmacAtletaForm(forms.Form):
    archivo = forms.FileField(label='Foto o PDF del certificado',
                              widget=forms.FileInput(attrs={'class': 'form-control', 'accept': EMMAC_ACCEPT}),
                              validators=[validar_archivo_emmac])
    tipo = campo_tipo()
    nombre_tipo = campo_nombre_tipo()
    emision = forms.DateField(label='Fecha de emisión', widget=_Fecha(**{'data-emmac': 'emision'}))
    vencimiento = forms.DateField(label='Vencimiento (el que figura en el certificado)', required=False,
                                  widget=_Fecha(**{'data-emmac': 'vencimiento'}),
                                  help_text='Te lo proponemos con tu cumpleaños: corregilo con lo que dice el certificado.')

    def __init__(self, *args, fecha_evento=None, solo_emmac=False, para_asociarse=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fecha_evento, self.solo_emmac, self.para_asociarse = fecha_evento, solo_emmac, para_asociarse

    def clean(self):
        datos = super().clean()
        from apps.socio.situacion import hoy_cordoba
        datos['tipo'] = datos.get('tipo') or Emmac.TIPO_EMMAC
        for campo, error in validar_certificado(datos, hoy_cordoba(), self.fecha_evento, self.solo_emmac,
                                                para_asociarse=self.para_asociarse).items():
            if campo not in self.errors:
                self.add_error(campo, error)
        return datos
