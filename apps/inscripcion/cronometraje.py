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


def _texto_tiempo(valor):
    """Un tiempo como viene en una planilla (texto, time, timedelta o fracción de día) -> 'H:MM:SS' o ''."""
    from datetime import datetime, time as dtime
    if valor is None or valor == '':
        return ''
    if isinstance(valor, timedelta):
        seg = valor.total_seconds()
    elif isinstance(valor, datetime):
        seg = valor.hour * 3600 + valor.minute * 60 + valor.second + valor.microsecond / 1e6
    elif isinstance(valor, dtime):
        seg = valor.hour * 3600 + valor.minute * 60 + valor.second + valor.microsecond / 1e6
    elif isinstance(valor, (int, float)) and 0 < valor < 1:
        seg = valor * 86400
    else:
        t = str(valor).strip()
        if re.match(r'^\d{1,2}:\d{2}(:\d{2})?([.,]\d+)?$', t):
            if t.count(':') == 1:
                t = '0:' + t
            return t.replace(',', '.')
        return ''
    if seg <= 0:
        return ''
    seg = round(seg, 3)
    h, resto = divmod(seg, 3600)
    m, s = divmod(resto, 60)
    entero = int(s)
    frac = round(s - entero, 3)
    return f'{int(h)}:{int(m):02d}:{entero:02d}' + (f'.{int(frac * 1000):03d}' if frac else '')


def _tiempo_flexible(texto):
    texto = (texto or '').strip()
    if texto.count(':') == 1:
        texto = '0:' + texto
    return _tiempo(texto)


ESTADOS_ESPECIALES = {'dnf': 'dnf', 'dsq': 'dsq', 'dns': 'dns', 'abandono': 'dnf', 'desc': 'dsq', 'nl': 'dns'}


# ------------------------------------------------------------------ Time Control online (página de resultados)

def leer_timecontrol_online(html):
    """Lee la página pública de resultados de timecontrolonline.com.ar (/eventos/<id>/resultados).
    Los datos vienen en el JSON que la página trae embebido (Next.js): evento, modalidades, categorías y
    'registrations' con dorsal, tiempo, posiciones, parciales y DNF/DSQ."""
    import json
    trozos = [json.loads(m.group(1)) for m in
              re.finditer(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html)]
    datos = None

    def buscar(o):
        nonlocal datos
        if datos is not None:
            return
        if isinstance(o, dict):
            if 'registrations' in o and 'event' in o:
                datos = o
                return
            for v in o.values():
                buscar(v)
        elif isinstance(o, list):
            for v in o:
                buscar(v)

    for linea in ''.join(trozos).split('\n'):
        if '"registrations"' in linea and ':' in linea:
            try:
                buscar(json.loads(linea[linea.index(':') + 1:]))
            except ValueError:
                continue
            if datos:
                break
    if not datos:
        return '', []
    nada = lambda v: None if v in (None, '', '$undefined') else v
    ev = datos['event']
    modalidades = {m['_id']: m.get('name', '') for m in datos.get('modalities') or []}
    categorias = {c['_id']: c.get('name', '') for c in datos.get('categories') or []}
    columnas = sorted(ev.get('partials') or [], key=lambda p: p.get('order', 0))
    filas = []
    for r in datos['registrations']:
        participantes = r.get('participants') or []
        nombre = ' / '.join(p.get('name', '').strip() for p in participantes if p.get('name'))
        if not nombre:
            continue
        sexo = {'male': 'Masculino', 'female': 'Femenino'}.get(nada(r.get('rowSex')) or
                                                              (participantes[0].get('sex') if participantes else ''), '')
        tiempo = nada(r.get('time')) or ''
        parciales = []
        for c in columnas:
            valor = nada((r.get('partials') or {}).get(c['key']))
            if valor and c.get('columnName', '').strip().lower() not in ('start', 'largada', 'salida'):
                parciales.append([c['columnName'].strip(), str(valor)])
        filas.append({
            'sexo': sexo, 'nombre': nombre, 'chip': '', 'dorsal': str(nada(r.get('dorsal')) or ''),
            'modalidad': modalidades.get(r.get('modality'), ''), 'categoria': categorias.get(r.get('category'), ''),
            'tiempo_texto': tiempo, 'tiempo': _tiempo(tiempo),
            'posicion': nada(r.get('position')), 'posicion_sexo': nada(r.get('posSex')),
            'posicion_categoria': nada(r.get('posCategory')), 'ritmo': nada(r.get('pace')) or '',
            'parciales': parciales, 'estado': (nada(r.get('raceOutcome')) or '').lower()[:3],
        })
    return ev.get('name', ''), filas


