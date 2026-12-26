"""
Para terceros y Configuracion (26/12/2026). Las dos son paginas de accesos, solo para quien ve la Administracion completa.

- /registro/para_terceros/   los links que se comparten, con para quien es cada uno. "Copiar enlace" copia la direccion
                             completa, con la clave del .env si la pantalla la pide.
- /registro/configuracion/   interruptor de modulos y accesos al Admin; cada uno ve solo lo que su usuario puede abrir.
"""
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.registro.menu import ESCUELA, es_admin
from apps.registro.models import Modulo

solo_admin = user_passes_test(es_admin)

# (titulo, para quien, url, como se entra)
PUBLICO, INTERNO = 'publico', 'interno'
TERCEROS = [
    ('Seguros', [
        ('Seguro de asociados', 'Aseguradora', 'seguro_asociados', 'TERCEROS_CLAVE'),
        ('Seguro de entrenadores', 'Aseguradora', 'seguro_entrenadores', 'TERCEROS_CLAVE'),
        ('Seguro de inscriptos a eventos', 'Aseguradora', 'seguro_inscriptos', 'TERCEROS_CLAVE')]),
    ('Kempes y Agencia Córdoba Deportes', [
        ('Autorizados Kempes', 'Ingreso al Polo Deportivo Kempes', 'lista_kempes', PUBLICO),
        ('Listado para la Agencia', 'Agencia Córdoba Deportes', 'lista_agencia', 'TERCEROS_CLAVE'),
        ('Anexo I (PDF)', 'Se genera acá y se manda el PDF', 'anexo_agencia', INTERNO)]),
    ('Eventos', [
        ('Cronometraje', 'Andrés, de Time Control', 'lista_inscriptos_publico', 'TIME_CONTROL_CLAVE'),
        ('Resultados', 'Público en general', 'resultados_publico', PUBLICO)]),
    ('Asociación', [
        ('Personas asociadas activas', 'Público en general', 'lista_asociados_publico', PUBLICO)]),
]

# (titulo, [(nombre, app, modelo del Admin)])
CONFIGURACION = [
    ('Eventos', [
        ('Tipos de evento', 'inscripcion', 'eventotipo'), ('Modalidades', 'inscripcion', 'eventomodalidade'),
        ('Distancias', 'inscripcion', 'eventodistancia'), ('Categorías', 'inscripcion', 'eventocategoria'),
        ('Bicicletas', 'inscripcion', 'eventobici'), ('Precios de inscripción', 'inscripcion', 'eventocosto'),
        ('Formas de pago', 'inscripcion', 'eventoformaspago')]),
    ('Asociados', [
        ('Tipos de asociado', 'socio', 'asociadotipo'), ('Precios de la cuota', 'socio', 'asociadocosto'),
        ('Formas de pago', 'socio', 'asociadoformaspago'), ('Entrenadores', 'socio', 'entrenadoreskempe'),
        ('Turnos de entrenamiento', 'socio', 'entrenamientoturno'), ('Requisitos para asociarse', 'socio', 'asociadorequisitos'),
        ('Encabezado del Anexo I', 'socio', 'anexoconfig')]),
    ('Tesorería', [
        ('Cuentas y cajas', 'tesoreria', 'cuenta'), ('Categorías', 'tesoreria', 'categoria'), ('Gestiones', 'tesoreria', 'gestion')]),
    ('Portal', [
        ('Usuarios', 'usuarios', 'persona'), ('Grupos y permisos', 'auth', 'group'),
        ('Mensaje de bienvenida', 'registro', 'bienvenida')]),
    ('Escuela', [
        ('Precios', 'escuela', 'escuelacosto'), ('Formas de pago', 'escuela', 'escuelaformaspago'),
        ('Turnos', 'escuela', 'escuelaturnos'), ('Entrenadores', 'escuela', 'escuelaentrenadores'),
        ('Asignación de turnos', 'escuela', 'escuelaasignacturno'), ('Funciones de los profes', 'escuela', 'escuelafuncionesprofes')]),
]


def _enlace(request, titulo, para, url, entrada):
    e = {'titulo': titulo, 'para': para, 'href': reverse(url), 'copiar': '', 'aviso': '', 'con_clave': False,
         'sin_menu': url == 'resultados_publico'}         # la pagina publica no tiene el menu para volver
    if entrada == INTERNO:
        e['aviso'] = 'Solo para la Asociación'
        return e
    completo = request.build_absolute_uri(e['href'])
    if entrada == PUBLICO:
        e['copiar'], e['aviso'] = completo, 'Lo puede abrir cualquiera que tenga el enlace'
        return e
    clave = getattr(settings, entrada, '')
    if clave:
        e.update(copiar=f'{completo}?{urlencode({"clave": clave})}', aviso='El enlace copiado lleva la clave', con_clave=True)
    else:
        e['aviso'] = f'Falta cargar {entrada} en el servidor: por ahora solo entra el staff'
    return e


@never_cache
@login_required
@solo_admin
def para_terceros(request):
    return render(request, 'registro/para_terceros.html', {
        'grupos': [(nombre, [_enlace(request, *fila) for fila in filas]) for nombre, filas in TERCEROS]})


@login_required
@solo_admin
def configuracion(request):
    user, grupos = request.user, []
    for nombre, filas in CONFIGURACION:
        links = [(titulo, reverse(f'admin:{app}_{modelo}_changelist')) for titulo, app, modelo in filas
                 if user.has_perm(f'{app}.view_{modelo}') or user.has_perm(f'{app}.change_{modelo}')]
        if nombre == 'Tesorería':
            links += [('Proveedores', reverse('tesoreria_catalogo', args=['proveedores'])),
                      ('Unidades / eventos', reverse('tesoreria_catalogo', args=['unidades']))]
        if links:
            grupos.append((nombre, links))
    return render(request, 'registro/configuracion.html', {
        'grupos': grupos, 'escuela': Modulo.objects.filter(clave=Modulo.ESCUELA).select_related('modificado_por').first(),
        'pantallas_escuela': [(p.titulo, reverse(p.url)) for p in ESCUELA]})


@require_POST
@login_required
@solo_admin
def modulo_cambiar(request, clave):
    if clave not in dict(Modulo.CLAVES):
        raise Http404
    activo = request.POST.get('activo') == '1'
    m, _ = Modulo.objects.update_or_create(clave=clave, defaults={'activo': activo, 'modificado_por': request.user})
    messages.success(request, f'{m.get_clave_display()}: ' + ('ya aparece en el menú.' if activo else 'ya no aparece en el menú.'))
    return redirect('configuracion')
