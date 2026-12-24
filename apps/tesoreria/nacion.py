"""
Extracto del Banco Nación: el .xls "Últimos movimientos" que se baja de BNA + Empresas (22/12/2026).

Se puede subir todos los días sin cuidar el período: lo que ya estaba no se repite. Reglas:
- La columna "Saldo" es el saldo ANTERIOR a cada movimiento. Con eso se controla que al archivo no le falte nada y
  que empalme con el anterior (si falta un día, avisa y no importa).
- Los movimientos de hoy no se toman: el banco los muestra incompletos (comprobante 0, sin CUIL) y al día siguiente
  los completa. Entran con el archivo de mañana.
- Cada ingreso trae el CUIL de quien pagó: se busca la persona y conciliacion.py lo une con lo que declaró.
- Impuestos y comisiones quedan clasificados solos; lo demás entra "a revisar".

importar() sirve también para Bancor (bancor.py): reconoce de qué banco es el archivo.
"""
import re
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q

from .models import Categoria, Comprobante, Cuenta, ExtractoBanco, Gestion, Movimiento, Proveedor, Unidad

CUENTA, BANCOR = 'Banco Nación', 'Bancor'
PREFIJOS = {CUENTA: 'bna', BANCOR: 'bancor'}
COLUMNAS = ['fecha', 'comprobante', 'concepto', 'monto', 'saldo']
RE_CUIT = re.compile(r'\s*-\s*CUIT/CUIL:\s*(\d{11})\s*$')
GASTOS = ('GRAVAMEN', 'COMIS', 'INTERESES', 'IVA', 'IMPUESTO', 'PERCEP', 'RETENC')
NOMBRES = {'GRAVAMEN LEY 25413/CRED': 'Impuesto a los créditos (ley 25.413)', 'GRAVAMEN LEY 25413/DEB': 'Impuesto a los débitos (ley 25.413)',
           'COMIS. MANTENIMIENTO CTA.': 'Comisión de mantenimiento de cuenta', 'DEBITO PAGO DIRECTO': 'Débito directo',
           'IMPUESTO SOBRE OPERACIONES DE CREDITO': 'Impuesto a los créditos (ley 25.413)',
           'IMPUESTO SOBRE OPERACIONES DE DEBITO': 'Impuesto a los débitos (ley 25.413)',
           'DEPOS.EFECTIVO C/TARJETA': 'Depósito en efectivo'}


class ErrorExtracto(Exception):
    """El archivo no sirve o le falta algo: el texto se muestra en la pantalla."""


def _importe(v):
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(Decimal('0.01'))
    t = re.sub(r'[^\d,.\-]', '', str(v or '')).replace('.', '').replace(',', '.')
    try:
        return Decimal(t).quantize(Decimal('0.01'))
    except InvalidOperation:
        raise ErrorExtracto(f'No se entiende el importe "{v}".')


def _fecha(v):
    if isinstance(v, datetime):
        return v.date()
    try:
        return datetime.strptime(str(v).strip(), '%d/%m/%Y').date()
    except ValueError:
        raise ErrorExtracto(f'No se entiende la fecha "{v}".')


def _filas(datos):
    if datos[:4] == b'\xd0\xcf\x11\xe0':
        import xlrd
        hoja = xlrd.open_workbook(file_contents=datos).sheet_by_index(0)
        return [hoja.row_values(i) for i in range(hoja.nrows)]
    if datos[:2] == b'PK':
        from io import BytesIO
        from openpyxl import load_workbook
        return [list(f) for f in load_workbook(BytesIO(datos), read_only=True, data_only=True).worksheets[0].iter_rows(values_only=True)]
    raise ErrorExtracto('No es un archivo de Excel. Bajá "Últimos movimientos" en formato Excel.')


def leer(archivo):
    """Los movimientos del archivo del Nacion, del mas viejo al mas nuevo, con los saldos ya controlados."""
    return leer_cualquiera(archivo, solo=CUENTA)[1]


def leer_cualquiera(archivo, solo=None):
    """(cuenta, movimientos): Excel es del Nacion; texto, de Bancor."""
    from . import bancor
    datos = archivo.read()
    if solo == CUENTA or datos[:4] == b'\xd0\xcf\x11\xe0' or datos[:2] == b'PK':
        cuenta, movs = CUENTA, _leer_nacion(datos)
    else:
        cuenta, movs = BANCOR, bancor.leer(datos)
    if not movs:
        raise ErrorExtracto('El archivo no tiene movimientos.')
    for a, b in zip(movs, movs[1:]):
        if a['antes'] + a['importe'] != b['antes']:
            raise ErrorExtracto(f'Los saldos no cierran entre el {a["fecha"]:%d/%m/%Y} y el {b["fecha"]:%d/%m/%Y}: '
                                'el archivo está incompleto o fue modificado. Bajalo de nuevo.')
    return cuenta, movs


