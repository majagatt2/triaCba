"""
Revisa las posiciones de resultados ya importados contra los tiempos (general, sexo y categoría, por modalidad).
Sin --aplicar solo muestra lo que cambiaría. Las posiciones del archivo quedan guardadas en posiciones_archivo.

    python manage.py recalcular_posiciones --evento 41
    python manage.py recalcular_posiciones --evento 41 --aplicar
    python manage.py recalcular_posiciones --todas
    python manage.py recalcular_posiciones --evento 17 --completar categoria [--aplicar]

Con --completar no se corrige nada: solo se numeran (1, 2, 3 por tiempo) las posiciones de ese tipo que el archivo
original no traía para nadie del grupo. Lo que ya tiene número no se toca.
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
        parser.add_argument('--completar', choices=['categoria', 'sexo'],
                            help='Numerar por tiempo las posiciones que el archivo no traía')
        parser.add_argument('--aplicar', action='store_true', help='Guardar los cambios (si no, solo los muestra)')

    def handle(self, evento=None, importacion=None, todas=False, completar=None, aplicar=False, **opciones):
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
        if completar:
            return self.completar(imps, 'posicion_' + completar, aplicar)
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

    def completar(self, imps, campo, aplicar):
        total = 0
        for imp in imps:
            resultados = list(imp.resultados.select_related('persona').order_by('pk'))
            res.recalcular_posiciones(resultados)
            faltaban = [r for r in resultados if campo in getattr(r, 'completadas', {})]
            self.stdout.write(f'Importación {imp.pk} · evento {imp.evento_id} {imp.evento.nombreEvento}: '
                              f'{len(faltaban)} sin posición de {NOMBRES[campo]}')
            for r in sorted(faltaban, key=lambda r: (r.modalidad, r.categoria, getattr(r, campo))):
                self.stdout.write(f'   {r.modalidad} · {r.categoria} · {getattr(r, campo)}° {r.nombre} · {r.tiempo_texto}')
            if aplicar and faltaban:
                Resultado.objects.bulk_update(faltaban, [campo])      # solo ese campo: las correcciones no se guardan
            total += len(faltaban)
        self.stdout.write(self.style.SUCCESS(f'{total} posiciones {"completadas" if aplicar else "a completar (no se guardó nada; usar --aplicar)"}.'))
