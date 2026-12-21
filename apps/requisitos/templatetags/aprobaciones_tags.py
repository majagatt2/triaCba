from django import template

from apps.requisitos import permisos

register = template.Library()


@register.filter
def aprueba_algo(user):
    return permisos.aprueba_algo(user)


@register.filter
def aprueba_todo(user):
    return permisos.aprueba_todo(user)


@register.filter
def en_grupo(user, nombre):
    """{{ user|en_grupo:"Admin" }}. Reemplaza a user.groups.all.0.name == 'Admin', que miraba un solo grupo
    (el primero, sin orden fijo) y dejaba de andar al sumar a la persona a otro."""
    return nombre in permisos.grupos_de(user)


@register.filter
def url_reenvio(requisito):
    """Link firmado para que el atleta mande el reemplazo."""
    from apps.requisitos.servicio import url_reenvio as url
    return url(requisito)
