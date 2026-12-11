"""
Intercambio de datos con la empresa de cronometraje (hoy Time Control, de Andrés).

- Exportación: el Excel de participantes que la empresa sube a su sistema (mismas columnas que el suyo).
- Importación: el archivo de resultados que la empresa genera después de la carrera (TXT ".racecheck").

Cada empresa tiene su formato: si mañana se trabaja con otra, se agrega su exportador/lector acá
(ver PROVEEDORES) y el resto del portal (vinculación con atletas, "Mis carreras") no cambia.
"""
import re
import unicodedata
from datetime import timedelta
from difflib import SequenceMatcher
from io import BytesIO


# ------------------------------------------------------------------ exportación (Excel de participantes)

COLUMNAS_TIMECONTROL = ['dorsal', 'chip', 'nombre', 'sexo', 'modalidad', 'categoria', 'ciudad', 'provincia',
                        'grupo_entrenamiento', 'dni', 'fecha_nacimiento', 'email', 'telefono_prefijo', 'telefono',
                        'tiempo', 'estado_carrera', 'team_key']
PREFIJO_CHIP = 'TC'            # chip en el Excel para Andrés: TC00004 (igual que vuelve en su TXT de resultados)
SEXOS = {'M': 'Masculino', 'F': 'Femenino'}


def _titulo(texto):
    return ' '.join(p[:1].upper() + p[1:].lower() for p in (texto or '').split())


def _es_posta(inscripcion):
    return 'POSTA' in (inscripcion.modalidad or '').upper()


def filas_timecontrol(inscripciones):
    """Una fila por atleta; las postas (mismo dorsal) van en una sola fila con los nombres separados por ' / '."""
    filas, postas = [], {}
    for i in inscripciones:
        p = i.persona
        nombre = f'{_titulo(p.last_name)} {_titulo(p.first_name)}'.strip()
        if _es_posta(i) and i.numero:
            clave = (i.modalidad, i.numero)
            if clave in postas:
                postas[clave]['nombre'] += ' / ' + nombre
                continue
        fila = {
            'dorsal': i.numero or '',
            'chip': f'{PREFIJO_CHIP}{i.numero_chip:05d}' if i.numero_chip else '',
            'nombre': nombre,
            'sexo': SEXOS.get(p.sexo, p.sexo or ''),
            'modalidad': i.modalidad or '',
            'categoria': i.categoria or '',
            'ciudad': _titulo(p.ciudad),
            'provincia': '',
            'grupo_entrenamiento': (i.nombreEquipoPosta if _es_posta(i) else i.grupo) or '',
            'dni': str(p.dni or ''),
            'fecha_nacimiento': p.fechaNacimiento.isoformat() if p.fechaNacimiento else '',
            'email': '', 'telefono_prefijo': '', 'telefono': '',
            'tiempo': None, 'estado_carrera': None, 'team_key': None,
        }
        if _es_posta(i) and i.numero:
            postas[(i.modalidad, i.numero)] = fila
        filas.append(fila)
    filas.sort(key=lambda f: (f['dorsal'] == '', f['dorsal'] if isinstance(f['dorsal'], int) else 0))
    return filas


def excel_timecontrol(inscripciones):
    from openpyxl import Workbook
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Participantes'
    hoja.append(COLUMNAS_TIMECONTROL)
    for f in filas_timecontrol(inscripciones):
        hoja.append([f[c] for c in COLUMNAS_TIMECONTROL])
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()


# ------------------------------------------------------------------ importación (TXT de resultados)

def _tiempo(texto):
    m = re.match(r'^\s*(\d+):(\d{2}):(\d{2})(?:[.,](\d+))?\s*$', texto or '')
    if not m:
        return None
    h, mi, s, frac = m.groups()
    return timedelta(hours=int(h), minutes=int(mi), seconds=int(s),
                     microseconds=int((frac or '0')[:6].ljust(6, '0')))


def _entero(texto):
    texto = (texto or '').strip()
    return int(texto) if texto.isdigit() else None


