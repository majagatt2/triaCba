"""
Cronometraje: exportar los inscriptos para la empresa (Time Control) e importar los resultados de la carrera.
También "Mis carreras", donde cada atleta ve sus tiempos y posiciones.
"""
from datetime import date

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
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
    vigente = evento.importaciones_resultados.filter(confirmada=True).first()
    borrador = evento.importaciones_resultados.filter(confirmada=False).first()
    return render(request, 'inscripcion/resultados/evento.html',
                  {'evento': evento, 'vigente': vigente, 'borrador': borrador,
                   'resultados': vigente.resultados.select_related('persona') if vigente else []})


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
    mios = list(Resultado.objects.filter(persona=request.user, importacion__confirmada=True)
                .select_related('evento', 'importacion').order_by('-evento__fechaEvento', 'modalidad'))
    tot = res.totales({r.importacion_id for r in mios})
    for r in mios:
        r.de_total = tot['modalidad'].get((r.importacion_id, r.modalidad))
        r.de_sexo = tot['sexo'].get((r.importacion_id, r.modalidad, r.sexo))
        r.de_categoria = tot['categoria'].get((r.importacion_id, r.modalidad, r.categoria))
    return render(request, 'inscripcion/resultados/mis_carreras.html', {'resultados': mios})
