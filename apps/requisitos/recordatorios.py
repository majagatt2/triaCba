"""
Recordatorio al atleta que tiene algo rechazado y no lo reenvio (Mariano, 20/12/2026):
- a los 3 dias del rechazo, una vez;
- si faltan 3 dias o menos para el evento, todos los dias hasta el dia anterior.
Alta o renovacion de asociado (29/12/2026): a los 3 dias del rechazo, una vez.
Si se rechazo sin avisarle no se le recuerda nada; si se le aviso despues, los dias cuentan desde ese aviso.
Un solo email por inscripcion o alta, con todo lo que falta. Sale con la tarea de cada hora, de 9 a 21 (Cordoba).
"""
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from apps.requisitos import asociados, servicio
from apps.requisitos.models import Requisito
from apps.requisitos.permisos import TODOS

ZONA = ZoneInfo('America/Argentina/Cordoba')
DIAS = 3
HORARIO = range(9, 21)


def _fecha(momento):
    return timezone.localtime(momento, ZONA).date() if momento else None


def toca(r, hoy):
    rechazado, ultimo = _fecha(r.avisado_en or r.revisado_en), _fecha(r.recordatorio_en)
    if r.asociado_id:
        return bool(rechazado) and ultimo is None and (hoy - rechazado).days >= DIAS
    faltan = (r.inscripcion.eventoRelacionado.fechaEvento - hoy).days
    if faltan < 1 or not rechazado:
        return False
    if faltan <= DIAS:
        return rechazado < hoy and (ultimo is None or ultimo < hoy)
    return ultimo is None and (hoy - rechazado).days >= DIAS


def enviar_recordatorios(ahora=None):
    """Envia los que tocan. Devuelve cuantos emails salieron."""
    ahora = ahora or timezone.now()
    local = timezone.localtime(ahora, ZONA)
    if local.hour not in HORARIO:
        return 0
    enviados_24h = (Requisito.objects.filter(recordatorio_en__gte=ahora - timedelta(hours=24))
                    .values('inscripcion', 'asociado').distinct().count())
    cupo = settings.REQUISITOS_LIMITE_DIARIO - enviados_24h
    grupos = {}
    for r in [*servicio.esperando(TODOS), *asociados.esperando(TODOS)]:
        if not r.sin_avisar:
            grupos.setdefault((r.inscripcion_id, r.asociado_id), []).append(r)
    enviados = 0
    for reqs in grupos.values():
        if enviados >= cupo:
            break
        if not any(toca(r, local.date()) for r in reqs):
            continue
        if reqs[0].asociado_id:
            salio = asociados.enviar_email(reqs[0].asociado, reqs, recordatorio=True)
        else:
            salio = servicio.enviar_email(reqs[0].inscripcion, reqs, recordatorio=True)
        if salio:
            Requisito.objects.filter(pk__in=[r.pk for r in reqs]).update(recordatorio_en=ahora)
            enviados += 1
    return enviados
