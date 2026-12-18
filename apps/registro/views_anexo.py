"""Administracion > Para terceros > Anexo Agencia (PDF).

Por entrenador: la lista que arma la regla (apps/socio/anexo.py), con
- incluir/excluir con motivo (queda como AnexoAjuste, con quien y cuando),
- vencimiento del EMMAC editable (queda en el historial del EMMAC),
- "Generar PDF" sobre el formulario oficial F5.
Solo staff: muestra vencimientos de EMMAC (dato de salud).
"""
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.socio import anexo
from apps.socio import emmac as srv_emmac
from apps.socio.models import Emmac, EntrenadoresKempe
from apps.socio.situacion import hoy_cordoba
from apps.usuarios.models import Persona


def _volver(entrenador_id):
    return redirect(f"{reverse('anexo_agencia')}?entrenador={entrenador_id}")


@login_required
def anexo_agencia(request):
    if not request.user.is_staff:
        raise PermissionDenied
    lista_entrenadores = list(anexo.entrenadores())
    try:
        elegido_id = int(request.POST.get('entrenador') or request.GET.get('entrenador') or 0)
    except ValueError:
        elegido_id = 0
    elegido = next((e for e in lista_entrenadores if e.pk == elegido_id), None)

    if request.method == 'POST' and elegido:
        return _accion(request, elegido)

    contexto = {'entrenadores': lista_entrenadores, 'elegido': elegido, 'hoy': hoy_cordoba()}
    if elegido:
        filas = anexo.filas(elegido.pk)
        incluidas = [f for f in filas if f['incluido']]
        if request.GET.get('pdf'):
            pdf = anexo.generar_pdf(elegido, incluidas, nota=request.GET.get('nota', '').strip())
            nombre = f"Anexo Agencia - {elegido.nombre} - {hoy_cordoba():%Y-%m-%d}.pdf"
            respuesta = HttpResponse(pdf, content_type='application/pdf')
            respuesta['Content-Disposition'] = f'inline; filename="{nombre}"'
            return respuesta
        contexto.update({
            'filas': filas, 'incluidas': len(incluidas),
            'hojas': max(1, -(-len(incluidas) // anexo.FILAS_POR_HOJA)),
            'no_cumplen': sum(1 for f in filas if not f['cumple']),
            'ajustadas': sum(1 for f in filas if f['ajuste']),
        })
    return render(request, 'administrador/anexo_agencia.html', contexto)


def _accion(request, entrenador):
    accion = request.POST.get('accion')
    persona = get_object_or_404(Persona, pk=request.POST.get('persona'))
    motivo = (request.POST.get('motivo') or '').strip()

    if accion in ('incluir', 'excluir'):
        if not motivo:
            messages.error(request, f'Para {"incluir" if accion == "incluir" else "excluir"} a {persona} hay que poner el motivo.')
            return _volver(entrenador.pk)
        anexo.ajustar(persona, accion == 'incluir', motivo, request.user)
        messages.success(request, f'{persona}: {"incluido" if accion == "incluir" else "excluido"} ({motivo}).')

    elif accion == 'quitar_ajuste':
        anexo.quitar_ajuste(persona)
        messages.success(request, f'{persona}: vuelve a la regla.')

    elif accion == 'emmac':
        try:
            vence = date.fromisoformat(request.POST.get('vencimiento', ''))
        except ValueError:
            messages.error(request, 'Fecha de vencimiento inválida.')
            return _volver(entrenador.pk)
        if not motivo:
            messages.error(request, f'Para cambiar el vencimiento del EMMAC de {persona} hay que poner el motivo.')
            return _volver(entrenador.pk)
        actual = srv_emmac.emmac_actual(persona)
        if actual:
            cambios = srv_emmac.actualizar(actual, usuario=request.user, motivo=motivo, vencimiento=vence,
                                           fuente_vencimiento=Emmac.FUENTE_MANUAL)
            texto = 'sin cambios' if not cambios else f'vence {vence:%d/%m/%Y}'
        else:
            srv_emmac.registrar(persona, vence, usuario=request.user, origen=Emmac.ORIGEN_ASOCIACION,
                                fuente=Emmac.FUENTE_MANUAL, motivo=motivo)
            texto = f'EMMAC nuevo, vence {vence:%d/%m/%Y}'
        messages.success(request, f'{persona}: {texto}.')
    else:
        messages.error(request, 'Acción desconocida.')
    return _volver(entrenador.pk)
