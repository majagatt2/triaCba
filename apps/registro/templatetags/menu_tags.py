"""Menu de Administracion: ver apps/registro/menu.py."""
from django import template

from apps.registro import menu

register = template.Library()


@register.simple_tag(takes_context=True)
def menu_admin(context):
    request = context.get('request')
    return menu.armar_menu(request, context.get('a_aprobar', 0)) if request else []


@register.simple_tag(takes_context=True)
def pestanias_admin(context):
    request = context.get('request')
    return menu.armar_pestanias(request) if request else None


@register.filter
def es_admin(user):
    return menu.es_admin(user)


@register.filter
def ve_escuela(user):
    return menu.ve_escuela(user)
