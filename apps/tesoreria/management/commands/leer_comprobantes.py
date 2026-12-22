"""Lee los comprobantes de pago y une los ingresos que coinciden (ver apps/tesoreria/comprobantes.py). Tambien corre cada hora solo."""
from django.core.management.base import BaseCommand

from apps.tesoreria.comprobantes import pasada


class Command(BaseCommand):
    help = 'Busca el numero de operacion de cada ingreso en los comprobantes que subieron los atletas.'

    def add_arguments(self, parser):
        parser.add_argument('--limite', type=int, default=200)
        parser.add_argument('--segundos', type=int, default=900)

    def handle(self, *args, **o):
        self.stdout.write('%d códigos · %d comprobantes leídos · %d ingresos unidos' % pasada(o['limite'], o['segundos']))
