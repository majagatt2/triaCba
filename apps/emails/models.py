from django.db import models
from apps.usuarios.models import Persona
from ckeditor_uploader.fields import RichTextUploadingField

# Create your models here.


class Newsletter(models.Model):

    EMAIL_STATUS_CHOICES = (
        ('Borrador', "Borrador"),
        ('Publicar', 'Publicar')
    )

    name = models.CharField(max_length=250, default="", blank=True)
    subject = models.CharField(max_length=250)
    #body = models.TextField(blank=True, null=True)
    body = RichTextUploadingField(blank=True, null=True)
    email = models.CharField(("TO (email)"), max_length=250)
    bcc = models.CharField(("BCC"), max_length=250)
    created = models.DateTimeField(auto_now_add=True)

    status = models.CharField(max_length=10, choices=EMAIL_STATUS_CHOICES)

    def __str__(self):
        return self.name

    def get_email(self):
        return Persona.objects.filter(email=self)

    class Meta:
        ordering = ('-created',)


class NewsletterAdjunto(models.Model):
    """Archivo adjunto de un email masivo (imagen, PDF...). Va adjunto a cada envio."""
    newsletter = models.ForeignKey(Newsletter, on_delete=models.CASCADE, related_name='adjuntos')
    archivo = models.FileField(upload_to='emails/adjuntos/')

    def __str__(self):
        return self.archivo.name.rsplit('/', 1)[-1]


class EnvioEmail(models.Model):
    """Un destinatario de un email masivo. Los envios se hacen de a tandas (ver apps/emails/envios.py)
    para no pasar el limite diario de Gmail, que si se supera bloquea tambien los mails de inscripcion."""
    PENDIENTE, ENVIADO, ERROR, CANCELADO = 'pendiente', 'enviado', 'error', 'cancelado'
    ESTADOS = ((PENDIENTE, 'Pendiente'), (ENVIADO, 'Enviado'), (ERROR, 'Error'),
               (CANCELADO, 'No se envía (detenido o repetido)'))

    newsletter = models.ForeignKey(Newsletter, on_delete=models.CASCADE, related_name='envios')
    email = models.EmailField()
    estado = models.CharField(max_length=10, choices=ESTADOS, default=PENDIENTE, db_index=True)
    creado = models.DateTimeField(auto_now_add=True)
    enviado_en = models.DateTimeField(null=True, blank=True, db_index=True)
    error = models.TextField(blank=True, default='')

    class Meta:
        ordering = ('id',)
        constraints = [models.UniqueConstraint(fields=['newsletter', 'email'], name='envio_unico_por_email')]

    def __str__(self):
        return f'{self.email} ({self.estado})'


TEXTO_RECORDATORIO = (
    '<p>Te recordamos que tu año asociativo está por terminar.</p>'
    '<p>Renovar es simple: entrás al portal, revisás tus datos y subís el comprobante de pago.</p>'
    '<p>¡Gracias por ser parte del triatlón de Córdoba!</p>'
)


class RecordatorioRenovacion(models.Model):
    """Texto del mail automatico que avisa que la asociacion esta por vencer (uno solo, lo edita
    la Asociacion desde Emails > Recordatorio de vencimiento). En el asunto y el texto se pueden
    usar {nombre} y {vence}."""
    activo = models.BooleanField('Enviar automáticamente', default=True)
    asunto = models.CharField(max_length=200, default='{nombre}, tu asociación vence el {vence}')
    texto = RichTextUploadingField('Texto', default=TEXTO_RECORDATORIO)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Recordatorio de vencimiento'
        verbose_name_plural = 'Recordatorio de vencimiento'

    def __str__(self):
        return 'Recordatorio de vencimiento'

    @classmethod
    def actual(cls):
        return cls.objects.order_by('pk').first() or cls.objects.create()
