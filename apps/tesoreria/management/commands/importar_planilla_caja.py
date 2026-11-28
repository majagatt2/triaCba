"""python manage.py importar_planilla_caja "MOVIMIENTO CAJA Y BANCO.xlsx"  (se puede repetir: no duplica)."""
from django.core.management.base import BaseCommand

from apps.tesoreria.importacion import importar


class Command(BaseCommand):
    help = 'Importa la hoja CAJA (y Proveedores) de la planilla de Tesorería.'

    def add_arguments(self, parser):
        parser.add_argument('archivo')

    def handle(self, *args, archivo, **kw):
        importar(archivo, log=self.stdout.write)
