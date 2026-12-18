"""La campanita: se calcula solo si la pagina la muestra (SimpleLazyObject)."""
from django.utils.functional import SimpleLazyObject


def campanita(request):
    usuario = getattr(request, 'user', None)
    if not usuario or not usuario.is_authenticated:
        return {}

    def calcular():
        from apps.avisos.servicio import resumen
        return resumen(usuario)

    def emmac_pendientes():
        if not usuario.is_staff:
            return 0
        from apps.socio.emmac import cantidad_pendientes
        return cantidad_pendientes()

    return {'campanita': SimpleLazyObject(calcular), 'emmac_a_verificar': SimpleLazyObject(emmac_pendientes)}
