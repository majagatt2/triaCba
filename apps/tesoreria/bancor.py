"""
Extracto de Bancor: el .csv "Saldos y Movimientos" que se baja de su home banking (24/12/2026).

Se importa con las mismas reglas que el Nacion (nacion.py). Diferencias del archivo:
- Texto separado por ; y del mas nuevo al mas viejo. "Saldo Parcial" es el saldo DESPUES de cada movimiento.
- La descripcion trae CUIT-NOMBRE-referencia de la otra parte (a veces sin nombre: "30999999999-900-VARAE").
- A esta cuenta no pagan los atletas (entran aportes de la Provincia): sus ingresos no van a Conciliar pagos.
"""
import csv
import re

from .nacion import ErrorExtracto, _fecha, _importe

COLUMNAS = ['fecha', 'nro.comprobante', 'concepto', 'descripcion', 'monto', 'saldo parcial']


def leer(datos):
    """Los movimientos, del mas viejo al mas nuevo, como los usa nacion.importar."""
    try:
        texto = datos.decode('utf-8-sig')
    except UnicodeDecodeError:
        texto = datos.decode('cp1252', errors='replace')
    filas = [[c.strip() for c in f] for f in csv.reader(texto.splitlines(), delimiter=';')]
    inicio = next((n for n, f in enumerate(filas) if [c.lower() for c in f[:6]] == COLUMNAS), None)
    if inicio is None:
        raise ErrorExtracto('No se reconoce el archivo. Del Banco Nación, subí "Últimos movimientos" en Excel; '
                            'de Bancor, "Saldos y Movimientos" en CSV.')
    movs = []
    for f in filas[inicio + 1:]:
        if not any(f):
            continue
        if len(f) < 6 or not f[4] or not f[5]:
            raise ErrorExtracto('El archivo está cortado: hay un renglón incompleto. Bajalo de nuevo.')
        descripcion = ' '.join(f[3].split())
        m = re.match(r'(\d{11})(?:-([^-]*))?', descripcion)
        nombre = (m.group(2) or '').strip() if m else ''
        importe = _importe(f[4])
        movs.append({'fecha': _fecha(f[0]), 'comprobante': f[1].lstrip('0'), 'concepto': ' '.join(f[2].split()),
                     'detalle': descripcion or ' '.join(f[2].split()), 'cuit': m.group(1) if m else '',
                     'nombre': nombre.title() if re.search('[A-Za-z]', nombre) else '',
                     'importe': importe, 'antes': _importe(f[5]) - importe})
    return movs[::-1]
