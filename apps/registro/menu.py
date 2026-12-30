"""
Menu de Administracion (26/12/2026): que entradas hay, quien ve cada una y que pantallas tiene adentro.

Todo sale de BLOQUES. Para sumar una pantalla alcanza con agregar una Pestania; para sumar una entrada, una Entrada.
- `ve`: la regla de quien la ve. Es solo el menu: cada vista sigue controlando su propio permiso.
- `paginas`: los nombres de url (urls.py) que marcan esa entrada, ademas de la propia. Asi la ficha de un evento marca Eventos.
La entrada aparece si la persona ve al menos una de sus pestanias, y lleva a la primera que puede ver.
"""
from dataclasses import dataclass
from typing import Callable, Tuple

from django.urls import reverse

from apps.requisitos.permisos import aprueba_algo, grupos_de

PROFES = ('cmonasterolo', 'mpolo')          # profes de la Escuela: entran sin ser staff


# ------------------------------------------------------------------------------------------- quien ve que

def es_admin(user):
    """Ve la Administracion completa: staff y del grupo Admin."""
    return user.is_authenticated and user.is_staff and 'Admin' in grupos_de(user)


def ve_eventos(user):
    return es_admin(user) or 'Inscripciones' in grupos_de(user)


def ve_tesoreria(user):
    from apps.tesoreria.views import GRUPO_CARGA, GRUPO_LECTURA
    return user.is_staff or bool({GRUPO_CARGA, GRUPO_LECTURA} & grupos_de(user))


def ve_automaticos(user):
    from apps.registro.views_hoy import ve_salud          # el registro muestra motivos de rechazo
    return es_admin(user) and ve_salud(user)


def es_profe(user):
    return user.username in PROFES


def ve_escuela(user):
    """Los profes, siempre. El staff, cuando la Escuela esta activa (se prende en Configuracion)."""
    from apps.registro.models import Modulo
    return es_profe(user) or (user.is_staff and Modulo.esta_activo(Modulo.ESCUELA))


def todos(user):
    return True


# ------------------------------------------------------------------------------------------- que hay

@dataclass(frozen=True)
class Pestania:
    titulo: str
    url: str
    ve: Callable = todos
    paginas: Tuple[str, ...] = ()
    vistas: Tuple['Pestania', ...] = ()     # segunda fila: otras formas de ver la misma lista

    @property
    def todas(self):
        return {self.url, *self.paginas, *(v.url for v in self.vistas)}


@dataclass(frozen=True)
class Entrada:
    titulo: str
    icono: str
    color: str
    ve: Callable
    url: str = ''
    pestanias: Tuple[Pestania, ...] = ()
    paginas: Tuple[str, ...] = ()
    clave: str = ''

    @property
    def todas(self):
        return {self.url, *self.paginas}.union(*(p.todas for p in self.pestanias)) - {''}


ESCUELA = (
    Pestania('Alumnos', 'lista_escuela'),
    Pestania('Pagos', 'lista_pagos_escuelaAdmin'),
    Pestania('Pagos por mes', 'lista_pagos_escuelaAdmin_mensual'),
    Pestania('Estadísticas', 'estad_escuela'),
)

