"""
Cronometraje: exportar los inscriptos para la empresa (Time Control) e importar los resultados de la carrera.
También "Mis carreras", donde cada atleta ve sus tiempos y posiciones.
"""
from datetime import date

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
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
    if request.method == 'POST':
        archivo = request.FILES.get('archivo')
        if not archivo:
            messages.error(request, 'Elegí el archivo de resultados.')
        elif archivo.size > MAX_ARCHIVO:
            messages.error(request, 'El archivo es demasiado grande para ser un TXT de resultados.')
        else:
            crudo = archivo.read()
            try:
                texto = crudo.decode('utf-8-sig')
            except UnicodeDecodeError:
                texto = crudo.decode('latin-1')
            try:
                imp = res.preparar(evento, texto, archivo.name, request.user)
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


@_solo_staff
def carreras(request):
    """Resultados cargados de todas las carreras, para el staff; desde cada atleta se abre su "Mis carreras"."""
    importaciones = list(ImportacionResultados.objects.select_related('evento')
                         .order_by('-evento__fechaEvento', '-creado'))
    # un mismo archivo puede cubrir varios eventos del día: el selector los nombra a todos
    cubiertos = {}
    for imp_id, nombre in (Resultado.objects.filter(importacion__in=importaciones, evento__isnull=False)
                           .values_list('importacion_id', 'evento__nombreEvento').distinct()):
        cubiertos.setdefault(imp_id, set()).add(nombre)
    for i in importaciones:
        i.eventos_cubiertos = sorted(cubiertos.get(i.pk) or {i.evento.nombreEvento})
    elegida = None
    if request.GET.get('imp', '').isdigit():
        elegida = next((i for i in importaciones if i.pk == int(request.GET['imp'])), None)
    elegida = elegida or next(iter(importaciones), None)
    resultados, modalidades, modalidad, buscar = [], [], request.GET.get('modalidad', ''), request.GET.get('q', '').strip()
    if elegida:
        qs = elegida.resultados.select_related('persona', 'evento').order_by('modalidad', 'posicion', 'nombre')
        modalidades = sorted({m for m in qs.values_list('modalidad', flat=True)})
        if modalidad:
            qs = qs.filter(modalidad=modalidad)
        if buscar:
            qs = qs.filter(Q(nombre__icontains=buscar) | Q(dorsal=buscar) | Q(persona__dni=buscar))
        resultados = list(qs)
    return render(request, 'inscripcion/resultados/carreras.html', {
        'importaciones': importaciones, 'elegida': elegida, 'resultados': resultados,
        'modalidades': modalidades, 'modalidad': modalidad, 'buscar': buscar})
