"""
Carga resultados desde un enlace publicado (Time Control online, Google Sheets, Drive o acortado) para un evento
del portal. Quedan SIN CONFIRMAR: se revisan y confirman desde Eventos > reloj o desde Carreras.

    python manage.py importar_resultados_enlace 37 https://www.timecontrolonline.com.ar/eventos/<id>/resultados
"""
from django.core.management.base import BaseCommand, CommandError

from apps.inscripcion import resultados as res
from apps.inscripcion.models import Eventos
from apps.inscripcion.resultados_enlace import EnlaceInvalido, descargar


class Command(BaseCommand):
    help = 'Trae resultados desde un enlace y los deja para revisar (sin confirmar).'

    def add_arguments(self, parser):
        parser.add_argument('evento', type=int)
        parser.add_argument('enlace')

    def handle(self, evento, enlace, **opciones):
        try:
            e = Eventos.objects.get(pk=evento)
        except Eventos.DoesNotExist:
            raise CommandError(f'No existe el evento {evento}: no se importa.')
        try:
            proveedor, contenido = descargar(enlace)
            imp = res.preparar(e, contenido, enlace, None, proveedor=proveedor)
        except (EnlaceInvalido, ValueError) as err:
            raise CommandError(f'{e.pk} {e.nombreEvento}: {err}')
        con_parciales = imp.resultados.exclude(parciales=[]).count()
        self.stdout.write(f'OK evento {e.pk} {e.fechaEvento} {e.nombreEvento}: {imp.filas} filas, '
                          f'{imp.vinculados} vinculadas, {con_parciales} con parciales ({proveedor}) imp={imp.pk}')