BLOQUES = (
    ('Día a día', (
        Entrada('Hoy', 'bi-sun-fill', 'm-rojo', todos, 'hoy', paginas=('index2', 'adminWeb')),
        Entrada('Aprobaciones', 'bi-clipboard-check-fill', 'm-verde', aprueba_algo, 'aprobaciones', clave='aprobaciones', paginas=(
            'aprobaciones_ficha', 'inscripcion_pago', 'aprobaciones_asociados', 'aprobaciones_asociado',
            'aprobaciones_asociados_esperando', 'aprobaciones_asociados_aprobados', 'aprobaciones_condiciones', 'aprobaciones_condicion', 'aprobaciones_esperando',
            'aprobaciones_certificados', 'carga_inicial', 'carga_inicial_ficha', 'emmac_a_verificar')),
    )),
    ('Gestión', (
        Entrada('Eventos', 'bi-flag-fill', 'm-naranja', ve_eventos, pestanias=(
            Pestania('Eventos', 'lista_eventos', paginas=('lista_inscriptos_admin',)),
            Pestania('Acreditación', 'acreditacion', es_admin, paginas=('acreditacion_evento',)),
            Pestania('Resultados', 'carreras', es_admin, paginas=('resultados_evento', 'resultados_revisar')),
            Pestania('Stickers con QR', 'acreditacion_stickers', es_admin, paginas=('acreditacion_stickers_pdf',)),
        )),
        Entrada('Personas', 'bi-people-fill', 'm-verde', es_admin, paginas=('persona_ficha', 'persona_buscar'), pestanias=(
            Pestania('Asociados', 'lista_asociados', vistas=(
                Pestania('Activos', 'lista_asociados'),
                Pestania('A vencer', 'asociados_a_vencer'),
                Pestania('Padrón asamblea', 'lista_asociados_asamblea'),
                Pestania('Por entrenador', 'lista_entrenadores'),
            )),
            Pestania('Todas las personas', 'lista_personas'),
            Pestania('Pagos de socios', 'lista_pagos_socios', paginas=('cta_cte_socios',)),
        )),
        Entrada('Tesorería', 'bi-cash-stack', 'm-azul', ve_tesoreria, 'tesoreria_tablero', clave='tesoreria'),
        Entrada('Escuela', 'bi-mortarboard-fill', 'm-celeste', ve_escuela, pestanias=ESCUELA),
    )),
    ('Asociación', (
        Entrada('Comunicación', 'bi-envelope-paper-fill', 'm-azul', es_admin, pestanias=(
            Pestania('Emails masivos', 'desk_email', paginas=('create_email', 'detail_email')),
            Pestania('Recordatorio de vencimiento', 'recordatorio_renovacion'),
            Pestania('Emails automáticos', 'emails_automaticos', ve_automaticos),
        )),
        Entrada('Estadísticas', 'bi-bar-chart-fill', 'm-azul', es_admin, 'resumen'),
        Entrada('Para terceros', 'bi-share-fill', 'm-violeta', es_admin, 'para_terceros', paginas=(
            'seguro_asociados', 'seguro_entrenadores', 'seguro_inscriptos', 'lista_kempes', 'lista_agencia', 'anexo_agencia',
            'lista_inscriptos_publico', 'lista_asociados_publico')),
        Entrada('Configuración', 'bi-gear-fill', 'm-gris', es_admin, 'configuracion'),
    )),
)

SIN_PESTANIAS = {'acreditacion_evento'}     # la mesa se usa en el celular: todo el lugar para la lista


# ------------------------------------------------------------------------------------------- para las plantillas

def _pagina(request):
    r = getattr(request, 'resolver_match', None)
    return (r.url_name or '') if r else ''


def _es_actual(entrada, pagina):
    if entrada.clave == 'tesoreria' and pagina.startswith('tesoreria_'):
        return True
    return pagina in entrada.todas


def _visibles(entrada, user):
    return [p for p in entrada.pestanias if p.ve(user)]


def armar_menu(request, a_aprobar=0):
    """[(bloque, [entrada...])] con lo que ve esta persona. Las reglas usan los grupos ya leidos: no suman consultas."""
    user, pagina, bloques = request.user, _pagina(request), []
    if not user.is_authenticated:
        return bloques
    for nombre, entradas in BLOQUES:
        items = []
        for e in entradas:
            if not e.ve(user):
                continue
            url = e.url or _visibles(e, user)[0].url
            items.append({'titulo': e.titulo, 'icono': e.icono, 'color': e.color, 'href': reverse(url),
                          'activa': _es_actual(e, pagina), 'numero': a_aprobar if e.clave == 'aprobaciones' else 0})
        if items:
            bloques.append((nombre, items))
    return bloques


def armar_pestanias(request):
    """Las pestanias de la entrada actual (y su segunda fila), o None si no lleva."""
    user, pagina = getattr(request, 'user', None), _pagina(request)
    if not user or not user.is_authenticated or not pagina or pagina in SIN_PESTANIAS:
        return None
    if pagina in {p.url for p in ESCUELA} and not ve_escuela(user):
        if not es_admin(user):                       # Escuela apagada: el staff la consulta desde Configuracion
            return None
        entrada, filas = 'Escuela', ESCUELA
    else:
        e = next((e for _, es in BLOQUES for e in es if e.pestanias and pagina in e.todas and e.ve(user)), None)
        if not e:
            return None
        entrada, filas = e.titulo, _visibles(e, user)
    actual = next((p for p in filas if pagina in p.todas), None)
    if len(filas) < 2 or not actual:                 # la ficha de una persona se abre desde muchos lados: sin pestanias
        return None
    return {'entrada': entrada,
            'filas': [{'titulo': p.titulo, 'href': reverse(p.url), 'activa': p is actual} for p in filas],
            'vistas': [{'titulo': v.titulo, 'href': reverse(v.url), 'activa': v.url == pagina} for v in actual.vistas]}
