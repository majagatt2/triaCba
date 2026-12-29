"""
EMMAC desde el portal (18/12/2026):
- /asociado/emmac/              "Certificaciones medicas": historial del atleta y "Subir certificado".
- /asociado/emmac/a-verificar/  certificados a verificar (solo Alejandro, grupo Aprobador): verificar, corregir el vencimiento o
                                rechazar con motivo (el atleta ve el motivo y le llega un email).
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.socio import emmac as srv
from apps.requisitos.servicio import con_nota
from apps.requisitos.permisos import hora_de_cordoba, quiere_avisar, solo_aprobador_general, tipos_que_aprueba
from apps.socio.forms import EmmacAtletaForm
from apps.socio.models import Emmac


def datos_js(persona):
    """Lo que necesita emmac_vence.js para proponer el vencimiento."""
    nac = getattr(persona, 'fechaNacimiento', None)
    return {'emmac_nacimiento': nac.isoformat() if nac else '',
            'emmac_cumple_desde': srv.EMMAC_CUMPLE_DESDE.isoformat()}


@hora_de_cordoba
@login_required
def mis_emmac(request):
    persona = request.user
    if request.method == 'POST':
        form = EmmacAtletaForm(request.POST, request.FILES)
        if form.is_valid():
            d = form.cleaned_data
            srv.subir_atleta(persona, d['archivo'], d['emision'], d['vencimiento'], tipo=d['tipo'],
                             nombre_tipo=d['nombre_tipo'])
            messages.success(request, 'Listo: subiste tu certificado. La Asociación lo va a verificar.')
            return redirect('mis_emmac')
    else:
        form = EmmacAtletaForm()
    # arriba, el EMMAC; si no tiene, el ultimo certificado de otro tipo
    actual = srv.emmac_actual(persona) or persona.emmacs.filter(rechazado_en__isnull=True).order_by('-registrado', '-id').first()
    otros = [e for e in persona.emmacs.prefetch_related('cambios').order_by('-registrado', '-id')
             if not actual or e.pk != actual.pk]
    rechazado = next((e for e in otros if e.rechazado and (not actual or e.registrado > actual.registrado)), None)
    abrir = request.method == 'POST' or request.GET.get('subir') == '1' or not actual \
        or actual.vigencia != 'vigente' or rechazado is not None
    contexto = {'actual': actual, 'otros': otros, 'rechazado': rechazado, 'form': form, 'abrir_form': abrir,
                **datos_js(persona)}
    for e in [actual, *otros]:
        if e:
            e.linea = srv.linea_de_tiempo(e)
    return render(request, 'socio/mis_emmac.html', contexto)


def _volver(request, defecto='emmac_a_verificar'):
    volver = request.POST.get('volver') or ''
    if volver and url_has_allowed_host_and_scheme(volver, allowed_hosts={request.get_host()}):
        return redirect(volver)
    return redirect(defecto)


@hora_de_cordoba
@login_required
@solo_aprobador_general
def a_verificar(request):
    from apps.requisitos.servicio import aprobadas_sin_registrar
    from apps.requisitos.views import _pestanias
    pend = list(srv.pendientes())
    revisados = (Emmac.objects.filter(a_verificar=True).exclude(verificado=False, rechazado_en__isnull=True)
                 .select_related('persona', 'verificado_por', 'rechazado_por').order_by('-modificado_en')[:20])
    return render(request, 'socio/emmac_a_verificar.html', {
        'sin_registrar': aprobadas_sin_registrar().count(), 'pendientes': pend, 'revisados': revisados, 'tipos_certificado': Emmac.TIPOS,
        **_pestanias('certificados', tipos_que_aprueba(request.user))})


def _aviso(request, nivel, texto):
    """En la mesa de acreditacion el aviso va arriba de la pantalla (sin ventana emergente)."""
    if '/acreditacion/' in (request.POST.get('volver') or ''):
        request.session['acreditacion_aviso'] = {'tipo': 'ok' if nivel == 'ok' else 'error', 'texto': texto}
    elif nivel == 'ok':
        messages.success(request, texto)
    else:
        messages.error(request, texto)


@login_required
@solo_aprobador_general
@require_POST
def revisar(request, pk):
    e = get_object_or_404(Emmac.objects.select_related('persona'), pk=pk)
    nombre = f'{e.persona.last_name}, {e.persona.first_name}'
    accion = request.POST.get('accion')
    if accion == 'verificar':
        vence = request.POST.get('vencimiento') or ''
        nuevo = None
        if vence:
            from datetime import date
            try:
                nuevo = date.fromisoformat(vence)
            except ValueError:
                _aviso(request, 'error', 'La fecha de vencimiento no es válida.')
                return _volver(request)
        srv.verificar(e, request.user, vencimiento=nuevo, tipo=request.POST.get('tipo'),
                      nombre_tipo=request.POST.get('nombre_tipo'),
                      motivo=con_nota('Verificado contra el certificado' + (' (vencimiento corregido)' if nuevo and nuevo != e.vencimiento else ''),
                               request.POST.get('nota')))
        _aviso(request, 'ok', f'{e.etiqueta} de {nombre} verificado.')
    elif accion == 'rechazar':
        motivo = (request.POST.get('motivo') or '').strip()
        if not motivo:
            _aviso(request, 'error', 'Para rechazar hace falta escribir el motivo (lo ve el atleta).')
            return _volver(request)
        avisar = quiere_avisar(request.POST)
        srv.rechazar(e, request.user, motivo, avisar=avisar)
        _aviso(request, 'ok', f'{e.etiqueta} de {nombre} rechazado{". Se le avisó en su cuenta y por email" if avisar else " sin avisarle"}.')
    elif accion == 'avisar' and srv.avisar_rechazo(e, request.user):
        _aviso(request, 'ok', f'Listo: se le avisa a {nombre} en su cuenta y por email.')
    return _volver(request)
