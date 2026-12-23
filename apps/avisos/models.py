"""
Avisos del portal (la campanita de arriba y el numero en el icono de la app). 18/12/2026.

Hay dos clases de pendientes:
- Avisos personales (este modelo): le llegan a una persona y quedan leidos cuando los abre.
  Por ejemplo: "Tu EMMAC fue rechazado". Mas adelante, los mensajes internos.
- Tareas del staff: no se guardan como aviso, se cuentan en el momento (por ejemplo, los EMMAC
  a verificar). Desaparecen cuando alguien del staff hace la tarea. Ver servicio.tareas_staff().
"""
from django.conf import settings
from django.db import models


class Aviso(models.Model):
    TIPOS = [
        ('emmac_rechazado', 'EMMAC rechazado'),
        ('emmac_verificado', 'EMMAC verificado'),
        ('requisito_rechazado', 'Requisito rechazado'),
        ('inscripcion_ok', 'Inscripción aprobada'),
        ('general', 'Aviso general'),
    ]
    persona = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='avisos')
    tipo = models.CharField(max_length=20, choices=TIPOS, default='general')
    titulo = models.CharField(max_length=120)
    texto = models.CharField(max_length=300, blank=True, default='')
    enlace = models.CharField(max_length=200, blank=True, default='', help_text='Dirección del portal a la que lleva.')
    creado = models.DateTimeField(auto_now_add=True)
    leido_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creado', '-id']
        indexes = [models.Index(fields=['persona', 'leido_en'])]

    def __str__(self):
        return f'{self.persona}: {self.titulo}'

    @property
    def leido(self):
        return self.leido_en is not None


class EmailEnviado(models.Model):
    """Cada email automatico que salio (o fallo) hacia una persona: rechazos, recordatorios, bienvenida, QR (22/12/2026).
    Los masivos tienen su propio registro (apps/emails/models.py, EnvioEmail). Lo escribe registro/correo.py."""
    persona = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name='emails_enviados')
    para = models.CharField(max_length=300)
    asunto = models.CharField(max_length=250)
    plantilla = models.CharField(max_length=80)
    texto = models.TextField(blank=True, default='', help_text='Lo que decía, sin los links. Vacío si podía llevar una clave.')
    ok = models.BooleanField('Salió', default=True, db_index=True)
    error = models.CharField(max_length=300, blank=True, default='')
    creado = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-creado', '-id']
        verbose_name = 'Email automático'
        verbose_name_plural = 'Emails automáticos'

    def __str__(self):
        return f'{self.para}: {self.asunto}'


class NotaPersona(models.Model):
    """Nota interna del staff sobre una persona. No la ve el atleta."""
    persona = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notas_internas')
    texto = models.CharField(max_length=500)
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-creado', '-id']
        verbose_name = 'Nota interna'
        verbose_name_plural = 'Notas internas'

    def __str__(self):
        return f'{self.persona}: {self.texto[:40]}'
