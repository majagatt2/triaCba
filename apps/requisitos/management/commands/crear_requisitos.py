"""
Crea los requisitos de las inscripciones que ya existian, solo para eventos de hoy en adelante.
Sin --aplicar solo cuenta. Las ya aprobadas siguen aprobadas, pero su certificado
sin verificar pasa a la lista de certificados a verificar (Mariano, 20/12/2026). No envia emails ni avisos.
"""
from collections import Counter

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.inscripcion.models import Inscripcion, hoy_cordoba
from apps.requisitos.models import Requisito
from apps.requisitos.servicio import aprobadas_sin_registrar, asegurar
from apps.socio.models import Emmac


class Command(BaseCommand):
    help = 'Crea los requisitos de las inscripciones existentes de los proximos eventos.'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true')

    def handle(self, *args, **opciones):
        qs = (Inscripcion.objects.filter(eventoRelacionado__fechaEvento__gte=hoy_cordoba(), requisitos__isnull=True)
              .select_related('persona', 'eventoRelacionado').order_by('pk'))
        with transaction.atomic():
            ids, cambiadas = [], 0
            for i in qs:
                antes = i.confirm_pago
                asegurar(i)
                ids.append(i.pk)
                cambiadas += antes != i.confirm_pago
            aprobados = Requisito.objects.filter(inscripcion__in=ids, tipo='certificado', estado='aprobado')
            a_verificar = Emmac.objects.filter(requisitos__in=aprobados, verificado=False, rechazado_en=None, a_verificar=False)
            n_verificar = Emmac.objects.filter(pk__in=list(a_verificar.values_list('pk', flat=True))).update(a_verificar=True)
            sin_registrar = aprobadas_sin_registrar().filter(inscripcion__in=ids).count()
            cuenta = Counter(Requisito.objects.filter(inscripcion__in=ids).values_list('tipo', 'estado'))
            if not opciones['aplicar']:
                transaction.set_rollback(True)
        self.stdout.write(f'Inscripciones: {len(ids)} · cambian de estado: {cambiadas}')
        self.stdout.write(f'Aprobadas: pasan a certificados a verificar {n_verificar} · sin fechas cargadas '
                          f'(Carga inicial > Proximos eventos) {sin_registrar}')
        for (tipo, estado), n in sorted(cuenta.items()):
            self.stdout.write(f'  {tipo} · {estado}: {n}')
        self.stdout.write('Aplicado.' if opciones['aplicar'] else 'Prueba: no se guardo nada (agregar --aplicar).')