def _leer_nacion(datos):
    filas = _filas(datos)
    inicio = next((n for n, f in enumerate(filas)
                   if [str(c or '').strip().lower() for c in f[:5]] == COLUMNAS), None)
    if inicio is None:
        raise ErrorExtracto('No es el archivo "Últimos movimientos" del Banco Nación '
                            '(tiene que tener las columnas Fecha, Comprobante, Concepto, Monto y Saldo).')
    movs = []
    for f in filas[inicio + 1:]:
        if not str(f[0] or '').strip():
            continue
        concepto = ' '.join(str(f[2] or '').split())
        m = RE_CUIT.search(concepto)
        comprobante = str(f[1] or '').strip()
        movs.append({'fecha': _fecha(f[0]), 'comprobante': re.sub(r'\.0$', '', comprobante), 'concepto': RE_CUIT.sub('', concepto),
                     'cuit': m.group(1) if m else '', 'importe': _importe(f[3]), 'antes': _importe(f[4])})
    return movs[::-1]


def _completos(movs, hoy):
    """Sin los de hoy, ni los del ultimo dia si el banco todavia no los completo (transferencias con comprobante 0)."""
    listos = [m for m in movs if m['fecha'] < hoy]
    if listos:
        ultimo = listos[-1]['fecha']
        if any(m['fecha'] == ultimo and 'TRANSF' in m['concepto'] and m['comprobante'] in ('', '0') for m in listos):
            listos = [m for m in listos if m['fecha'] < ultimo]
    return listos


def _clave(m, prefijo='bna'):
    return f'{prefijo}|{m["fecha"]:%Y-%m-%d}|{m["importe"]}|{m["antes"]}'


def _buscador_de_personas():
    from apps.usuarios.models import Persona
    por_cuil, por_dni = {}, {}
    for p in Persona.objects.only('cuil', 'dni', 'first_name', 'last_name'):
        por_cuil[p.cuil] = p
        por_dni.setdefault(re.sub(r'\D', '', p.dni or '').lstrip('0'), []).append(p)

    def buscar(numero):
        """Por CUIL o, si no esta, por el DNI que lleva adentro (o el DNI solo, como lo manda Mercado Pago)."""
        numero = re.sub(r'\D', '', numero or '')
        if numero in por_cuil:
            return por_cuil[numero]
        dni = (numero[2:10] if len(numero) == 11 else numero).lstrip('0')
        iguales = por_dni.get(dni, []) if len(dni) >= 7 else []
        return iguales[0] if len(iguales) == 1 else None
    return buscar


def _nombre(persona):
    return f'{persona.last_name} {persona.first_name}'.title()


