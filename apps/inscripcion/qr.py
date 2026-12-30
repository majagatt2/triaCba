"""
QR del atleta para acreditarse y lectura de los QR de la mesa (22/12/2026).

Hay dos QR distintos:
- El del atleta: /qr/<inscripcion>-<firma>/ . Va en el email de aprobacion, en el recordatorio y en
  "Mis inscripciones". No lleva nombre ni DNI; la firma impide inventar uno.
- El de los stickers: /n/<numero>-<juego>-<pieza>/ (ej: /n/245-K7-B/). Es generico: solo dice el numero.
  "juego" es igual en todos los stickers de un mismo juego y distingue el 245 de esta carrera del 245 de la
  anterior; "pieza" es B (bici), K (canasto) o C (casco), para el control de transicion (la A, atleta, ya no
  se usa). Los genera stickers.py; cada tanda queda en ImpresionStickers con su "juego". Son reutilizables: al
  acreditar, numero + juego quedan en la inscripcion y ese sticker ya no vale en otra carrera.

Los emails salen al aprobar (y si Gmail falla, los reintenta la tarea de cada hora) y como recordatorio
antes del evento, solo si el evento tiene cargado cuando es la acreditacion.
"""
import io
import re
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.signing import Signer
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.http import base36_to_int, int_to_base36

from apps.inscripcion.models import Inscripcion, hoy_cordoba

ZONA = ZoneInfo('America/Argentina/Cordoba')
HORARIO = range(9, 21)
POR_TANDA = 60
LARGO_FIRMA = 12
RE_ATLETA = re.compile(r'/qr/([0-9a-z]{1,9})-([\w-]{%d})/?$' % LARGO_FIRMA)
RE_STICKER = re.compile(r'(?:^|/n/)(\d{1,5})-([A-Z0-9]{2,4})-([A-Z])/?$')


# ------------------------------------------------------------------------------------- codigos

def _firma(pk):
    return Signer(salt='qr-acreditacion').signature(str(pk))[:LARGO_FIRMA]


def token(inscripcion):
    return f'{int_to_base36(inscripcion.pk)}-{_firma(inscripcion.pk)}'


def url_atleta(inscripcion):
    return f"{settings.SITIO_URL.rstrip('/')}/qr/{token(inscripcion)}/"


def inscripcion_del_qr(texto):
    """La inscripcion del QR leido, o None si no es un QR nuestro (o la firma no coincide)."""
    m = RE_ATLETA.search((texto or '').strip())
    if not m:
        return None
    pk = base36_to_int(m.group(1))
    if not constant_time_compare(_firma(pk), m.group(2)):
        return None
    return Inscripcion.objects.filter(pk=pk).select_related('persona', 'eventoRelacionado').first()


def leer_sticker(texto):
    """{'numero': 245, 'juego': 'K7', 'pieza': 'B'} o None."""
    m = RE_STICKER.search((texto or '').strip())
    return {'numero': int(m.group(1)), 'juego': m.group(2), 'pieza': m.group(3)} if m else None


def error_sticker(sticker, evento):
    """None si el sticker leido se puede entregar en este evento; si no, el texto del error."""
    from apps.inscripcion.models import ImpresionStickers
    imp = ImpresionStickers.objects.filter(juego=sticker['juego']).first()
    if imp is None:
        return 'Ese sticker no es de ninguna tanda del sistema. Usá otro o tipeá el número.'
    if not imp.desde <= sticker['numero'] <= imp.hasta:
        return 'Ese sticker no corresponde a la tanda. Usá otro o tipeá el número.'
    usado = (Inscripcion.objects.filter(numero=sticker['numero'], juego_stickers=sticker['juego'])
             .exclude(eventoRelacionado=evento).select_related('eventoRelacionado').first())
    if usado:
        e = usado.eventoRelacionado
        return f'Ese sticker ya se entregó en otra carrera ({e.nombreEvento}, {e.fechaEvento:%d/%m/%Y}). Usá otro.'
    return None


def se_muestra(inscripcion):
    """El QR se ve solo si sirve: aprobada, sin acreditar y con el evento por venir (o de hoy)."""
    evento = inscripcion.eventoRelacionado
    return bool(evento and inscripcion.confirm_pago and not inscripcion.acreditacion and not evento.ya_paso)


# ------------------------------------------------------------------------------------- dibujo (reportlab ya esta instalado)

def _matriz(texto):
    from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel
    qr = QRCode(None, QRErrorCorrectLevel.M)
    qr.addData(texto)
    qr.make()
    n = qr.getModuleCount()
    return [[bool(qr.isDark(f, c)) for c in range(n)] for f in range(n)]


def svg(texto):
    m, borde = _matriz(texto), 4
    lado = len(m) + 2 * borde
    d = ''.join(f'M{c + borde} {f + borde}h1v1h-1z' for f, fila in enumerate(m) for c, v in enumerate(fila) if v)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {lado} {lado}" shape-rendering="crispEdges" role="img" '
            f'aria-label="Código QR para acreditarte"><rect width="{lado}" height="{lado}" fill="#fff"/>'
            f'<path d="{d}" fill="#000"/></svg>')


