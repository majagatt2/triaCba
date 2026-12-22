"""Pantallas de Tesorería: subir el extracto del Banco Nación y unir los ingresos con los pagos declarados."""
from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import conciliacion as con
from . import nacion as bna
from .models import Cuenta, ExtractoBanco, Movimiento, PagoAplicado
from .views import _contexto, solo_cargar


class ExtractoForm(forms.Form):
    archivo = forms.FileField(label='Archivo "Últimos movimientos" (.xls)', widget=forms.ClearableFileInput(
        attrs={'class': 'form-control', 'accept': '.xls,.xlsx'}))


@solo_cargar
def nacion(request):
    form = ExtractoForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        f = form.cleaned_data['archivo']
        try:
            e = bna.importar(f, usuario=request.user, nombre=f.name)
        except bna.ErrorExtracto as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f'Listo: {e.nuevos} movimientos nuevos, hasta el {e.hasta:%d/%m/%Y}.')
            return redirect('tesoreria_nacion')
    extractos = list(ExtractoBanco.objects.filter(cuenta__nombre=bna.CUENTA).select_related('subido_por')[:10])
    primero = ExtractoBanco.objects.filter(cuenta__nombre=bna.CUENTA).order_by('id').first()
    return render(request, 'tesoreria/nacion.html', _contexto(
        request, seccion='nacion', form=form, extractos=extractos, ultimo=extractos[0] if extractos else None, primero=primero,
        sin_asignar=len(con.ingresos_sin_asignar())))


@solo_cargar
def conciliar(request):
    if request.method == 'POST':
        n = con.asignar_automaticamente(request.user)
        messages.success(request, f'{n} ingresos unidos con su pago.' if n else 'No quedan ingresos que se puedan unir sin dudas.')
        return redirect('tesoreria_conciliar')
    ver = request.GET.get('ver') if request.GET.get('ver') in ('unidos', 'faltan') else 'ingresos'
    cuenta = request.GET.get('cuenta', '')
    ingresos = con.ingresos_sin_asignar()
    faltan = con.no_encontrados()
    contexto = {'seccion': 'conciliar', 'ver': ver, 'cuenta': cuenta, 'n_ingresos': len(ingresos), 'n_faltan': len(faltan),
                'cuentas': Cuenta.objects.filter(nombre__in=['Mercado Pago', bna.CUENTA]),
                'unidos_total': Movimiento.objects.filter(aplicaciones__isnull=False).distinct().count(), 'hasta': con.datos_hasta()}
    if ver == 'faltan':
        contexto['faltan'] = faltan
    elif ver == 'unidos':
        contexto['pagina'] = Paginator(PagoAplicado.objects.select_related(
            'movimiento__cuenta', 'movimiento__unidad', 'inscripcion__persona', 'inscripcion__eventoRelacionado', 'cuota__personaAsociada'), 50
        ).get_page(request.GET.get('pagina'))
    else:
        if cuenta.isdigit():
            ingresos = [m for m in ingresos if m.cuenta_id == int(cuenta)]
        ingresos.reverse()
        pagina = Paginator(ingresos, 25).get_page(request.GET.get('pagina'))
        pagos = con.pagos_declarados()
        contexto['pagina'] = pagina
        contexto['filas'] = [{'m': m, 'sugerencias': [{'p': p, 'razones': r, 'fuerte': n >= 80} for n, p, r in con.sugerencias(m, pagos)]}
                             for m in pagina]
    params = request.GET.copy()
    params.pop('pagina', None)
    contexto['params'] = params.urlencode()
    return render(request, 'tesoreria/conciliar.html', _contexto(request, **contexto))


def _volver(request, pk=None):
    query = request.POST.get('volver', '')
    return redirect(reverse('tesoreria_conciliar') + ('?' + query if query else ''))


@solo_cargar
def unir(request, pk):
    """Une el ingreso con los pagos tildados (varios, si alguien pago por la familia)."""
    m = get_object_or_404(Movimiento, pk=pk, importe__gt=0, transferencia__isnull=True)
    if request.method == 'POST':
        elegidos = set(request.POST.getlist('pago'))
        hechos = [p for p in con.pagos_declarados() if p.clave in elegidos and con.unir(m, p, request.user)]
        if hechos:
            messages.success(request, 'Unido con ' + ', '.join(f'{p.persona} ({p.que})' for p in hechos) + '.'
                             + (' Falta la unidad del evento o queda plata sin explicar: sigue a revisar.' if m.revisar else ''))
        else:
            messages.error(request, 'Tildá al menos un pago.')
    return _volver(request)


@solo_cargar
def separar(request, pk):
    a = get_object_or_404(PagoAplicado.objects.select_related('movimiento'), pk=pk)
    if request.method == 'POST':
        con.separar(a)
        messages.success(request, 'Separados. El ingreso vuelve a la lista de los que falta unir.')
    return _volver(request)
