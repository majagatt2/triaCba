"""Quien aprueba (Mariano, 20/12/2026): Alejandro, todos los requisitos; Guada, solo el pago.

Se maneja con dos grupos del Admin. Ser staff o superusuario NO alcanza, a proposito: aprueba solo quien
esta en el grupo."""
from functools import wraps
from zoneinfo import ZoneInfo

from django.contrib.auth.decorators import user_passes_test
from django.utils import timezone

from apps.requisitos.models import Requisito

GRUPO_TODO = 'Aprobador'
GRUPO_PAGOS = 'Aprobador de pagos'
TODOS = tuple(t for t, _ in Requisito.TIPOS)


def grupos_de(user):
    """Nombres de los grupos de la persona (una sola consulta por pagina)."""
    if not getattr(user, 'is_authenticated', False):
        return frozenset()
    if not hasattr(user, '_nombres_de_grupos'):
        user._nombres_de_grupos = frozenset(user.groups.values_list('name', flat=True))
    return user._nombres_de_grupos


def tipos_que_aprueba(user):
    """Los tipos de requisito que esta persona puede ver y aprobar. Tupla vacia: ninguno."""
    grupos = grupos_de(user)
    if GRUPO_TODO in grupos:
        return TODOS
    return (Requisito.PAGO,) if GRUPO_PAGOS in grupos else ()


def aprueba_algo(user):
    return bool(tipos_que_aprueba(user))


def aprueba_todo(user):
    return tipos_que_aprueba(user) == TODOS


solo_aprobadores = user_passes_test(aprueba_algo)
solo_aprobador_general = user_passes_test(aprueba_todo)


def quiere_avisar(post):
    """El tilde "Avisarle" de los rechazos. Las pantallas que no lo tienen (la mesa de acreditacion) avisan siempre."""
    return 'con_tilde' not in post or post.get('avisar') == '1'


def hora_de_cordoba(vista):
    """El portal guarda y muestra en UTC: en estas pantallas, las fechas salen con la hora de Cordoba."""
    @wraps(vista)
    def envuelta(*args, **kwargs):
        with timezone.override(ZoneInfo('America/Argentina/Cordoba')):
            return vista(*args, **kwargs)
    return envuelta