def leer_racecheck(texto):
    """Lee el TXT de Time Control. Formato:
        1|Nombre de la carrera
        ;1|Modalidad
        ;SEXO|NOMBRE|CHIP|DORSAL|MODALIDAD|CATEGORIA|TIEMPO|POSICION|POS.SEX.|POS.CAT.|RITMO
        Masculino|Apellido Nombre|TC00007|16|Modalidad|Categoria|01:34:38.447|1|1|1|02:17 min/Km
    Devuelve (titulo, filas) con las filas como diccionarios."""
    titulo, filas, columnas = '', [], None
    for linea in texto.splitlines():
        linea = linea.strip().lstrip('﻿')
        if not linea:
            continue
        if linea.startswith(';'):
            partes = linea[1:].split('|')
            if partes and partes[0].strip().upper() == 'SEXO':
                columnas = [p.strip().upper() for p in partes]
            continue
        partes = [p.strip() for p in linea.split('|')]
        if columnas is None:
            if len(partes) >= 2 and not titulo:
                titulo = partes[1]
            continue
        d = dict(zip(columnas, partes))
        if not d.get('NOMBRE'):
            continue
        filas.append({
            'sexo': d.get('SEXO', ''), 'nombre': d.get('NOMBRE', ''), 'chip': d.get('CHIP', ''),
            'dorsal': d.get('DORSAL', ''), 'modalidad': d.get('MODALIDAD', ''), 'categoria': d.get('CATEGORIA', ''),
            'tiempo_texto': d.get('TIEMPO', ''), 'tiempo': _tiempo(d.get('TIEMPO', '')),
            'posicion': _entero(d.get('POSICION')), 'posicion_sexo': _entero(d.get('POS.SEX.')),
            'posicion_categoria': _entero(d.get('POS.CAT.')), 'ritmo': d.get('RITMO', ''),
        })
    return titulo, filas


PROVEEDORES = {
    'timecontrol': {'nombre': 'Time Control', 'leer': leer_racecheck, 'excel': excel_timecontrol},
}


# ------------------------------------------------------------------ vinculación con las inscripciones

def normalizar(texto):
    texto = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z ]', ' ', texto).split())


def parecido(a, b):
    """0 a 1. Tolera el orden de las palabras, segundos nombres y algún error de tipeo."""
    a, b = normalizar(a), normalizar(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    pa, pb = set(a.split()), set(b.split())
    if pa <= pb or pb <= pa:              # "Clementi Juan" contra "Clementi Juan Jordán"
        return 0.95
    return max(SequenceMatcher(None, a, b).ratio(),
               SequenceMatcher(None, ' '.join(sorted(pa)), ' '.join(sorted(pb))).ratio())


def _nombre_insc(i):
    return f'{i.persona.last_name} {i.persona.first_name}'


def _chip_numero(chip):
    digitos = re.sub(r'\D', '', chip or '')
    return int(digitos) if digitos else None


def vincular(fila, inscripciones, usadas):
    """Busca la inscripción de una fila de resultados. Manda el nombre; dorsal y chip desempatan.
    Si el nombre no alcanza, solo dorsal + chip juntos (y queda marcado para revisar).
    Devuelve (inscripcion, vinculo)."""
    dorsal, chip = _entero(str(fila.get('dorsal', ''))), _chip_numero(fila.get('chip'))
    libres = [i for i in inscripciones if i.pk not in usadas]
    puntaje = [(parecido(fila['nombre'], _nombre_insc(i)), i) for i in libres]
    buenos = [(p, i) for p, i in puntaje if p >= 0.85]
    if buenos:
        mejor = max(p for p, _ in buenos)
        empatados = [i for p, i in buenos if p >= mejor - 0.05]
        if len(empatados) > 1:            # dos con nombre parecido: desempata dorsal o chip
            por_numero = [i for i in empatados if (dorsal and i.numero == dorsal) or (chip and i.numero_chip == chip)]
            if len(por_numero) == 1:
                return por_numero[0], 'nombre_dorsal'
        elegido = max(buenos, key=lambda x: x[0])[1]
        coincide = (dorsal and elegido.numero == dorsal) or (chip and elegido.numero_chip == chip)
        return elegido, 'nombre_dorsal' if coincide else 'nombre'
    # el nombre no coincide: solo si dorsal Y chip coinciden con una inscripción, y el nombre se parece algo
    ambos = [i for p, i in puntaje if dorsal and chip and i.numero == dorsal and i.numero_chip == chip and p >= 0.5]
    if len(ambos) == 1:
        return ambos[0], 'dorsal'
    return None, ''
