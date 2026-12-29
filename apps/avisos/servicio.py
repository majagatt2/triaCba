"""Crear avisos, contarlos y armar lo que muestra la campanita."""
from django.urls import reverse
from django.utils import timezone

from apps.avisos.models import Aviso

TIPO_EMMAC_RECHAZADO = 'emmac_rechazado'
TIPO_EMMAC_VERIFICADO = 'emmac_verificado'
TIPO_REQUISITO_RECHAZADO = 'requisito_rechazado'
TIPO_INSCRIPCION_OK = 'inscripcion_ok'
TIPO_GENERAL = 'general'

ICONOS = {TIPO_EMMAC_RECHAZADO: 'bi-x-circle-fill text-danger',
          TIPO_EMMAC_VERIFICADO: 'bi-check-circle-fill text-success',
          TIPO_REQUISITO_RECHAZADO: 'bi-x-circle-fill text-danger',
          TIPO_INSCRIPCION_OK: 'bi-check-circle-fill text-success',
          TIPO_GENERAL: 'bi-info-circle-fill text-primary'}


def crear(persona, tipo, titulo, texto='', enlace=''):
    return Aviso.objects.create(persona=persona, tipo=tipo, titulo=titulo[:120], texto=texto[:300], enlace=enlace[:200])


def no_leidos(persona):
    return Aviso.objects.filter(persona=persona, leido_en__isnull=True)


def marcar_leidos(persona, ids=None):
    qs = no_leidos(persona)
    if ids is not None:
        qs = qs.filter(id__in=ids)
    return qs.update(leido_en=timezone.now())


def tareas_staff(usuario):
    """Pendientes del staff que se cuentan en el momento. Cada uno: titulo, cantidad, enlace, icono."""
    from apps.requisitos.permisos import tipos_que_aprueba
    tipos = tipos_que_aprueba(usuario)              # Alejandro: todo; Guada: solo pagos
    if not tipos:
        return []
    from apps.requisitos.models import Requisito
    from apps.requisitos.servicio import a_revisar, certificados_sueltos
    tareas = []
    n = a_revisar(tipos).values('inscripcion').distinct().count()
    if n:
        tareas.append({'clave': 'inscripciones', 'titulo': f'{n} inscripciones para revisar' if n > 1 else '1 inscripción para revisar',
                       'cantidad': n, 'enlace': reverse('aprobaciones'), 'icono': 'bi-clipboard-check-fill'})
    from apps.requisitos.asociados import a_revisar as altas
    n = altas(tipos).values('asociado').distinct().count()
    if n:
        tareas.append({'clave': 'asociados', 'titulo': f'{n} asociados para aprobar' if n > 1 else '1 asociado para aprobar',
                       'cantidad': n, 'enlace': reverse('aprobaciones_asociados'), 'icono': 'bi-person-plus-fill'})
    n = certificados_sueltos().count() if Requisito.CERTIFICADO in tipos else 0
    if n:
        tareas.append({'clave': 'emmac', 'titulo': f'{n} certificados a verificar' if n > 1 else '1 certificado a verificar',
                       'cantidad': n, 'enlace': reverse('emmac_a_verificar'), 'icono': 'bi-file-earmark-medical-fill'})
    if Requisito.CERTIFICADO in tipos:
        from apps.socio.condicion import a_revisar as cambios
        n = cambios().count()
        if n:
            tareas.append({'clave': 'condicion', 'titulo': f'{n} cambios de condición' if n > 1 else '1 cambio de condición',
                           'cantidad': n, 'enlace': reverse('aprobaciones_condiciones'), 'icono': 'bi-arrow-left-right'})
    return tareas


VENTANA = 30   # la campanita mira los ultimos 30 avisos (una sola consulta por pagina)


def resumen(usuario, ultimos=6):
    """Lo de la campanita: tareas del staff, ultimos avisos y el total para el numero.
    Una sola consulta para los avisos: los sin leer se cuentan entre los ultimos VENTANA."""
    if not getattr(usuario, 'is_authenticated', False):
        return {'total': 0, 'tareas': [], 'avisos': [], 'no_leidos': 0}
    tareas = tareas_staff(usuario)
    recientes = list(Aviso.objects.filter(persona=usuario).order_by('-creado', '-id')[:VENTANA])
    n = sum(1 for a in recientes if a.leido_en is None)
    avisos = recientes[:ultimos]
    for a in avisos:
        a.icono = ICONOS.get(a.tipo, ICONOS[TIPO_GENERAL])
    return {'total': n + sum(t['cantidad'] for t in tareas), 'tareas': tareas, 'avisos': avisos, 'no_leidos': n}
