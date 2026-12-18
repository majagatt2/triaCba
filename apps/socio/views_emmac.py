"""
EMMAC desde el portal (18/12/2026):
- /asociado/emmac/              "Mis certificados medicos (EMMAC)": historial del atleta y "Subir EMMAC nuevo".
- /asociado/emmac/a-verificar/  "EMMAC a verificar" para el staff: verificar, corregir el vencimiento o
                                rechazar con motivo (el atleta ve el motivo y le llega un email).
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.socio import emmac as srv
from apps.socio.forms import EmmacAtletaForm
from apps.socio.models import Emmac


def _es_staff(u):
    return u.is_authenticated and u.is_staff


solo_staff = user_passes_test(_es_staff)


def datos_js(persona):
    """Lo que necesita emmac_vence.js para proponer el vencimiento."""
    nac = getattr(persona, 'fechaNacimiento', None)
    return {'emmac_nacimiento': nac.isoformat() if nac else '',
            'emmac_cumple_desde': srv.EMMAC_CUMPLE_DESDE.isoformat()}


@login_required
def mis_emmac(request):
    persona = request.user
    if request.method == 'POST':
        form = EmmacAtletaForm(request.POST, request.FILES)
        if form.is_valid():
            d = form.cleaned_data
            srv.subir_atleta(persona, d['archivo'], d['emision'], d['vencimiento'])
            messages.success(request, 'Listo: subiste tu EMMAC. La Asociación lo va a verificar.')
            return redirect('mis_emmac')
    else:
        form = EmmacAtletaForm()
    actual = srv.emmac_actual(persona)
    otros = [e for e in persona.emmacs.select_related('verificado_por').order_by('-registrado', '-id')
             if not actual or e.pk != actual.pk]
    rechazado = next((e for e in otros if e.rechazado and (not actual or e.registrado > actual.registrado)), None)
    abrir = request.method == 'POST' or request.GET.get('subir') == '1' or not actual \
        or actual.vigencia != 'vigente' or rechazado is not None
    contexto = {'actual': actual, 'otros': otros, 'rechazado': rechazado, 'form': form, 'abrir_form': abrir,
                **datos_js(persona)}
    return render(request, 'socio/mis_emmac.html', contexto)


def _volver(request, defecto='emmac_a_verificar'):
    volver = request.POST.get('volver') or ''
    if volver and url_has_allowed_host_and_scheme(volver, allowed_hosts={request.get_host()}):
        return redirect(volver)
    return redirect(defecto)


@login_required
@solo_staff
def a_verificar(request):
    pend = list(srv.pendientes())
    revisados = (Emmac.objects.filter(a_verificar=True).exclude(verificado=False, rechazado_en__isnull=True)
                 .select_related('persona', 'verificado_por', 'rechazado_por').order_by('-modificado_en')[:20])
    return render(request, 'socio/emmac_a_verificar.html', {'pendientes': pend, 'revisados': revisados})


def _aviso(request, nivel, texto):
    """En la mesa de acreditacion el aviso va arriba de la pantalla (sin ventana emergente)."""
    if '/acreditacion/' in (request.POST.get('volver') or ''):
        request.session['acreditacion_aviso'] = {'tipo': 'ok' if nivel == 'ok' else 'error', 'texto': texto}
    elif nivel == 'ok':
        messages.success(request, texto)
    else:
        messages.error(request, texto)


@login_required
@solo_staff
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
        srv.verificar(e, request.user, vencimiento=nuevo,
                      motivo='Verificado contra el certificado' + (' (vencimiento corregido)' if nuevo and nuevo != e.vencimiento else ''))
        _aviso(request, 'ok', f'EMMAC de {nombre} verificado.')
    elif accion == 'rechazar':
        motivo = (request.POST.get('motivo') or '').strip()
        if not motivo:
            _aviso(request, 'error', 'Para rechazar hace falta escribir el motivo (lo ve el atleta).')
            return _volver(request)
        srv.rechazar(e, request.user, motivo)
        _aviso(request, 'ok', f'EMMAC de {nombre} rechazado. Se le avisó en su cuenta y por email.')
    return _volver(request)
