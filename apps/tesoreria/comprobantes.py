"""
Une los ingresos con el comprobante que subio el atleta (22/12/2026).

Las transferencias de un banco a Mercado Pago llegan sin nombre, pero traen el codigo de la transferencia, que es el mismo
"Número de operación" (o "Coelsa ID") que figura en el comprobante. Lo hace la tarea de cada hora:

  1. completar_codigos(): le pregunta a Mercado Pago el codigo de cada transferencia sin unir.
  2. leer_pendientes(): lee los comprobantes (PDF o foto) de los pagos que tienen algun ingreso parecido sin unir.
  3. conciliacion.asignar_automaticamente(): si el codigo esta en un solo comprobante y coincide el importe, los une.

El texto leido se borra cuando el pago queda unido (o a los 90 dias): solo sirve para buscar el codigo.
Usa pdftotext, pdftoppm y tesseract, que ya estan en el servidor; si faltan, no hace nada.
"""
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import timedelta
from difflib import SequenceMatcher

from django.utils import timezone

from .models import LecturaComprobante, Movimiento

NUESTRO_CUIT = '30708079312'           # esta en todos los comprobantes, como destino
SIN_CODIGO = '-'
CONFUSAS = str.maketrans('OIL', '011')  # letras que el lector de fotos confunde con numeros
DIAS_CODIGO, DIAS_CUIL = 20, 10
PARECIDO = 0.88
POR_DIA = 80                           # PythonAnywhere frena las tareas si se pasa la cuota diaria de procesador (cada foto usa unos segundos)


def limpio(texto):
    """Solo letras y numeros, en mayusculas: la O pasa a 0, y la I y la L a 1."""
    return re.sub(r'[^A-Z0-9]', '', (texto or '').upper()).translate(CONFUSAS)


def _casi(codigo, texto):
    """El codigo con alguna letra mal leida (solo en los codigos largos, de 22 letras y numeros)."""
    n = len(codigo)
    if n < 18:
        return False
    for i in range(len(texto) - n + 1):
        t = texto[i:i + n]
        if (t[:3] == codigo[:3] or t[-3:] == codigo[-3:]) and SequenceMatcher(None, codigo, t, autojunk=False).ratio() >= PARECIDO:
            return True
    return False


def coincide(m, pago, con_errores=False):
    """'codigo' si el comprobante del pago tiene el numero de operacion de este ingreso, 'cuil' si tiene el CUIL de quien pago."""
    if not pago.leido:
        return ''
    dias = abs((m.fecha - pago.fecha).days)
    if dias > DIAS_CODIGO:
        return ''
    es_mp = m.id_externo.startswith('mp|')
    if es_mp:
        codigos = [limpio(c) for c in (m.codigo, m.referencia) if len(c or '') >= 10]
        if any(c in pago.leido for c in codigos) or (con_errores and m.codigo and _casi(limpio(m.codigo), pago.leido)):
            return 'codigo'
    elif len(m.cuit) == 11 and m.cuit != NUESTRO_CUIT and dias <= DIAS_CUIL and m.cuit in pago.leido:
        return 'cuil'
    return ''


def completar_codigos(limite=60):
    """Pide a Mercado Pago el codigo de las transferencias recibidas sin unir que todavia no lo tienen."""
    import requests
    from . import mercadopago as mp
    if not mp.configurado():
        return 0
    n = 0
    movs = Movimiento.objects.filter(cuenta__nombre=mp.CUENTA, origen=Movimiento.ORIGEN_IMPORTADO, revisar=True, importe__gt=0, codigo='',
                                     concepto__startswith='Transferencia recibida', id_externo__startswith='mp|')
    for m in movs.order_by('-fecha')[:limite]:
        r = requests.get(f'https://api.mercadopago.com/v1/payments/{m.id_externo.split("|")[1]}',
                         headers={'Authorization': 'Bearer ' + mp.token()}, timeout=30)
        if r.status_code not in (200, 404):
            break                                         # se sigue en la proxima hora
        datos = r.json() if r.ok else {}
        codigo = ((datos.get('point_of_interaction') or {}).get('transaction_data') or {}).get('e2e_id') or ''
        Movimiento.objects.filter(pk=m.pk).update(codigo=str(codigo)[:40] or SIN_CODIGO)
        n += bool(codigo)
    return n