# ------------------------------------------------------------------ planillas (Google Sheets / Excel)

# encabezados posibles de cada dato (se comparan sin tildes, en minúscula y sin signos)
COLUMNAS_PLANILLA = {
    'posicion': ['pos general', 'pos gral', 'posicion general', 'posicion', 'pos', 'puesto', 'clasificacion', 'gen',
                 'general'],
    'posicion_categoria': ['pos categoria', 'pos cat', 'poscateg', 'posicion categoria', 'puesto categoria'],
    'posicion_sexo': ['pos sexo', 'posicion sexo', 'pos genero', 'pos sex'],
    'dorsal': ['numero', 'dorsal', 'nro', 'n', 'num'],
    'nombre': ['apellido nombre', 'apellido y nombre', 'nombre y apellido', 'participante', 'atleta',
               'nombre completo', 'corredor'],
    'apellido': ['apellido'],
    'nombre_solo': ['nombre'],
    'dni': ['documento', 'dni', 'doc'],
    'sexo': ['sexo', 'genero', 'sex'],
    'categoria': ['categoria', 'cat', 'categ'],
    'modalidad': ['modalidad', 'modo'],
    'distancia': ['distancia', 'dist'],
    'tiempo': ['tiempo', 'tiempo final', 'tiempo oficial', 'tiempo total', 'total', 'finish', 'llegada', 'final',
               'tiempo neto', 'neto'],
    'chip': ['chip'],
}
ENCABEZADOS_NOMBRE = set(COLUMNAS_PLANILLA['nombre'] + COLUMNAS_PLANILLA['nombre_solo'] + COLUMNAS_PLANILLA['apellido'])
PARCIALES_PLANILLA = [
    ('Natación', ['swim', 'natacion', 'nado', 'agua']),
    ('T1', ['t1', 'transicion 1']),
    ('Bici', ['bike', 'bici', 'ciclismo', 'mtb']),
    ('T2', ['t2', 'transicion 2']),
    ('Running', ['run', 'running', 'runnig', 'pedestrismo', 'carrera', 'pie', 'running final', 'run 2']),
    ('Running 1', ['running 1', 'run 1', 'pedestrismo 1', 'running+1', 'runnig+1']),
]


def _clave(texto):
    return normalizar(str(texto or '').replace('º', ' ').replace('°', ' '))


def _columnas_planilla(encabezado):
    """{dato: índice} a partir de la fila de encabezados."""
    idx, parciales = {}, []
    claves = [_clave(c) for c in encabezado]
    for dato, opciones in COLUMNAS_PLANILLA.items():
        for op in opciones:                                   # primero coincidencia exacta, en orden de preferencia
            if op in claves and dato not in idx and claves.index(op) not in idx.values():
                idx[dato] = claves.index(op)
                break
    for i, c in enumerate(claves):
        if i in idx.values() or not c:
            continue
        for nombre, opciones in PARCIALES_PLANILLA:
            if c in opciones:
                parciales.append((i, nombre))
                break
    return idx, parciales


