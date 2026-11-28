"""
python manage.py achicar_fotos                      -> modo prueba: dice cuanto se ahorraria, no cambia nada
python manage.py achicar_fotos --aplicar eventos    -> achica de verdad las fotos de media/media/eventos
"""
import os
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.registro.fotos import CALIDAD, LADO_MAX, achicar_archivo


def mb(n):
    return f'{n / 1048576:,.0f} MB'.replace(',', '.')


class Command(BaseCommand):
    help = 'Achica las fotos viejas guardadas en media (1600 px, JPEG 80). Sin --aplicar es solo una prueba.'

    def add_arguments(self, parser):
        parser.add_argument('carpetas', nargs='*', help='Subcarpetas de media/media (eventos, fotoDni...). Vacio = todas.')
        parser.add_argument('--aplicar', action='store_true', help='Reemplazar los archivos (sin esto no se cambia nada).')
        parser.add_argument('--minimo-kb', type=int, default=400, help='No tocar archivos mas chicos que esto (KB).')
        parser.add_argument('--lado', type=int, default=LADO_MAX)
        parser.add_argument('--calidad', type=int, default=CALIDAD)
        parser.add_argument('--limite', type=int, default=0, help='Procesar solo los primeros N archivos (para probar).')

    def handle(self, *args, **o):
        base = os.path.join(settings.MEDIA_ROOT, 'media')
        carpetas = o['carpetas'] or sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)))
        modo = 'APLICANDO' if o['aplicar'] else 'PRUEBA (no se cambia nada)'
        self.stdout.write(f'{modo} · lado {o["lado"]} px · calidad {o["calidad"]} · desde {o["minimo_kb"]} KB')
        total_antes = total_despues = total_cambiados = total_errores = 0
        inicio = time.time()
        for carpeta in carpetas:
            raiz = os.path.join(base, carpeta)
            antes = despues = cambiados = errores = vistos = 0
            for dirpath, _, archivos in os.walk(raiz):
                for nombre in archivos:
                    if nombre.startswith('.achicando-'):
                        continue
                    ruta = os.path.join(dirpath, nombre)
                    if os.path.getsize(ruta) < o['minimo_kb'] * 1024:
                        continue
                    vistos += 1
                    if o['limite'] and vistos > o['limite']:
                        break
                    try:
                        a, d = achicar_archivo(ruta, aplicar=o['aplicar'], lado=o['lado'], calidad=o['calidad'])
                    except Exception as e:   # foto dañada, formato raro: se deja como esta
                        errores += 1
                        self.stderr.write(f'  no se pudo: {ruta[len(base) + 1:]} ({e.__class__.__name__})')
                        continue
                    antes += a
                    despues += d
                    cambiados += a != d
            self.stdout.write(f'{carpeta}: {cambiados} fotos · {mb(antes)} -> {mb(despues)} · ahorro {mb(antes - despues)}'
                              + (f' · {errores} con error' if errores else ''))
            total_antes += antes
            total_despues += despues
            total_cambiados += cambiados
            total_errores += errores
        self.stdout.write(self.style.SUCCESS(
            f'TOTAL: {total_cambiados} fotos · ahorro {mb(total_antes - total_despues)} · {time.time() - inicio:.0f} s'
            + ('' if o['aplicar'] else ' · (prueba: no se cambió nada; agregar --aplicar para hacerlo)')))
