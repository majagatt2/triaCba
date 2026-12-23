"""
Mail automatico de "tu asociacion esta por vencer", con boton para renovar.

Se manda una sola vez por periodo, a partir de 15 dias antes del vencimiento, a quien:
  - tiene su ultimo periodo aprobado (estado) y todavia no renovo,
  - no recibio ya el aviso de ese periodo.
Lo dispara la tarea programada de cada hora (manage.py enviar_newsletters) y respeta el cupo
diario de Gmail que comparte con los newsletters.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from apps.registro.correo import enviar_html
from apps.socio.situacion import DIAS_AVISO_RENOVACION, hoy_cordoba

log = logging.getLogger(__name__)

POR_TANDA = 30


def _completar(texto, asociado):
    nombre = (asociado.persona.first_name or '').strip().title() or 'Hola'
    vence = asociado.get_vencimiento.strftime('%d/%m/%Y')
    try:
        return texto.replace('{nombre}', nombre).replace('{vence}', vence)
    except AttributeError:
        return texto


def candidatos(hoy=None):
    """Ultimo periodo de cada persona que vence dentro de los proximos 15 dias y sin aviso enviado."""
    from apps.socio.models import Asociado
    hoy = hoy or hoy_cordoba()
    hasta = hoy + timedelta(days=DIAS_AVISO_RENOVACION)
    ultimos = {}
    for a in Asociado.objects.select_related('persona', 'tipoAsociado').prefetch_related('persona__emmacs').exclude(persona=None).order_by('id'):
        ultimos[a.persona_id] = a
    salida = [a for a in ultimos.values()
              if a.estado and a.recordatorio_enviado is None and hoy <= a.get_vencimiento <= hasta
              and a.persona.email]
    return sorted(salida, key=lambda a: a.get_vencimiento)


def contexto(asociado, config):
    from apps.emails.envios import _urls_absolutas
    from apps.socio.situacion import inicio_nuevo_periodo
    sitio = settings.SITIO_URL.rstrip('/')
    return {
        'nombre': (asociado.persona.first_name or '').strip().title(),
        'vence': asociado.get_vencimiento,
        'inicio_nuevo': inicio_nuevo_periodo(asociado.persona, hoy_cordoba()),
        'texto': _urls_absolutas(_completar(config.texto, asociado)),
        'url_renovar': sitio + reverse('asociarse'),   # si no inicio sesion, primero le pide entrar
    }


def enviar_a(asociado, config, para=None):
    """Manda el recordatorio de un asociado (a `para` si es una prueba). True si salio."""
    return enviar_html(_completar(config.asunto, asociado), 'email/recordatorio_renovacion.html',
                       contexto(asociado, config), [para or asociado.persona.email], persona=None if para else asociado.persona)


def cupo_recordatorios():
    """Recordatorios que todavia pueden salir en estas 24 horas. Tienen su propio cupo
    (RECORDATORIOS_LIMITE_DIARIO): no se frenan cuando se pausan los newsletters con
    EMAILS_LIMITE_DIARIO=0 (del 06/12 al 17/12/2026 no salio ninguno por eso)."""
    from apps.socio.models import Asociado
    limite = getattr(settings, 'RECORDATORIOS_LIMITE_DIARIO', 40)
    hace_24h = timezone.now() - timedelta(hours=24)
    return max(0, limite - Asociado.objects.filter(recordatorio_enviado__gte=hace_24h).count())


def enviar_recordatorios(limite=None):
    """Envia los recordatorios pendientes. Devuelve cuantos salieron."""
    from apps.emails.models import RecordatorioRenovacion
    config = RecordatorioRenovacion.actual()
    if not config.activo:
        return 0
    cantidad = min(cupo_recordatorios(), POR_TANDA if limite is None else limite)
    enviados = 0
    for a in candidatos()[:max(0, cantidad)]:
        if enviar_a(a, config):
            a.recordatorio_enviado = timezone.now()
            a.save(update_fields=['recordatorio_enviado'])
            enviados += 1
    return enviados
