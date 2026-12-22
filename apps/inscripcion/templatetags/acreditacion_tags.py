"""{{ request.user|puede_acreditar }}: True si el usuario puede usar la pantalla de acreditacion."""
from django import template
from django.utils.safestring import mark_safe

from apps.inscripcion.views_acreditacion import puede_acreditar as _puede

register = template.Library()


@register.filter
def puede_acreditar(user):
    return _puede(user)


@register.filter
def con_qr(inscripciones):
    """Las que tienen el QR a la vista: aprobadas, sin acreditar y con el evento por venir. La mas cercana primero."""
    from apps.inscripcion.qr import se_muestra
    return sorted((i for i in inscripciones if se_muestra(i)), key=lambda i: i.eventoRelacionado.fechaEvento)


@register.filter
def qr_svg(inscripcion):
    from apps.inscripcion import qr
    return mark_safe(qr.svg(qr.url_atleta(inscripcion)))