def _filas_hoja(filas_hoja, modalidad_hoja):
    """Busca la fila de encabezados (la primera que tenga nombre y alguna posición o tiempo) y lee los datos."""
    filas_hoja = [list(f) for f in filas_hoja]
    for n, fila in enumerate(filas_hoja[:15]):
        idx, parciales = _columnas_planilla(fila)
        tiene_nombre = 'nombre' in idx or ('apellido' in idx and 'nombre_solo' in idx) or 'nombre_solo' in idx
        if tiene_nombre and ('posicion' in idx or 'tiempo' in idx):
            break
    else:
        return []
    if 'tiempo' not in idx:                       # columna de tiempo sin título: la primera con tiempos
        for i in range(len(filas_hoja[n])):
            if i in idx.values() or i in [p for p, _ in parciales]:
                continue
            if any(_texto_tiempo(f[i]) for f in filas_hoja[n + 1:n + 6] if i < len(f)):
                idx['tiempo'] = i
                break
    salida = []
    valor = lambda f, d: (f[idx[d]] if d in idx and idx[d] < len(f) else None)
    for f in filas_hoja[n + 1:]:
        if 'nombre' in idx:
            nombre = str(valor(f, 'nombre') or '').strip()
        else:
            nombre = f"{valor(f, 'apellido') or ''} {valor(f, 'nombre_solo') or ''}".strip()
        nombre = ' '.join(nombre.replace(',', ' ').split())
        if not nombre or _clave(nombre) in ENCABEZADOS_NOMBRE:      # encabezado repetido en el medio de la hoja
            continue
        tiempo_crudo = valor(f, 'tiempo')
        tiempo = _texto_tiempo(tiempo_crudo)
        pos = valor(f, 'posicion')
        estado = ESTADOS_ESPECIALES.get(_clave(pos)) or ESTADOS_ESPECIALES.get(_clave(tiempo_crudo)) or ''
        entero = lambda v: int(float(v)) if str(v or '').strip().replace('.0', '').isdigit() else None
        sexo = str(valor(f, 'sexo') or '').strip().upper()[:1]
        dni = re.sub(r'\D', '', str(valor(f, 'dni') or '').replace('.0', ''))
        salida.append({
            'sexo': {'M': 'Masculino', 'V': 'Masculino', 'H': 'Masculino', 'F': 'Femenino', 'D': 'Femenino'}.get(sexo, ''),
            'nombre': nombre, 'chip': str(valor(f, 'chip') or '').strip(),
            'dorsal': str(entero(valor(f, 'dorsal')) or ''),
            'modalidad': ' '.join(str(valor(f, d) or '').strip() for d in ('distancia', 'modalidad')
                                  if d in idx and str(valor(f, d) or '').strip()),
            'categoria': str(valor(f, 'categoria') or '').strip(),
            'tiempo_texto': tiempo, 'tiempo': _tiempo_flexible(tiempo),
            'posicion': entero(pos), 'posicion_sexo': entero(valor(f, 'posicion_sexo')),
            'posicion_categoria': entero(valor(f, 'posicion_categoria')), 'ritmo': '',
            'parciales': [[nombre_p, _texto_tiempo(f[i])] for i, nombre_p in parciales
                          if i < len(f) and _texto_tiempo(f[i])],
            'estado': estado, 'dni': dni if len(dni) >= 6 else '',
        })
    # la modalidad: la columna "Distancia"/"Modalidad" si está, si no el nombre de la hoja
    for s in salida:
        if not s['modalidad']:
            s['modalidad'] = modalidad_hoja
    # muchas planillas repiten a los atletas: primero la general y después agrupados por categoría
    vistos, unicos = set(), []
    for s in salida:
        clave = (normalizar(s['nombre']), s['dorsal'] or s['tiempo_texto'])
        if clave in vistos:
            continue
        vistos.add(clave)
        unicos.append(s)
    return unicos


HOJAS_QUE_NO_SON_RESULTADOS = ('campeonato', 'puntos', 'ranking', 'inscriptos', 'resumen', 'podio')


def leer_planilla(contenido):
    """Lee un Excel (.xlsx o .xls, por ejemplo el que exporta Google Sheets) con una hoja por modalidad."""
    if isinstance(contenido, str):
        contenido = contenido.encode('latin-1', 'ignore')
    hojas = []
    if contenido[:2] == b'PK':
        from openpyxl import load_workbook
        libro = load_workbook(BytesIO(contenido), data_only=True, read_only=True)
        hojas = [(h.title, list(h.iter_rows(values_only=True))) for h in libro.worksheets]
    else:
        import xlrd
        libro = xlrd.open_workbook(file_contents=contenido)
        for h in libro.sheets():
            filas = []
            for r in range(h.nrows):
                fila = []
                for c in range(h.ncols):
                    celda = h.cell(r, c)
                    fila.append(celda.value if celda.ctype != xlrd.XL_CELL_DATE or celda.value >= 1
                                else timedelta(days=celda.value))
                filas.append(fila)
            hojas.append((h.name, filas))
    filas = []
    for nombre, contenido_hoja in hojas:
        if any(x in _clave(nombre) for x in HOJAS_QUE_NO_SON_RESULTADOS):
            continue
        filas.extend(_filas_hoja(contenido_hoja, nombre.strip()))
    return '', filas


PROVEEDORES = {
    'timecontrol': {'nombre': 'Time Control (TXT)', 'leer': leer_racecheck, 'excel': excel_timecontrol},
    'timecontrol_online': {'nombre': 'Time Control online', 'leer': leer_timecontrol_online},
    'planilla': {'nombre': 'Planilla (Google Sheets / Excel)', 'leer': leer_planilla},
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
    dni = re.sub(r'\D', '', str(fila.get('dni') or ''))
    if dni:                                   # algunas planillas traen el DNI: es lo más seguro
        por_dni = [i for i in libres if re.sub(r'\D', '', i.persona.dni or '') == dni]
        if len(por_dni) == 1:
            return por_dni[0], 'dni'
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
