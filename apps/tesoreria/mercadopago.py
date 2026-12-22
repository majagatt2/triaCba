"""
Movimientos de la cuenta de Mercado Pago de la Asociacion, traidos por la API.

Se usa el "reporte de dinero liberado" (release report) de Mercado Pago: incluye cobros, retiros y
transferencias, comisiones e impuestos, con el numero de operacion y el saldo despues de cada uno.
Mercado Pago lo arma en segundo plano, asi que el flujo es en dos pasos:

  1. pedir(): se le pide el reporte de un rango de fechas (queda una SincronizacionMP "pedido").
  2. sincronizar(): cuando Mercado Pago lo tiene listo, se descarga y se importa.

Lo corre solo la tarea programada de cada hora (y pide un reporte nuevo una vez por dia) y tambien
el boton "Actualizar desde Mercado Pago" del Tablero.

Reglas de la importacion:
- Cada renglon tiene un id_externo ("mp|<operacion>|<tipo>|<parte>"): si ya esta, no se vuelve a cargar.
- Un cobro con comision se carga como el importe bruto (ingreso) + la comision y los impuestos como
  egresos aparte (como se hacia en la planilla).
- Si un movimiento ya estaba cargado a mano o venia de la planilla (mismo importe, fecha parecida),
  se une con ese en vez de duplicarlo.
- Comisiones e impuestos entran como "Gastos bancarios". Cobros, retiros y transferencias entran
  marcados "a revisar" para que Tesoreria les ponga categoria, gestion y unidad.
"""
import csv
import io
import json
import re
from datetime import date, datetime, time, timedelta, timezone as tz
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Categoria, Comprobante, Cuenta, Movimiento, SincronizacionMP

API = 'https://api.mercadopago.com/v1/account/release_report'
CUENTA = 'Mercado Pago'
ARG = tz(timedelta(hours=-3))
COLUMNAS = ['DATE', 'SOURCE_ID', 'EXTERNAL_REFERENCE', 'RECORD_TYPE', 'DESCRIPTION', 'NET_CREDIT_AMOUNT',
            'NET_DEBIT_AMOUNT', 'GROSS_AMOUNT', 'MP_FEE_AMOUNT', 'FINANCING_FEE_AMOUNT', 'TAXES_AMOUNT',
            'BALANCE_AMOUNT', 'PAYMENT_METHOD', 'PAYMENT_METHOD_TYPE', 'TRANSACTION_DATE', 'PAYER_NAME',
            'PAYER_ID_NUMBER', 'SALE_DETAIL', 'OPERATION_TAGS', 'PAYOUT_BANK_ACCOUNT_NUMBER']
DIAS_PARA_UNIR = 5
LISTO = ('enabled', 'processed')            # estados de un reporte que ya se puede descargar
CON_SALDO = ('initial_available_balance', 'available_balance', 'release', 'payout')
TIPOS = {
    'payment': 'Cobro', 'money_transfer': 'Transferencia', 'refund': 'Devolución', 'chargeback': 'Contracargo', 'dispute': 'Disputa',
    'mediation': 'Reclamo', 'mediation_cancel': 'Reclamo cancelado', 'payout': 'Retiro / transferencia',
    'fee_release_in_advance': 'Cargo por adelanto de dinero', 'credit_payment': 'Cuota de préstamo',
    'asset_management_gain': 'Rendimiento', 'asset_management_loss': 'Pérdida de rendimiento',
}


class ErrorMP(Exception):
    pass


# ---------------------------------------------------------------------------------- API

def token():
    return getattr(settings, 'MERCADOPAGO_ACCESS_TOKEN', '') or ''


def configurado():
    return bool(token())


def _api(metodo, ruta='', **kw):
    import requests
    h = {'Authorization': 'Bearer ' + token(), 'Content-Type': 'application/json'}
    r = requests.request(metodo, API + ruta, headers=h, timeout=60, **kw)
    if r.status_code >= 400:
        raise ErrorMP(f'Mercado Pago respondió {r.status_code}: {r.text[:200]}')
    return r


def asegurar_configuracion():
    """Que el reporte traiga las columnas que usamos (la primera vez se crea, despues se actualiza)."""
    import requests
    h = {'Authorization': 'Bearer ' + token(), 'Content-Type': 'application/json'}
    actual = requests.get(API + '/config', headers=h, timeout=30)
    datos = actual.json() if actual.ok else {}
    if actual.ok and [c.get('key') for c in datos.get('columns', [])] == COLUMNAS:
        return
    datos.update({'columns': [{'key': c} for c in COLUMNAS], 'display_timezone': 'GMT-03',
                  'report_translation': 'es', 'include_withdrawal_at_end': True,
                  'execute_after_withdrawal': False, 'scheduled': False})
    datos.setdefault('frequency', {'hour': 0, 'value': 1, 'type': 'monthly'})
    _api('PUT' if actual.ok else 'POST', '/config', data=json.dumps(datos))


