"""
Ejercicio contable de la Asociacion: empieza el 1 de abril y termina el ultimo dia de febrero
del año siguiente (ej. 2026/27 = 01/04/2026 al 28/02/2027).
"""
import calendar
from datetime import date

MES_INICIO = 4      # abril
MES_CIERRE = 2      # febrero


def rango(anio):
    """(desde, hasta) del ejercicio que empieza en `anio`."""
    fin = anio + 1
    return date(anio, MES_INICIO, 1), date(fin, MES_CIERRE, calendar.monthrange(fin, MES_CIERRE)[1])


def anio_de(fecha):
    """Año de inicio del ejercicio al que pertenece la fecha (marzo cuenta con el ejercicio que acaba de cerrar)."""
    return fecha.year if fecha.month >= MES_INICIO else fecha.year - 1


def nombre(anio):
    return f'{anio}/{str(anio + 1)[-2:]}'
