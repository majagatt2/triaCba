"""
Cronometraje: exportar los inscriptos para la empresa (Time Control) e importar los resultados de la carrera.
También "Mis carreras", donde cada atleta ve sus tiempos y posiciones.
"""
from datetime import date, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from . import resultados as res
from .cronometraje import PROVEEDORES
from .models import Eventos, ImportacionResultados, Inscripcion, Resultado

MAX_ARCHIVO = 2 * 1024 * 1024


def clave_ok(request):
    """Andrés entra sin usuario: el link lleva la clave TIME_CONTROL_CLAVE (del .env). El staff entra siempre."""
    if request.user.is_authenticated and request.user.is_staff:
        return True
    clave = getattr(settings, 'TIME_CONTROL_CLAVE', '')
    return bool(clave) and request.GET.get('clave') == clave


def exportar_timecontrol(request, pk):
    if not clave_ok(request):
        raise Http404
    evento = get_object_or_404(Eventos, pk=pk)
    # solo los acreditados: son los que efectivamente retiraron dorsal y chip
    inscripciones = (Inscripcion.objects.filter(eventoRelacionado=evento, confirm_pago=True, acreditacion=True)
                     .select_related('persona').order_by('numero', 'id'))
    contenido = PROVEEDORES['timecontrol']['excel'](inscripciones)
    nombre = ''.join(c if c.isalnum() else '_' for c in evento.nombreEvento.upper())[:60]
    r = HttpResponse(contenido, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r['Content-Disposition'] = f'attachment; filename="{nombre}-{date.today():%Y-%m-%d}.xlsx"'
    return r


def _solo_staff(vista):
    @login_required
    def envuelta(request, *args, **kwargs):
        if not request.user.is_staff:
            raise Http404
        return vista(request, *args, **kwargs)
    envuelta.__name__ = vista.__name__
    return envuelta


@_solo_staff
def resultados_evento(request, pk):
    """Subir el archivo de resultados de un evento y ver lo que ya está cargado."""
    evento = get_object_or_404(Eventos, pk=pk)
    if request.method == 'POST' and request.POST.get('enlace'):
        from .resultados_enlace import EnlaceInvalido, descargar
        enlace = request.POST['enlace'].strip()
        try:
            proveedor, contenido = descargar(enlace)
            imp = res.preparar(evento, contenido, enlace, request.user, proveedor=proveedor)
            return redirect('resultados_revisar', imp.pk)
        except (EnlaceInvalido, ValueError) as e:
            messages.error(request, str(e))
        except Exception as e:                     # red caída, formato raro...
            messages.error(request, f'No se pudo leer el enlace ({e.__class__.__name__}).')
    elif request.method == 'POST':
        archivo = request.FILES.get('archivo')
        if not archivo:
            messages.error(request, 'Elegí el archivo de resultados.')
        elif archivo.size > MAX_ARCHIVO * 5:
            messages.error(request, 'El archivo es demasiado grande para ser de resultados.')
        else:
            crudo = archivo.read()
            proveedor = 'timecontrol'
            if crudo[:2] == b'PK' or crudo[:4] == b'\xd0\xcf\x11\xe0':     # Excel (planilla de resultados)
                texto, proveedor = crudo, 'planilla'
            else:
                try:
                    texto = crudo.decode('utf-8-sig')
                except UnicodeDecodeError:
                    texto = crudo.decode('latin-1')
            try:
                imp = res.preparar(evento, texto, archivo.name, request.user, proveedor=proveedor)
                return redirect('resultados_revisar', imp.pk)
            except ValueError as e:
                messages.error(request, str(e))
    del_dia = res.importaciones_del_dia(evento)
    vigentes = list(del_dia.filter(confirmada=True).order_by('creado'))
    borradores = list(del_dia.filter(confirmada=False).order_by('creado'))
    otros = [e for e in res.eventos_del_dia(evento) if e.pk != evento.pk]
    resultados = list(Resultado.objects.filter(importacion__in=vigentes).select_related('persona')
                      .order_by('modalidad', 'posicion', 'nombre'))
    return render(request, 'inscripcion/resultados/evento.html',
                  {'evento': evento, 'vigentes': vigentes, 'borradores': borradores, 'otros_del_dia': otros,
                   'resultados': resultados, 'vinculados': sum(1 for r in resultados if r.persona_id)})


@_solo_staff
def resultados_revisar(request, pk):
    imp = get_object_or_404(ImportacionResultados, pk=pk)
    if request.method == 'POST':
        if 'confirmar' in request.POST:
            res.confirmar(imp)
            messages.success(request, f'Listo: {imp.vinculados} resultados cargados. Los atletas ya los ven en '
                                      f'"Mis carreras".')
        elif 'descartar' in request.POST and not imp.confirmada:
            imp.delete()
            messages.info(request, 'Descartado: no se cargó ningún resultado.')
        return redirect('resultados_evento', imp.evento_id)
    return render(request, 'inscripcion/resultados/revisar.html', {'imp': imp, **res.revision(imp)})


@login_required
def mis_carreras(request):
    # el staff puede ver la pantalla de cualquier atleta (?persona=ID), incluso con resultados aún sin confirmar
    atleta, vista_previa = request.user, False
    if request.user.is_staff and request.GET.get('persona', '').isdigit():
        from apps.usuarios.models import Persona
        atleta, vista_previa = get_object_or_404(Persona, pk=request.GET['persona']), True
    filtro = {} if vista_previa else {'importacion__confirmada': True}
    mios = list(Resultado.objects.filter(persona=atleta, **filtro)
                .select_related('evento', 'importacion').order_by('-evento__fechaEvento', 'modalidad'))
    tot = res.totales({r.importacion_id for r in mios})
    for r in mios:
        r.de_total = tot['modalidad'].get((r.importacion_id, r.modalidad))
        r.de_sexo = tot['sexo'].get((r.importacion_id, r.modalidad, r.sexo))
        r.de_categoria = tot['categoria'].get((r.importacion_id, r.modalidad, r.categoria))
    return render(request, 'inscripcion/resultados/mis_carreras.html',
                  {'resultados': mios, 'vista_previa': vista_previa, 'atleta': atleta})


def _sexo(r):
    s = (r.sexo or (r.persona.sexo if r.persona_id else '') or '').strip().upper()[:1]
    return {'V': 'M', 'H': 'M', 'W': 'F', 'D': 'F'}.get(s, s)


def _num(n):
    return n if n is not None else 10 ** 6          # sin posición (no terminó) al final


def armar_resultados(request, solo_confirmados=False):
    """Lo que muestran Carreras (staff) y la página pública de resultados: eventos con resultados, el elegido
    (por defecto el más reciente), y sus resultados en secciones según la vista:
      general:   modalidad > sexo (mujeres, varones) > tiempo
      categoria: modalidad > sexo > categoría > tiempo"""
    base = Resultado.objects.all()
    if solo_confirmados:
        base = base.filter(importacion__confirmada=True)
    filas = (base.values('evento_id', 'evento__nombreEvento', 'evento__fechaEvento', 'importacion__confirmada')
             .annotate(n=Count('id')).order_by('-evento__fechaEvento', 'evento__nombreEvento'))
    eventos = {}
    for f in filas:
        e = eventos.setdefault(f['evento_id'], {'pk': f['evento_id'], 'nombre': f['evento__nombreEvento'],
                                                'fecha': f['evento__fechaEvento'], 'sin_confirmar': False, 'n': 0})
        e['n'] += f['n']
        e['sin_confirmar'] |= not f['importacion__confirmada']
    eventos = list(eventos.values())
    pk = int(request.GET['evento']) if request.GET.get('evento', '').isdigit() else None
    elegido = next((e for e in eventos if e['pk'] == pk), None) or next(iter(eventos), None)
    vista = 'categoria' if request.GET.get('vista') == 'categoria' else 'general'
    modalidad, buscar = request.GET.get('modalidad', ''), request.GET.get('q', '').strip()
    secciones, modalidades, borradores = [], [], []
    if elegido:
        todos = list(base.filter(evento_id=elegido['pk']).select_related('persona', 'importacion'))
        # si una modalidad está en un archivo confirmado y en otro nuevo sin confirmar, se muestra el más nuevo
        ultimo = {}
        for r in todos:
            if r.modalidad not in ultimo or r.importacion.creado > ultimo[r.modalidad].creado:
                ultimo[r.modalidad] = r.importacion
        todos = [r for r in todos if r.importacion_id == ultimo[r.modalidad].pk]
        borradores = sorted({r.importacion for r in todos if not r.importacion.confirmada}, key=lambda i: i.pk)
        modalidades = sorted(ultimo)
        if modalidad:
            todos = [r for r in todos if r.modalidad == modalidad]
        if buscar:
            b = buscar.lower()
            todos = [r for r in todos if b in r.nombre.lower() or r.dorsal == buscar
                     or (not solo_confirmados and r.persona_id and r.persona.dni == buscar)]
        orden_sexo = {'F': 0, 'M': 1}
        for r in todos:
            r.sexo_letra = _sexo(r)
        if vista == 'categoria':
            clave = lambda r: (r.modalidad, orden_sexo.get(r.sexo_letra, 2), r.categoria,
                               _num(r.posicion_categoria), r.tiempo or timedelta.max, r.nombre)
            grupo = lambda r: (r.modalidad, r.sexo_letra, r.categoria)
        else:
            clave = lambda r: (r.modalidad, orden_sexo.get(r.sexo_letra, 2), _num(r.posicion_sexo),
                               r.tiempo or timedelta.max, r.nombre)
            grupo = lambda r: (r.modalidad, r.sexo_letra, '')
        for r in sorted(todos, key=clave):
            g = grupo(r)
            if not secciones or secciones[-1]['clave'] != g:
                sexo = {'F': 'Mujeres', 'M': 'Varones'}.get(g[1], 'Sin sexo')
                secciones.append({'clave': g, 'modalidad': g[0], 'sexo': sexo, 'categoria': g[2],
                                  'titulo': ' · '.join(x for x in (g[0], sexo, g[2]) if x), 'filas': []})
            secciones[-1]['filas'].append(r)
    return {'eventos': eventos, 'elegido': elegido, 'vista': vista, 'secciones': secciones,
            'borradores': borradores, 'modalidades': modalidades, 'modalidad': modalidad, 'buscar': buscar}


@_solo_staff
def carreras(request):
    """Resultados por evento, para el staff (incluye lo sin confirmar). Desde cada atleta se abre su "Mis carreras"."""
    return render(request, 'inscripcion/resultados/carreras.html', armar_resultados(request))


def resultados_publico(request):
    """Página pública de resultados: solo lo confirmado. Por defecto, la última carrera."""
    return render(request, 'inscripcion/resultados/publico.html', armar_resultados(request, solo_confirmados=True))