@transaction.atomic
def importar(archivo, usuario=None, nombre='', hoy=None):
    """Importa y concilia. Devuelve el ExtractoBanco con el resumen."""
    from apps.inscripcion.models import hoy_cordoba
    from . import conciliacion
    hoy = hoy or hoy_cordoba()
    nombre_cuenta, todos = leer_cualquiera(archivo)
    prefijo, es_nacion = PREFIJOS[nombre_cuenta], nombre_cuenta == CUENTA
    movs = _completos(todos, hoy)
    if not movs:
        raise ErrorExtracto('El archivo solo tiene movimientos de hoy, que el banco todavía no completó. Subilo mañana.')
    cuenta = Cuenta.objects.get_or_create(nombre=nombre_cuenta, defaults={'tipo': Cuenta.BANCO, 'orden': 1 if es_nacion else 2})[0]
    anterior = ExtractoBanco.objects.select_for_update().filter(cuenta=cuenta).order_by('-hasta', '-id').first()

    ya = {m.id_externo: m for m in cuenta.movimientos.filter(id_externo__startswith=prefijo + '|')}
    claves = {_clave(m, prefijo) for m in movs}
    if anterior and movs[0]['fecha'] > anterior.hasta and movs[0]['antes'] != anterior.saldo:
        raise ErrorExtracto(f'Faltan movimientos: lo último cargado es del {anterior.hasta:%d/%m/%Y} y este archivo empieza el '
                            f'{movs[0]["fecha"]:%d/%m/%Y}. Bajá un período que empiece el {anterior.hasta:%d/%m/%Y} o antes.')
    # cargados a mano o de la planilla el mismo dia y por el mismo importe: se unen en vez de repetirse
    sueltos = list(cuenta.movimientos.filter(id_externo='', transferencia__isnull=True, fecha__gte=movs[0]['fecha'], fecha__lte=movs[-1]['fecha']))
    persona_de = _buscador_de_personas()
    gastos = Categoria.objects.get_or_create(nombre='Gastos bancarios', defaults={'tipo': Categoria.EGRESO})[0]
    gestion_gastos = Gestion.objects.filter(nombre__iexact='Gs. Bancarios').first()
    general = Unidad.objects.filter(nombre__iexact='General').first()
    proveedores = {re.sub(r'\D', '', p.cuit): p for p in Proveedor.objects.exclude(cuit='')}
    n = Counter()

    for m in movs:
        if not m['importe']:                       # "intereses capitalizados" por $ 0
            continue
        clave, concepto, detalle = _clave(m, prefijo), m['concepto'].upper(), m.get('detalle', m['concepto'])[:250]
        de_empresa = m['cuit'].startswith('3')
        comprobante = m['comprobante'] if m['comprobante'] != '0' else ''
        existe = ya.get(clave)
        if existe is None:                         # el banco reacomodo ese dia: mismo movimiento con otro saldo
            existe = next((x for k, x in ya.items() if k not in claves and x.fecha == m['fecha'] and x.importe == m['importe']
                           and x.detalle_banco == detalle and x.referencia in ('', comprobante)), None)
            if existe:
                ya.pop(existe.id_externo)
                ya[clave] = existe
                existe.id_externo = clave
                existe.save(update_fields=['id_externo'])
        if existe:
            n['repetidos'] += 1
            if m['cuit'] and not existe.cuit:      # el banco completo el CUIL despues
                existe.cuit, existe.persona = m['cuit'], persona_de(m['cuit'])
                existe.save(update_fields=['cuit', 'persona'])
            continue
        persona = persona_de(m['cuit']) if m['cuit'] and not de_empresa else None
        suelto = next((x for x in sueltos if x.importe == m['importe'] and x.fecha == m['fecha']), None)
        if suelto:
            sueltos.remove(suelto)
            suelto.id_externo, suelto.cuit, suelto.persona = clave, m['cuit'], persona
            suelto.referencia = suelto.referencia or comprobante
            suelto.detalle_banco = suelto.detalle_banco or detalle
            suelto.save(update_fields=['id_externo', 'cuit', 'persona', 'referencia', 'detalle_banco'])
            n['unidos'] += 1
            continue
        nuevo = Movimiento(cuenta=cuenta, fecha=m['fecha'], importe=m['importe'], detalle_banco=detalle, referencia=comprobante,
                           cuit=m['cuit'], persona=persona, origen=Movimiento.ORIGEN_IMPORTADO, clave_origen=clave, id_externo=clave,
                           concepto=NOMBRES.get(concepto, m['concepto'].capitalize())[:250], creado_por=usuario)
        if concepto.startswith(GASTOS):
            nuevo.categoria, nuevo.gestion, nuevo.unidad = gastos, gestion_gastos, general
        else:
            nuevo.revisar = True
            if 'TRANSF' in concepto or 'TRANF' in concepto:
                nuevo.comprobante_tipo = Comprobante.TRANSFERENCIA
                quien = _nombre(persona) if persona else (
                    str(proveedores.get(m['cuit'], '')) or m.get('nombre') or (f'{"CUIT" if de_empresa else "CUIL"} {m["cuit"]}' if m['cuit'] else ''))
                nuevo.concepto = (f'Transferencia {"de" if m["importe"] > 0 else "a"} {quien}' if quien
                                  else 'Transferencia sin identificar')[:250]
            if m['importe'] < 0:
                nuevo.proveedor = proveedores.get(m['cuit']) if m['cuit'] else None
                _como_la_vez_anterior(nuevo)
            elif not es_nacion and m['cuit']:      # aportes: los manda siempre el mismo organismo, cada varios meses
                _como_la_vez_anterior(nuevo, dias=400)
        nuevo.save()
        ya[clave] = nuevo
        n['nuevos'] += 1

    saldo = movs[-1]['antes'] + movs[-1]['importe']
    extracto = ExtractoBanco.objects.create(
        cuenta=cuenta, archivo=nombre[:200], desde=movs[0]['fecha'], hasta=max(movs[-1]['fecha'], anterior.hasta) if anterior else movs[-1]['fecha'],
        saldo=anterior.saldo if anterior and movs[-1]['fecha'] < anterior.hasta else saldo, subido_por=usuario,
        nuevos=n['nuevos'], unidos=n['unidos'], repetidos=n['repetidos'], sin_completar=len(todos) - len(movs))
    extracto.diferencia = cuenta.saldo(hasta=extracto.hasta) - extracto.saldo
    if not anterior:
        extracto.diferencia_inicial = cuenta.saldo(hasta=movs[0]['fecha'] - timedelta(days=1)) - movs[0]['antes']
    if es_nacion:
        extracto.asignados = conciliacion.asignar_automaticamente(usuario)
    extracto.save()
    return extracto


def _como_la_vez_anterior(m, dias=120):
    """Uno parecido (del mismo CUIT, o el mismo debito por el mismo importe) propone su clasificacion. Queda a revisar."""
    antes = Movimiento.objects.filter(cuenta=m.cuenta, categoria__isnull=False, transferencia__isnull=True,
                                      fecha__gte=m.fecha - timedelta(days=dias)).order_by('-fecha', '-id')
    antes = antes.filter(importe__lt=0) if m.importe < 0 else antes.filter(importe__gt=0)
    igual = antes.filter(Q(cuit=m.cuit) | Q(detalle_banco__startswith=m.cuit)).first() if m.cuit else antes.filter(importe=m.importe).first()
    if igual:
        m.categoria, m.gestion, m.unidad, m.proveedor = igual.categoria, igual.gestion, igual.unidad, m.proveedor or igual.proveedor
        if not m.cuit and igual.concepto:
            m.concepto = f'{m.concepto} · {igual.concepto}'[:250]
