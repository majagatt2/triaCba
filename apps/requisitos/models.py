"""
Requisitos de una inscripcion (20/12/2026): certificado medico, pago, autorizacion de menores y deslinde.

Cada requisito se aprueba o se rechaza por separado. Inscripcion.confirm_pago ("Aprobado") y control_pago
("CP") ya no se tildan a mano: los calcula servicio.recalcular() y los sigue usando el resto del portal
(acreditacion, listados, Excel, seguro).

El archivo de cada requisito vive donde ya vivia: el certificado en Emmac (historial de la persona), el
comprobante en Inscripcion.comprobPago. `archivo` es solo para la autorizacion y el deslinde firmados.
"""
from django.conf import settings
from django.db import models

from apps.registro.validators import validate_field_size


class Requisito(models.Model):
    CERTIFICADO, PAGO, MENOR, DESLINDE = 'certificado', 'pago', 'menor', 'deslinde'
    TIPOS = [(CERTIFICADO, 'Certificado médico'), (PAGO, 'Pago'), (MENOR, 'Autorización de menor'),
             (DESLINDE, 'Deslinde y reglamento')]
    PENDIENTE, REENVIADO, RECHAZADO, APROBADO, NO_CORRESPONDE = (
        'pendiente', 'reenviado', 'rechazado', 'aprobado', 'no_corresponde')
    ESTADOS = [(PENDIENTE, 'En revisión'), (REENVIADO, 'Reenviado, en revisión'), (RECHAZADO, 'Rechazado'),
               (APROBADO, 'Aprobado'), (NO_CORRESPONDE, 'No corresponde')]
    A_REVISAR = (PENDIENTE, REENVIADO)          # lo que tiene que mirar la Asociacion

    inscripcion = models.ForeignKey('inscripcion.Inscripcion', on_delete=models.CASCADE, related_name='requisitos')
    tipo = models.CharField(max_length=12, choices=TIPOS)
    estado = models.CharField(max_length=15, choices=ESTADOS, default=PENDIENTE, db_index=True)
    emmac = models.ForeignKey('socio.Emmac', null=True, blank=True, on_delete=models.SET_NULL,
                              related_name='requisitos', verbose_name='Certificado presentado')
    archivo = models.FileField(upload_to='media/requisitos', null=True, blank=True, validators=[validate_field_size])
    motivo = models.CharField('Motivo del rechazo', max_length=300, blank=True, default='')
    nota = models.CharField('Nota interna', max_length=300, blank=True, default='',
                            help_text='La escribe quien aprueba (ej: aprobado por promoción). No la ve el atleta.')
    automatico = models.BooleanField('Aprobado por el sistema', default=False)
    revisado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='+')
    revisado_en = models.DateTimeField(null=True, blank=True)
    recordatorio_en = models.DateTimeField('Último recordatorio', null=True, blank=True)

    class Meta:
        verbose_name = 'requisito'
        verbose_name_plural = 'requisitos'
        ordering = ['inscripcion', 'id']
        constraints = [models.UniqueConstraint(fields=['inscripcion', 'tipo'], name='requisito_unico_por_tipo')]

    def __str__(self):
        return f'{self.get_tipo_display()} · {self.inscripcion.persona} · {self.get_estado_display()}'

    @property
    def a_revisar(self):
        return self.estado in self.A_REVISAR


class RequisitoCambio(models.Model):
    """Historial: cada vez que un requisito cambia de estado, quien lo cambio y que archivo se reemplazo."""
    requisito = models.ForeignKey(Requisito, on_delete=models.CASCADE, related_name='cambios')
    fecha = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name='+', help_text='Vacío: lo hizo el sistema o el atleta desde el link.')
    estado = models.CharField(max_length=15, choices=Requisito.ESTADOS)
    detalle = models.CharField(max_length=300, blank=True, default='')
    archivo_anterior = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        verbose_name = 'cambio de requisito'
        verbose_name_plural = 'cambios de requisitos'
        ordering = ['-fecha', '-id']

    @property
    def archivo_anterior_url(self):
        return settings.MEDIA_URL + self.archivo_anterior if self.archivo_anterior else ''
