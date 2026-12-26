from django.conf import settings
from django.db import models
from ckeditor.fields import RichTextField


class Bienvenida(models.Model):
    mensaje = RichTextField()
    
    def __str__(self):
        return f"{self.mensaje}"


class Modulo(models.Model):
    """Partes del portal que se prenden y apagan desde Configuracion. Sin registro: apagado."""
    ESCUELA = 'escuela'
    CLAVES = [(ESCUELA, 'Escuela')]

    clave = models.CharField(max_length=30, choices=CLAVES, unique=True)
    activo = models.BooleanField(default=False)
    modificado = models.DateTimeField(auto_now=True)
    modificado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        verbose_name = 'Módulo'
        verbose_name_plural = 'Módulos'

    def __str__(self):
        return f'{self.get_clave_display()}: {"activo" if self.activo else "apagado"}'

    @classmethod
    def esta_activo(cls, clave):
        return cls.objects.filter(clave=clave, activo=True).exists()
