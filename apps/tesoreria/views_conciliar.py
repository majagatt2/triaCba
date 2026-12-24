"""Pantallas de Tesorería: subir el extracto del Banco Nación o de Bancor y unir los ingresos con los pagos declarados."""
from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import conciliacion as con
from . import nacion as bna
from .models import Cuenta, Movimiento, PagoAplicado
from .views import _contexto, solo_cargar


class ExtractoForm(forms.Form):
    archivo = forms.FileField(label='Archivo del banco (.xls del Nación o .csv de Bancor)', widget=forms.ClearableFileInput(
        attrs={'class': 'form-control', 'accept': '.xls,.xlsx,.csv'}))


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
            messages.success(request, f'{e.cuenta}: {e.nuevos} movimientos nuevos, hasta el {e.hasta:%d/%m/%Y}.')
            return redirect('tesoreria_nacion')
    bancos = []
    for cuenta in Cuenta.objects.filter(nombre__in=[bna.CUENTA, bna.BANCOR]).order_by('orden'):
        extractos = list(cuenta.extractos.select_related('subido_por')[:10])
        bancos.append({'cuenta': cuenta, 'extractos': extractos, 'ultimo': extractos[0] if extractos else None,
                       'primero': cuenta.extractos.order_by('id').first(), 'es_nacion': cuenta.nombre == bna.CUENTA})
    return render(request, 'tesoreria/nacion.html', _contexto(request, seccion='nacion', form=form, bancos=bancos,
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
        libres = con.ingresos_libres()
        contexto['filas'] = [{'p': p, 'ingresos': [{'m': m, 'razones': r, 'fuerte': n >= 80}
                                                   for n, m, r in con.ingresos_parecidos(p, libres)]} for p in faltan]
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


def _buscar(q, texto, importe):
    """Por importe si es un numero ("195.000"); si no, por todas las palabras."""
    numero = q.replace('$', '').replace('.', '').replace(' ', '').split(',')[0]
    if numero.isdigit():
        return numero in texto or abs(importe - int(numero)) <= con.TOLERANCIA
    return all(con._aparece(p, con._texto(texto)) or f' {p}' in con._texto(texto) for p in con._palabras(q))


@solo_cargar
def buscar_ingreso(request, clave):
    """Desde un pago declarado: con que ingreso se une."""
    pago = next((p for p in con.pagos_declarados() if p.clave == clave), None)
    if pago is None:
        messages.info(request, 'Ese pago ya está unido.')
        return redirect('tesoreria_conciliar')
    q, libres, mismos = request.GET.get('q', '').strip(), con.ingresos_libres(), []
    if q:
        filas = [(m, []) for m in libres if _buscar(q, f'{m.concepto} {m.detalle_banco} {m.persona or ""} {m.cuit}', m.resta)]
        filas.sort(key=lambda x: abs((x[0].fecha - pago.fecha).days))
    else:
        filas = [(m, r) for _, m, r in con.ingresos_parecidos(pago, libres, 10)]
        mismos = [(m, []) for m in con.del_mismo_importe(pago.resta, libres, pago.fecha, [m for m, _ in filas])]
    desde = request.GET.get('a') if request.GET.get('a') == 'aprobaciones' and pago.tipo == 'i' else ''
    return render(request, 'tesoreria/unir_buscar.html', _contexto(
        request, seccion='conciliar', pago=pago, q=q, filas=filas[:50], mismos=mismos[:40], a=desde, volver=request.GET.get('volver', '')))


@solo_cargar
def buscar_pago(request, pk):
    """Desde un ingreso (Movimientos): con que pago declarado se une."""
    m = get_object_or_404(Movimiento.objects.select_related('cuenta', 'persona'), pk=pk, importe__gt=0, transferencia__isnull=True)
    unidos = list(m.aplicaciones.select_related('inscripcion__persona', 'inscripcion__eventoRelacionado', 'cuota__personaAsociada'))
    m.resta = m.importe - sum((a.importe for a in unidos), con.CERO)
    q, pagos = request.GET.get('q', '').strip(), con.pagos_declarados() if m.resta > 0 else []
    mismos = []
    if q:
        filas = [(p, []) for p in pagos if _buscar(q, f'{p.persona} {getattr(p.persona, "dni", "")}', p.resta)]
        filas.sort(key=lambda x: abs((x[0].fecha - m.fecha).days))
    else:
        filas = [(p, r) for _, p, r in con.sugerencias(m, pagos, 10)]
        mismos = [(p, []) for p in con.del_mismo_importe(m.resta, pagos, m.fecha, [p for p, _ in filas])]
    return render(request, 'tesoreria/unir_buscar.html', _contexto(
        request, seccion='conciliar', m=m, unidos=unidos, q=q, filas=filas[:50], mismos=mismos[:40], a='movimientos', volver=request.GET.get('volver', '')))


def _volver(request, pk=None):
    query = request.POST.get('volver', '')
    if request.POST.get('a') == 'aprobaciones' and request.POST.get('inscripcion', '').isdigit():
        return redirect(reverse('aprobaciones_ficha', args=[request.POST['inscripcion']]) + ('?' + query if query else ''))
    if request.POST.get('a') == 'movimientos':
        return redirect(reverse('tesoreria_movimientos') + ('?' + query if query else ''))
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
