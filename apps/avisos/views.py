from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.avisos import servicio
from apps.avisos.models import Aviso


@login_required
def mis_avisos(request):
    avisos = list(Aviso.objects.filter(persona=request.user).order_by('-creado', '-id')[:100])
    for a in avisos:
        a.icono = servicio.ICONOS.get(a.tipo, servicio.ICONOS[servicio.TIPO_GENERAL])
    contexto = {'avisos': avisos, 'tareas': servicio.tareas_staff(request.user)}
    servicio.marcar_leidos(request.user)      # al verlos en la lista quedan leidos
    return render(request, 'avisos/mis_avisos.html', contexto)


@login_required
def abrir(request, pk):
    aviso = get_object_or_404(Aviso, pk=pk, persona=request.user)
    if not aviso.leido_en:
        aviso.leido_en = timezone.now()
        aviso.save(update_fields=['leido_en'])
    destino = aviso.enlace
    if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
        return redirect(destino)
    return redirect('mis_avisos')


@login_required
@require_POST
def leer_todos(request):
    servicio.marcar_leidos(request.user)
    return redirect(request.POST.get('volver') or 'mis_avisos')


@login_required
def contador(request):
    """Para el numero en el icono de la app: la pagina lo pide al volver a primer plano."""
    r = servicio.resumen(request.user, ultimos=0)
    resp = JsonResponse({'total': r['total']})
    resp['Cache-Control'] = 'no-store'
    return resp
