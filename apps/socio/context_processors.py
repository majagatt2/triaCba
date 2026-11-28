"""Datos para el menu lateral del atleta (se calculan solo si el menu los usa)."""
from django.utils.functional import SimpleLazyObject


def menu_atleta(request):
    usuario = getattr(request, 'user', None)
    if not usuario or not usuario.is_authenticated:
        return {}

    def situacion():
        from apps.socio.situacion import situacion_de
        return situacion_de(usuario)

    def eventos_abiertos():
        from apps.inscripcion.models import Eventos
        return sum(1 for e in Eventos.para_listado() if e.estado_inscripcion == 'abierta')

    return {'sit_socio': SimpleLazyObject(situacion), 'eventos_abiertos': SimpleLazyObject(eventos_abiertos)}
