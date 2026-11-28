"""
Formatos del sitio en español.

Hasta Django 4.x el portal usaba USE_L10N = False: fechas y numeros salian con los formatos de
settings (punto decimal, sin separador de miles, fecha 'd M Y'). Desde Django 5 ese ajuste no
existe y siempre se usan los formatos del idioma; este archivo los fija iguales a los de antes
para que nada cambie (montos en campos de formularios, en JavaScript, en planillas, etc.).
"""
DATE_FORMAT = 'd M Y'
DATETIME_FORMAT = 'd/m/Y H:i'
TIME_FORMAT = 'P'
YEAR_MONTH_FORMAT = 'F Y'
MONTH_DAY_FORMAT = 'F j'
SHORT_DATE_FORMAT = 'm/d/Y'
SHORT_DATETIME_FORMAT = 'm/d/Y P'
FIRST_DAY_OF_WEEK = 0

DATE_INPUT_FORMATS = [
    '%Y-%m-%d', '%m/%d/%Y', '%m/%d/%y',
    '%b %d %Y', '%b %d, %Y', '%d %b %Y', '%d %b, %Y',
    '%B %d %Y', '%B %d, %Y', '%d %B %Y', '%d %B, %Y',
]
TIME_INPUT_FORMATS = ['%H:%M:%S', '%H:%M:%S.%f', '%H:%M']
DATETIME_INPUT_FORMATS = [
    '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M:%S.%f', '%Y-%m-%d %H:%M',
    '%m/%d/%Y %H:%M:%S', '%m/%d/%Y %H:%M:%S.%f', '%m/%d/%Y %H:%M',
    '%m/%d/%y %H:%M:%S', '%m/%d/%y %H:%M:%S.%f', '%m/%d/%y %H:%M',
]
DECIMAL_SEPARATOR = '.'
THOUSAND_SEPARATOR = ','
NUMBER_GROUPING = 0
