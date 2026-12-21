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
