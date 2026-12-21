"""La campanita: se calcula solo si la pagina la muestra (SimpleLazyObject)."""
from django.utils.functional import SimpleLazyObject


def campanita(request):
    usuario = getattr(request, 'user', None)
    if not usuario or not usuario.is_authenticated:
        return {}

    def calcular():
        from apps.avisos.servicio import resumen
        return resumen(usuario)

    resumen_lazy = SimpleLazyObject(calcular)
    # el numerito rojo del menu "Aprobaciones" sale de las mismas tareas que ya cuenta la campanita
    a_aprobar = SimpleLazyObject(lambda: sum(t['cantidad'] for t in resumen_lazy['tareas']))
    return {'campanita': resumen_lazy, 'a_aprobar': a_aprobar}
