"""
Suma al circuito de Aprobaciones las altas y renovaciones que ya estaban cargadas y sin activar (29/12/2026).
Sin --aplicar solo muestra que haria (cantidades e ids, sin datos personales). No envia emails ni avisos.
Tambien une el pago informado a los pedidos que quedaron sin el.
Con --menos se dejan afuera carnets por id.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.inscripcion.models import hoy_cordoba
from apps.requisitos.asociados import asegurar, sin_circuito, unir_pagos


class Command(BaseCommand):
    help = 'Crea los requisitos de los asociados pendientes de activar.'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true')
        parser.add_argument('--menos', type=int, nargs='*', default=[], help='Ids de carnets que no se tocan.')

    def handle(self, *args, **opciones):
        activados = 0
        with transaction.atomic():
            pendientes = [a for a in sin_circuito() if a.get_vencimiento >= hoy_cordoba() and a.pk not in opciones['menos']]
            for a in pendientes:
                asegurar(a, avisar=False)
                activados += a.estado
                estados = ', '.join(f'{r.tipo} {r.estado}' + (' (sin pago informado)' if r.tipo == 'pago' and not r.cuota_id else '')
                                    for r in a.requisitos.order_by('pk'))
                self.stdout.write(f'  carnet {a.pk}: {estados}{" -> SE ACTIVA" if a.estado else ""}')
            unidos = unir_pagos(opciones['menos'])
            for r in unidos:
                self.stdout.write(f'  carnet {r.asociado_id}: se le une el pago {r.cuota_id}')
            if not opciones['aplicar']:
                transaction.set_rollback(True)
        self.stdout.write(f'Pedidos sin activar: {len(pendientes)} · se activan solos porque ya tienen todo: {activados}')
        self.stdout.write(f'Pagos informados que estaban sin unir: {len(unidos)}')
        self.stdout.write('Aplicado.' if opciones['aplicar'] else 'Prueba: no se guardo nada (agregar --aplicar).')