def disponible():
    return all(shutil.which(p) for p in ('pdftotext', 'pdftoppm', 'tesseract'))


def _correr(*args):
    return subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=60,
                          env={**os.environ, 'OMP_THREAD_LIMIT': '1'}).stdout         # un solo hilo, para no ocupar todo el servidor


def leer(ruta):
    """El texto de un comprobante en PDF o foto, ya limpio."""
    with open(ruta, 'rb') as f:
        es_pdf = f.read(5).startswith(b'%PDF')
    if not es_pdf:
        return limpio(_correr('tesseract', ruta, '-', '--psm', '6'))
    texto = _correr('pdftotext', '-layout', ruta, '-')
    if len(texto.strip()) <= 60:                         # es una foto adentro de un PDF
        with tempfile.TemporaryDirectory() as d:
            _correr('pdftoppm', '-r', '200', '-l', '2', '-png', ruta, os.path.join(d, 'p'))
            texto = ' '.join(_correr('tesseract', os.path.join(d, f), '-', '--psm', '6') for f in sorted(os.listdir(d)))
    return limpio(texto)


def leer_pendientes(limite=20, segundos=150, por_dia=POR_DIA):
    """Lee los comprobantes de los pagos sin unir que tienen algun ingreso del mismo importe y fecha cercana."""
    from . import conciliacion as con
    if not disponible():
        return 0
    limite = min(limite, por_dia - LecturaComprobante.objects.filter(leido_en__gte=timezone.now() - timedelta(days=1)).count())
    if limite <= 0:
        return 0
    ingresos = con.ingresos_sin_asignar()
    pagos = con.pagos_declarados()
    hechas = {(f'i{i}' if i else f's{c}'): a for i, c, a in LecturaComprobante.objects.values_list('inscripcion', 'cuota', 'archivo')}
    fin, n = time.monotonic() + segundos, 0
    for p in sorted(pagos, key=lambda p: p.fecha, reverse=True):
        archivo = getattr(p.obj.comprobPago, 'name', '') or ''
        if not archivo or hechas.get(p.clave) == archivo:
            continue
        if not any(abs(m.importe - p.importe) <= con.TOLERANCIA and abs((m.fecha - p.fecha).days) <= 6 for m in ingresos):
            continue
        if n >= limite or time.monotonic() > fin:
            break
        try:
            texto = leer(p.obj.comprobPago.path)
        except (OSError, ValueError, subprocess.TimeoutExpired):       # no esta el archivo o no se puede leer: lo ve una persona
            texto = ''
        LecturaComprobante.objects.update_or_create(
            inscripcion=p.obj if p.tipo == 'i' else None, cuota=p.obj if p.tipo == 's' else None,
            defaults={'archivo': archivo[:250], 'texto': texto, 'leido_en': timezone.now()})
        n += 1
    return n


def limpiar():
    """Borra el texto de los que ya se unieron o son viejos (queda anotado que se leyo)."""
    from . import conciliacion as con
    sin_unir = {p.clave for p in con.pagos_declarados()}
    viejo = timezone.now() - timedelta(days=90)
    ids = [x.pk for x in LecturaComprobante.objects.exclude(texto='')
           if x.leido_en < viejo or (f'i{x.inscripcion_id}' if x.inscripcion_id else f's{x.cuota_id}') not in sin_unir]
    return LecturaComprobante.objects.filter(pk__in=ids).update(texto='')


def pasada(limite=20, segundos=150, log=lambda *a: None):
    """Lo que hace la tarea de cada hora."""
    from . import conciliacion as con
    codigos = completar_codigos()
    leidos = leer_pendientes(limite, segundos)
    unidos = con.asignar_automaticamente() if codigos or leidos else 0
    limpiar()
    if codigos or leidos or unidos:
        log(f'{codigos} códigos de Mercado Pago, {leidos} comprobantes leídos, {unidos} ingresos unidos')
    return codigos, leidos, unidos