def png(texto, modulo=10):
    from PIL import Image
    m, borde = _matriz(texto), 4
    lado = len(m) + 2 * borde
    img = Image.new('1', (lado, lado), 1)
    for f, fila in enumerate(m):
        for c, v in enumerate(fila):
            if v:
                img.putpixel((c + borde, f + borde), 0)
    salida = io.BytesIO()
    img.resize((lado * modulo, lado * modulo), Image.NEAREST).save(salida, 'PNG')
    return salida.getvalue()


# ------------------------------------------------------------------------------------- emails

def en_dias_de_recordatorio(evento, hoy=None):
    faltan = (evento.fechaEvento - (hoy or hoy_cordoba())).days
    return bool(evento.acreditacion_cuando) and 1 <= faltan <= evento.recordatorio_dias


def enviar_email(inscripcion, recordatorio=False):
    """El email con el QR. True si salio (y queda anotado cuando)."""
    from apps.registro.correo import enviar_html
    evento, persona = inscripcion.eventoRelacionado, inscripcion.persona
    faltan = (evento.fechaEvento - hoy_cordoba()).days
    asunto = (f'{"Mañana es" if faltan == 1 else "Se viene"} {evento.nombreEvento}: tu QR para acreditarte' if recordatorio
              else f'Inscripción aprobada a {evento.nombreEvento}: tu QR para acreditarte')
    ok = enviar_html(asunto, 'email/qr_acreditacion.html',
                     {'persona': persona, 'evento': evento, 'i': inscripcion, 'recordatorio': recordatorio, 'faltan': faltan,
                      'mis_inscripciones': settings.SITIO_URL.rstrip('/') + reverse('mis_inscripciones')},
                     [persona.email], imagenes={'qr': png(url_atleta(inscripcion))})
    if ok:
        ahora = timezone.now()
        campos = {'recordatorio_evento_en': ahora} if recordatorio else {'qr_pendiente': False, 'qr_enviado_en': ahora}
        if en_dias_de_recordatorio(evento):          # aprobada a ultimo momento: este email ya lleva hora y lugar
            campos['recordatorio_evento_en'] = ahora
        Inscripcion.objects.filter(pk=inscripcion.pk).update(**campos)
    return ok


def aprobada(inscripcion):
    """La llama requisitos.recalcular() cuando la inscripcion queda aprobada. Un solo email por inscripcion."""
    from django.db import transaction
    if inscripcion.eventoRelacionado.fechaEvento <= hoy_cordoba():
        return
    if Inscripcion.objects.filter(pk=inscripcion.pk, qr_enviado_en__isnull=True).update(qr_pendiente=True):
        transaction.on_commit(lambda: _enviar_si_sigue_aprobada(inscripcion.pk))


def _enviar_si_sigue_aprobada(pk):
    i = (Inscripcion.objects.filter(pk=pk, qr_pendiente=True, confirm_pago=True)
         .select_related('persona', 'eventoRelacionado').first())
    return bool(i and enviar_email(i))


def enviados_24h(ahora=None):
    """Emails con QR de las ultimas 24 horas (los descuenta el cupo de los emails masivos)."""
    from django.db.models import Q
    desde = (ahora or timezone.now()) - timedelta(hours=24)
    return Inscripcion.objects.filter(Q(qr_enviado_en__gte=desde) | Q(recordatorio_evento_en__gte=desde)).count()


def enviar_pendientes(ahora=None):
    """Para la tarea de cada hora: los de aprobacion que fallaron y los recordatorios que tocan hoy."""
    ahora = ahora or timezone.now()
    local = timezone.localtime(ahora, ZONA)
    if local.hour not in HORARIO:
        return 0
    cupo = min(POR_TANDA, settings.EVENTO_LIMITE_DIARIO - enviados_24h(ahora))
    if cupo <= 0:
        return 0
    base = (Inscripcion.objects.filter(confirm_pago=True, acreditacion=False)
            .select_related('persona', 'eventoRelacionado').order_by('eventoRelacionado__fechaEvento', 'pk'))
    hoy = local.date()
    tocan = [(i, False) for i in base.filter(qr_pendiente=True, eventoRelacionado__fechaEvento__gt=hoy)[:cupo]]
    ya = {i.pk for i, _ in tocan}
    proximos = (base.filter(recordatorio_evento_en__isnull=True, eventoRelacionado__fechaEvento__gt=hoy,
                            eventoRelacionado__fechaEvento__lte=hoy + timedelta(days=30),
                            eventoRelacionado__recordatorio_dias__gt=0)
                .exclude(eventoRelacionado__acreditacion_cuando=''))
    tocan += [(i, True) for i in proximos if i.pk not in ya and en_dias_de_recordatorio(i.eventoRelacionado, hoy)]
    enviados = fallas = 0
    for i, recordatorio in tocan[:cupo]:
        if enviar_email(i, recordatorio):
            enviados += 1
            fallas = 0
        else:
            fallas += 1
            if fallas == 3:            # tres seguidas: Gmail no esta tomando emails, se sigue en una hora
                break
    return enviados
