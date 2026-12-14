"""
Revisa las posiciones de resultados ya importados contra los tiempos (general, sexo y categoría, por modalidad).
Sin --aplicar solo muestra lo que cambiaría. Las posiciones del archivo quedan guardadas en posiciones_archivo.

    python manage.py recalcular_posiciones --evento 41
    python manage.py recalcular_posiciones --evento 41 --aplicar
    python manage.py recalcular_posiciones --todas
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.inscripcion import resultados as res
from apps.inscripcion.models import Eventos, ImportacionResultados, Resultado

NOMBRES = {'posicion': 'gral', 'posicion_sexo': 'sexo', 'posicion_categoria': 'cat'}


class Command(BaseCommand):
    help = 'Recalcula las posiciones de resultados importados según los tiempos.'

    def add_arguments(self, parser):
        parser.add_argument('--evento', type=int, help='Todas las importaciones de ese día')
        parser.add_argument('--importacion', type=int)
        parser.add_argument('--todas', action='store_true')
        parser.add_argument('--aplicar', action='store_true', help='Guardar los cambios (si no, solo los muestra)')

    def handle(self, evento=None, importacion=None, todas=False, aplicar=False, **opciones):
        imps = ImportacionResultados.objects.select_related('evento').order_by('evento__fechaEvento', 'pk')
        if importacion:
            imps = imps.filter(pk=importacion)
        elif evento:
            e = Eventos.objects.filter(pk=evento).first()
            if not e:
                raise CommandError(f'No existe el evento {evento}.')
            imps = imps.filter(pk__in=res.importaciones_del_dia(e))
        elif not todas:
            raise CommandError('Indicá --evento N, --importacion N o --todas.')
        total = 0
        for imp in imps:
            resultados = list(imp.resultados.select_related('persona'))
            cambiados = res.recalcular_posiciones(resultados)
            estado = 'confirmada' if imp.confirmada else 'sin confirmar'
            self.stdout.write(f'Importación {imp.pk} · evento {imp.evento_id} {imp.evento.nombreEvento} ({estado}): '
                              f'{len(cambiados)} con cambios')
            for r in cambiados:
                detalle = ', '.join(f'{NOMBRES[c]} {a}→{b}' for c, (a, b) in r.correccion.items())
                self.stdout.write(f'   {r.modalidad} · {r.categoria} · {r.nombre} · {r.tiempo_texto}: {detalle}')
            if aplicar and cambiados:
                with transaction.atomic():
                    Resultado.objects.bulk_update(cambiados, list(res.POSICIONES) + ['posiciones_archivo'])
            total += len(cambiados)
        self.stdout.write(self.style.SUCCESS(f'{total} resultados {"corregidos" if aplicar else "a corregir (no se guardó nada; usar --aplicar)"}.'))