def desde_inicial():
    return getattr(settings, 'TESORERIA_MP_DESDE', date(2026, 10, 1))


def pedir(desde=None, hasta=None, usuario=None):
    """Le pide a Mercado Pago el reporte de un rango (por defecto: desde lo ultimo importado hasta ahora)."""
    if desde is None:
        ultimo = SincronizacionMP.objects.filter(estado=SincronizacionMP.IMPORTADO).order_by('-hasta').first()
        desde = (ultimo.hasta - timedelta(days=3)) if ultimo else datetime.combine(desde_inicial(), time(0), ARG)
        desde = max(desde, datetime.combine(desde_inicial(), time(0), ARG))
    # Mercado Pago arma el reporte por dias enteros (hora argentina): se pide desde la medianoche
    desde = datetime.combine(desde.astimezone(ARG).date(), time(0), ARG)
    hasta = hasta or timezone.now()
    asegurar_configuracion()
    fmt = lambda d: d.astimezone(tz.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    r = _api('POST', '', data=json.dumps({'begin_date': fmt(desde), 'end_date': fmt(hasta)}))
    if r.status_code == 203:
        raise ErrorMP('Mercado Pago no pudo armar el reporte en este momento. Probá de nuevo en unos minutos.')
    datos = r.json() if r.content else {}
    return SincronizacionMP.objects.create(desde=desde, hasta=hasta, mp_id=str(datos.get('id') or ''), pedido_por=usuario)


def _listado():
    return _api('GET', '/list').json() or []


def _descargar(archivo):
    return _api('GET', '/' + archivo).content.decode('utf-8-sig')


def sincronizar(pedir_nuevo=False, usuario=None, log=lambda *a: None):
    """Importa los reportes que Mercado Pago ya tiene listos y, si se pide, solicita uno nuevo.
    Devuelve (importadas, pedido_nuevo)."""
    if not configurado():
        return [], None
    pendientes = list(SincronizacionMP.objects.filter(estado=SincronizacionMP.PEDIDO))
    importadas = []
    if pendientes:
        listado = _listado()
        por_id = {str(x.get('id')): x for x in listado}
        for s in pendientes:
            # el id que devuelve el pedido no es el del listado, y Mercado Pago redondea las fechas a dias
            # enteros: se toma el reporte mas nuevo, creado despues del pedido, que cubra todo el rango
            rep = por_id.get(s.mp_id) or max((x for x in listado if _cubre(x, s)),
                                             key=lambda x: x.get('date_created') or '', default=None)
            if rep and rep.get('status') in LISTO and rep.get('file_name'):
                try:
                    r = importar_csv(_descargar(rep['file_name']))
                except Exception as e:                                   # se reintenta en la proxima pasada
                    s.detalle = f'Error al importar: {e}'
                    s.save(update_fields=['detalle'])
                    log(s.detalle)
                    continue
                s.archivo, s.estado, s.importado_en = rep['file_name'], SincronizacionMP.IMPORTADO, timezone.now()
                s.nuevos, s.unidos, s.saldo_mp, s.saldo_mp_fecha = r['nuevos'], r['unidos'], r['saldo'], r['saldo_fecha']
                s.detalle = r['resumen']
                s.save()
                importadas.append(s)
                log(r['resumen'])
            elif timezone.now() - s.pedido_en > timedelta(hours=6):
                s.estado, s.detalle = SincronizacionMP.ERROR, 'Mercado Pago no entregó el reporte en 6 horas.'
                s.save(update_fields=['estado', 'detalle'])
    nuevo = None
    if pedir_nuevo and not SincronizacionMP.objects.filter(estado=SincronizacionMP.PEDIDO).exists():
        nuevo = pedir(usuario=usuario)
    return importadas, nuevo


def sincronizacion_diaria(log=lambda *a: None):
    """Para la tarea de cada hora: importa lo que este listo y pide un reporte nuevo una vez por dia."""
    if not configurado():
        return
    ultimo = SincronizacionMP.objects.order_by('-pedido_en').first()
    pedir_nuevo = not ultimo or timezone.now() - ultimo.pedido_en > timedelta(hours=20)
    sincronizar(pedir_nuevo=pedir_nuevo, log=log)


def _cubre(rep, s):
    """El reporte del listado cubre todo el rango pedido y se armo despues del pedido."""
    leer = lambda v: datetime.fromisoformat(v.replace('Z', '+00:00'))
    try:
        b, e = leer(rep['begin_date']), leer(rep['end_date'])
        creado = leer(rep['date_created']) if rep.get('date_created') else None
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    margen = timedelta(seconds=60)
    return (b <= s.desde + margen and e >= s.hasta - margen
            and (creado is None or creado >= s.pedido_en - timedelta(minutes=10)))


# ---------------------------------------------------------------------------- importacion

def _d(v):
    try:
        return Decimal(str(v).strip().replace(',', '.') or '0').quantize(Decimal('0.01'))
    except (InvalidOperation, AttributeError):
        return Decimal('0')


def _fecha(v):
    v = (v or '').strip()
    for f in ('%Y-%m-%dT%H:%M:%S.%f%z', '%Y-%m-%dT%H:%M:%S%z', '%Y-%m-%dT%H:%M:%S.%fZ', '%Y-%m-%dT%H:%M:%SZ',
              '%Y-%m-%d %H:%M:%S', '%Y-%m-%d', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y'):
        try:
            d = datetime.strptime(v, f)
            return d if d.tzinfo else d.replace(tzinfo=ARG)
        except ValueError:
            pass
    try:
        d = datetime.fromisoformat(v.replace('Z', '+00:00'))
        return d if d.tzinfo else d.replace(tzinfo=ARG)
    except ValueError:
        return None


def leer_csv(texto):
    sep = ';' if texto.count(';') > texto.count(',') else ','
    return list(csv.DictReader(io.StringIO(texto), delimiter=sep))


def _partes(fila):
    """Separa un renglon del reporte en uno o varios movimientos: (parte, importe, es_gasto_bancario).
    Mercado Pago informa neto = bruto - comision - impuestos, con el bruto negativo en los pagos y retiros:
    se carga el importe real de la operacion y aparte la comision y el impuesto (0,6% de debitos y creditos)."""
    neto = _d(fila.get('NET_CREDIT_AMOUNT')) - _d(fila.get('NET_DEBIT_AMOUNT'))
    desc = (fila.get('DESCRIPTION') or '').strip()
    comision = abs(_d(fila.get('MP_FEE_AMOUNT'))) + abs(_d(fila.get('FINANCING_FEE_AMOUNT')))
    impuestos = abs(_d(fila.get('TAXES_AMOUNT')))
    bruto = _d(fila.get('GROSS_AMOUNT'))
    if desc.startswith('tax_') or desc.startswith('fee_'):
        return [('neto', neto, True)]
    if (comision or impuestos) and bruto and abs(bruto - comision - impuestos - neto) <= Decimal('1'):
        partes = [('bruto', bruto, False)]
        if comision:
            partes.append(('comision', -comision, True))
        if impuestos:
            partes.append(('impuestos', -impuestos, True))
        return partes
    return [('neto', neto, False)]


def _texto(fila, parte):
    desc = (fila.get('DESCRIPTION') or '').strip()
    if parte == 'comision':
        return f'Comisión Mercado Pago (op. {fila.get("SOURCE_ID")})'
    if parte == 'impuestos':
        return f'Impuesto a los débitos y créditos (op. {fila.get("SOURCE_ID")})'
    sale = _d(fila.get('NET_CREDIT_AMOUNT')) > 0
    detalle = (fila.get('SALE_DETAIL') or '').strip().strip('"').strip()
    if detalle.lower() == 'varios':
        detalle = ''
    if desc == 'payout':
        cbu = (fila.get('PAYOUT_BANK_ACCOUNT_NUMBER') or '').strip()
        return f'Transferencia enviada{" a cuenta terminada en " + cbu[-6:] if cbu else ""} — completar a quién y por qué'
    if desc == 'payment' and not sale:
        return f'Pago con dinero de Mercado Pago{": " + detalle if detalle else ""} — completar a quién y por qué'[:250]
    tipo = TIPOS.get(desc) or ('Impuesto / retención' if desc.startswith('tax_') else desc.replace('_', ' ').capitalize())
    if desc == 'payment' and (fila.get('PAYMENT_METHOD_TYPE') or '').strip() == 'bank_transfer':
        tipo = 'Transferencia recibida'
    quien = (fila.get('PAYER_NAME') or '').strip().title() if sale else ''
    return ' · '.join(x for x in (f'{tipo} de {quien}' if quien else tipo, detalle) if x)[:250]


@transaction.atomic
def importar_csv(texto, log=lambda *a: None):
    filas = leer_csv(texto)
    cuenta = Cuenta.objects.get_or_create(nombre=CUENTA, defaults={'tipo': Cuenta.BILLETERA, 'orden': 3})[0]
    gastos = Categoria.objects.get_or_create(nombre='Gastos bancarios', defaults={'tipo': Categoria.EGRESO})[0]
    ya = set(Movimiento.objects.filter(cuenta=cuenta).exclude(id_externo='').values_list('id_externo', flat=True))
    candidatos = list(Movimiento.objects.filter(cuenta=cuenta, id_externo='', transferencia__isnull=True,
                                                origen__in=[Movimiento.ORIGEN_HISTORICO, Movimiento.ORIGEN_MANUAL],
                                                fecha__gte=desde_inicial()))   # lo anterior ya esta completo en la planilla
    nuevos, unidos, saldo, saldo_fecha, vistos = [], [], None, None, 0
    from .nacion import _buscador_de_personas
    persona_de = _buscador_de_personas()
    for fila in filas:
        tipo = (fila.get('RECORD_TYPE') or '').strip()
        cuando = _fecha(fila.get('DATE'))
        if fila.get('BALANCE_AMOUNT') not in (None, '') and cuando and tipo in CON_SALDO:
            saldo, saldo_fecha = _d(fila['BALANCE_AMOUNT']), cuando
        desc = (fila.get('DESCRIPTION') or '').strip()
        # las "reservas" son retenciones momentaneas que Mercado Pago hace y devuelve en el mismo pago: suman cero
        if tipo not in ('release', 'payout') or desc.startswith('reserve') or not cuando or not fila.get('SOURCE_ID'):
            continue
        vistos += 1
        dia = cuando.astimezone(ARG).date()
        partes = _partes(fila)
        base = f'mp|{fila["SOURCE_ID"].strip()}|{desc}'
        if f'{base}|neto'[:120] in ya:        # ya se unio con uno cargado a mano por el neto (impuesto incluido)
            continue
        for parte, importe, es_gasto in partes:
            if not importe:
                continue
            clave = f'{base}|{parte}'[:120]
            if clave in ya:
                continue
            ya.add(clave)
            if parte in ('neto', 'bruto'):
                # lo cargado a mano puede tener el importe de la operacion o el neto (con el impuesto incluido)
                neto = _d(fila.get('NET_CREDIT_AMOUNT')) - _d(fila.get('NET_DEBIT_AMOUNT'))
                otro = _buscar_cargado(candidatos, importe, dia, _fecha(fila.get('TRANSACTION_DATE')))
                con_impuesto = not otro and neto != importe and _buscar_cargado(
                    candidatos, neto, dia, _fecha(fila.get('TRANSACTION_DATE')))
                if con_impuesto:     # ya incluye el impuesto: no se agrega aparte
                    otro, clave = con_impuesto, f'{base}|neto'[:120]
                    ya.update(f'{base}|{p}'[:120] for p, *_ in partes)
                if otro:
                    otro.id_externo = clave
                    otro.referencia = otro.referencia or fila['SOURCE_ID'].strip()[:60]
                    otro.save(update_fields=['id_externo', 'referencia'])
                    candidatos.remove(otro)
                    unidos.append(otro)
                    continue
            documento = re.sub(r'\D', '', fila.get('PAYER_ID_NUMBER') or '')[:11] if importe > 0 else ''
            nuevos.append(Movimiento(
                cuit=documento, persona=persona_de(documento) if documento else None,
                cuenta=cuenta, fecha=dia, importe=importe, concepto=_texto(fila, parte),
                detalle_banco=f'{fila.get("DESCRIPTION", "")} · {fila.get("PAYMENT_METHOD", "")}'.strip(' ·')[:250],
                referencia=fila['SOURCE_ID'].strip()[:60], categoria=gastos if es_gasto else None,
                comprobante_tipo=Comprobante.TRANSFERENCIA if (fila.get('DESCRIPTION') == 'payout') else '',
                origen=Movimiento.ORIGEN_IMPORTADO, clave_origen=clave, id_externo=clave, revisar=not es_gasto))
    Movimiento.objects.bulk_create(nuevos)
    from .conciliacion import asignar_automaticamente
    asignados = asignar_automaticamente()
    a_revisar = sum(1 for m in nuevos if m.revisar)
    resumen = (f'{vistos} operaciones de Mercado Pago · {len(nuevos)} movimientos nuevos ({a_revisar} a revisar)'
               f' · {len(unidos)} ya estaban cargados y se unieron'
               f' · {asignados} pagos de atletas asignados solos')
    log(resumen)
    return {'nuevos': len(nuevos), 'unidos': len(unidos), 'a_revisar': a_revisar, 'saldo': saldo,
            'saldo_fecha': saldo_fecha, 'resumen': resumen}


def _buscar_cargado(candidatos, importe, dia, fecha_operacion):
    """Un movimiento cargado a mano o desde la planilla con el mismo importe y fecha cercana."""
    fechas = [dia] + ([fecha_operacion.astimezone(ARG).date()] if fecha_operacion else [])
    mejor, dist = None, None
    for m in candidatos:
        if m.importe != importe:
            continue
        d = min(abs((m.fecha - f).days) for f in fechas)
        if d <= DIAS_PARA_UNIR and (dist is None or d < dist):
            mejor, dist = m, d
    return mejor
