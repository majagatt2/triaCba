from django import template
from django.urls import reverse
from django.utils.html import format_html

register = template.Library()


@register.simple_tag(takes_context=True)
def ficha(context, persona):
    """{% ficha persona %}: "Apellido, Nombre" que abre la ficha al costado (persona.js), o solo el nombre si no la puede ver."""
    if not persona:
        return '—'
    from apps.registro.views_hoy import puede_ver_ficha
    nombre = f'{(persona.last_name or "").title()}, {(persona.first_name or "").title()}'.strip(', ')
    request = context.get('request')
    if request is None or not persona.pk or not puede_ver_ficha(request.user):
        return format_html('<b>{}</b>', nombre)
    return format_html('<a class="ver-ficha" data-ficha href="{}">{}</a>', reverse('persona_ficha', args=[persona.pk]), nombre)


@register.filter
def plata(n):
    """$116.875: importes enteros, con punto en los miles siempre."""
    return f'${int(n or 0):,}'.replace(',', '.')
