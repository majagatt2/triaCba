from django import forms

from .envios import EMAIL_ASOCIACION, GRUPOS
from .models import Newsletter

TAMANO_MAX_ADJUNTOS_MB = 8   # Gmail admite hasta 25 MB por mail; se deja margen


class VariosArchivos(forms.ClearableFileInput):
    allow_multiple_selected = True


class VariosArchivosField(forms.FileField):
    """Campo para subir varios archivos juntos (en Django 5 el FileField comun valida uno solo)."""

    def clean(self, data, initial=None):
        if isinstance(data, (list, tuple)):
            return [super(VariosArchivosField, self).clean(d, initial) for d in data]
        return super().clean(data, initial)


class NewsletterCreationForm(forms.ModelForm):
    adjuntos = VariosArchivosField(
        required=False, label='Adjuntos (imágenes o PDF)',
        widget=VariosArchivos(attrs={'accept': 'image/*,.pdf', 'class': 'form-control'}),
        help_text=f'Opcional. Van adjuntos a cada mail (máximo {TAMANO_MAX_ADJUNTOS_MB} MB en total). '
                  'Para que una imagen se vea DENTRO del texto, usá el botón de imagen del editor.')

    class Meta:
        model = Newsletter
        fields = ['subject', 'body', 'email', 'bcc', 'status']
        labels = {
            'subject': 'Asunto',
            'body': 'Mensaje',
            'email': 'Para',
            'bcc': 'Destinatarios',
            'status': 'Acción',
        }
        widgets = {
            'subject': forms.TextInput(attrs={'class': 'form-control'}),
            # el cuerpo usa el editor del modelo (RichTextUploadingField): permite imagenes, links, formato
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, eventos=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['email'].initial = EMAIL_ASOCIACION
        self.fields['email'].help_text = 'Además del grupo elegido. Normalmente la cuenta de la Asociación.'
        opciones = list(GRUPOS) + [(str(e.pk), f'Inscriptos: {e}') for e in eventos]
        self.fields['bcc'].widget = forms.Select(choices=opciones, attrs={'class': 'form-select'})
        self.fields['status'].choices = [('Borrador', 'Guardar como borrador'), ('Publicar', 'Enviar al grupo')]

    def archivos(self):
        return self.files.getlist('adjuntos') if self.files else []

    def clean(self):
        datos = super().clean()
        total = sum(a.size for a in self.archivos())
        if total > TAMANO_MAX_ADJUNTOS_MB * 1024 * 1024:
            raise forms.ValidationError(f'Los adjuntos suman {total / 1024 / 1024:.1f} MB; el máximo es '
                                        f'{TAMANO_MAX_ADJUNTOS_MB} MB.')
        return datos


class RecordatorioForm(forms.ModelForm):
    class Meta:
        from .models import RecordatorioRenovacion
        model = RecordatorioRenovacion
        fields = ['activo', 'asunto', 'texto']
        widgets = {
            'asunto': forms.TextInput(attrs={'class': 'form-control'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
        help_texts = {
            'asunto': 'Podés usar {nombre} y {vence}: se reemplazan por el nombre del socio y la fecha de vencimiento.',
            'texto': 'También acá podés usar {nombre} y {vence}.',
        }
