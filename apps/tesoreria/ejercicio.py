"""
Ejercicio contable de la Asociacion: del 1 de abril al 31 de marzo del año siguiente
(ej. 2026/27 = 01/04/2026 al 31/03/2027).
"""
from datetime import date, timedelta

MES_INICIO = 4      # abril


def rango(anio):
    """(desde, hasta) del ejercicio que empieza en `anio`."""
    return date(anio, MES_INICIO, 1), date(anio + 1, MES_INICIO, 1) - timedelta(days=1)


def anio_de(fecha):
    """Año de inicio del ejercicio al que pertenece la fecha."""
    return fecha.year if fecha.month >= MES_INICIO else fecha.year - 1


def nombre(anio):
    return f'{anio}/{str(anio + 1)[-2:]}'
