"""Pantallas de Tesorería: tablero, movimientos, carga, transferencias y rendición de cajas."""
import re
from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.db.models.functions import Abs, TruncMonth
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import ejercicio as ej
from .forms import AsignarForm, FiltroForm, ImportarForm, MovimientoForm, TransferenciaForm
from .models import Cuenta, Movimiento, SincronizacionMP, Transferencia
from .templatetags.tesoreria_tags import pesos

GRUPO_CARGA, GRUPO_LECTURA = 'Tesorería', 'Tesorería lectura'


def puede_ver(user):
    return user.is_authenticated and (user.is_staff or user.groups.filter(name__in=[GRUPO_CARGA, GRUPO_LECTURA]).exists())


def puede_cargar(user):
    return user.is_authenticated and (user.is_staff or user.groups.filter(name=GRUPO_CARGA).exists())


def _exigir(test):
    def deco(vista):
        @login_required
        def envuelta(request, *a, **k):
            if not test(request.user):
                raise PermissionDenied
            return vista(request, *a, **k)
        envuelta.__name__ = vista.__name__
        return envuelta
    return deco


solo_ver, solo_cargar = _exigir(puede_ver), _exigir(puede_cargar)


def _contexto(request, **extra):
    extra.update(puede_cargar=puede_cargar(request.user))
    return extra


@solo_ver
def tablero(request):
    saldos = {r['cuenta']: r for r in Movimiento.objects.order_by().values('cuenta').annotate(saldo=Sum('importe'))}
    cuentas = []
    for c in Cuenta.objects.filter(activa=True):
        s = saldos.get(c.pk, {})
        ultima = c.movimientos.order_by('-fecha').values_list('fecha', flat=True).first()
        cuentas.append({'cuenta': c, 'saldo': s.get('saldo') or Decimal('0'), 'ultima': ultima})
    total = sum(x['saldo'] for x in cuentas)
    bancos = [x for x in cuentas if not x['cuenta'].es_caja]
    # las cajas cerradas (saldo menor a $1, restos de redondeo) no se muestran
    cajas = [x for x in cuentas if x['cuenta'].es_caja and (abs(x['saldo']) >= 1 or x['cuenta'].nombre == 'Caja Alejandro')]
    avisos = [f"{x['cuenta']} tiene saldo negativo ({pesos(x['saldo'])}): faltan cargar entregas de dinero a esa caja."
              for x in cajas if x['saldo'] <= -1]
    ultimos = Movimiento.objects.select_related('cuenta', 'categoria', 'unidad')[:12]
    return render(request, 'tesoreria/tablero.html', _contexto(
        request, seccion='tablero', bancos=bancos, cajas=cajas, total=total, avisos=avisos, ultimos=ultimos, hoy=date.today(),
        mp=_estado_mp(saldos), a_revisar=Movimiento.objects.filter(revisar=True).count()))


def _estado_mp(saldos):
    """Lo que muestra el Tablero sobre Mercado Pago: ultima actualizacion, pedido en curso y control de saldo."""
    from django.utils import timezone
    from . import mercadopago as mp
    if not mp.configurado():
        return None
    pendiente = SincronizacionMP.objects.filter(estado=SincronizacionMP.PEDIDO).first()
    if pendiente and timezone.now() - pendiente.pedido_en > timedelta(seconds=45):
        try:   # si Mercado Pago ya lo tiene listo, se importa al abrir el Tablero
            mp.sincronizar()
            pendiente = SincronizacionMP.objects.filter(estado=SincronizacionMP.PEDIDO).first()
        except Exception:
            pass
    ultima = SincronizacionMP.objects.filter(estado=SincronizacionMP.IMPORTADO).order_by('-importado_en').first()
    cuenta = Cuenta.objects.filter(nombre=mp.CUENTA).first()
    error = SincronizacionMP.objects.filter(estado=SincronizacionMP.ERROR).order_by('-pedido_en').first()
    if error and ultima and error.pedido_en < ultima.importado_en:
        error = None           # un error viejo que ya se resolvio
    datos = {'pendiente': pendiente, 'ultima': ultima, 'error': error}
    if ultima and ultima.saldo_mp is not None and cuenta:
        datos['saldo_mp'] = ultima.saldo_mp
        datos['saldo_portal'] = cuenta.saldo(hasta=ultima.saldo_mp_fecha.date())
        datos['diferencia'] = datos['saldo_portal'] - ultima.saldo_mp
    return datos


@solo_cargar
def mp_actualizar(request):
    from . import mercadopago as mp
    if request.method == 'POST':
        try:
            importadas, nuevo = mp.sincronizar(pedir_nuevo=True, usuario=request.user)
            for s in importadas:
                messages.success(request, f'Mercado Pago: {s.detalle}.')
            if nuevo:
                messages.info(request, 'Le pedimos los últimos movimientos a Mercado Pago. Tarda unos minutos: '
                                       'volvé a abrir el Tablero en un rato y van a aparecer.')
            elif not importadas:
                messages.info(request, 'Ya hay un pedido a Mercado Pago en curso. Volvé a abrir el Tablero en unos minutos.')
        except mp.ErrorMP as e:
            messages.error(request, str(e))
    return redirect('tesoreria_tablero')


@solo_cargar
def convertir_en_entrega(request, pk):
    """Un retiro de Mercado Pago o del banco que en realidad fue dinero entregado a una caja ("a rendir")."""
    m = get_object_or_404(Movimiento, pk=pk, transferencia__isnull=True)
    if request.method == 'POST':
        destino = get_object_or_404(Cuenta, pk=request.POST.get('destino'))
        try:
            t = Transferencia.desde_movimiento(m, destino, usuario=request.user, concepto=request.POST.get('concepto', ''))
            messages.success(request, f'Listo: {pesos(t.importe)} quedaron como entrega de {t.origen} a {t.destino}.')
            return _despues(request, destino)
        except ValueError as e:
            messages.error(request, str(e))
    return redirect('tesoreria_movimiento_editar', pk)


def _a_movimientos(request, volver=None):
    """A la lista, con los filtros que tenia (viajan en `volver`)."""
    q = volver if volver is not None else request.POST.get('volver') or request.GET.get('volver') or ''
    return redirect(reverse('tesoreria_movimientos') + ('?' + q if q else ''))


def _despues(request, cuenta):
    """Despues de guardar: a la lista filtrada si se vino de ahi; si no, un gasto de una caja vuelve a su caja."""
    if cuenta.es_caja and not (request.POST.get('volver') or request.GET.get('volver')):
        return redirect('tesoreria_caja', cuenta.pk)
    return _a_movimientos(request)


def _importe_escrito(texto):
    """"155000", "$ 155.000" o "155.000,50" -> Decimal; None si no es un importe."""
    t = texto.replace('$', '').replace(' ', '')
    if not re.fullmatch(r'(\d{1,3}(\.\d{3})+|\d{1,10})(,\d{1,2})?', t):
        return None
    return Decimal(t.replace('.', '').replace(',', '.'))


def _filtrar(request):
    datos = request.GET.copy()
    # por defecto, el ejercicio contable actual; las fechas a mano mandan sobre el ejercicio
    if datos.get('desde') or datos.get('hasta'):
        datos['ejercicio'] = 'todos'
    elif not datos.get('ejercicio'):
        datos['ejercicio'] = str(ej.anio_de(date.today()))
    form = FiltroForm(datos)
    qs = Movimiento.objects.select_related('cuenta', 'categoria', 'gestion', 'unidad', 'proveedor')
    if form.is_valid():
        d = form.cleaned_data
        if d.get('ejercicio') not in ('', 'todos'):
            desde, hasta = ej.rango(int(d['ejercicio']))
            qs = qs.filter(fecha__range=(desde, hasta))
        if d.get('cuenta'):
            qs = qs.filter(cuenta=d['cuenta'])
        if d.get('desde'):
            qs = qs.filter(fecha__gte=d['desde'])
        if d.get('hasta'):
            qs = qs.filter(fecha__lte=d['hasta'])
        if d.get('categoria'):
            qs = qs.filter(categoria=d['categoria'])
        if d.get('gestion'):
            qs = qs.filter(gestion=d['gestion'])
        if d.get('unidad'):
            qs = qs.filter(unidad=d['unidad'])
        if d.get('revisar'):
            qs = qs.filter(revisar=True)
        if d.get('tipo') == 'ingresos':
            qs = qs.filter(importe__gt=0)
        elif d.get('tipo') == 'egresos':
            qs = qs.filter(importe__lt=0)
        # mayor / menor que: se compara el monto, sea ingreso o egreso
        if d.get('importe_min'):
            qs = qs.filter(Q(importe__gte=d['importe_min']) | Q(importe__lte=-d['importe_min']))
        if d.get('importe_max') is not None:
            qs = qs.filter(importe__range=(-d['importe_max'], d['importe_max']))
        if d.get('comprobante') == 'si':
            qs = qs.exclude(archivo='').exclude(archivo__isnull=True)
        elif d.get('comprobante') == 'no':
            qs = qs.filter(Q(archivo='') | Q(archivo__isnull=True))
        if d.get('orden'):
            qs = qs.annotate(monto=Abs('importe')).order_by(*{'fecha': ('fecha', 'id'), 'importe': ('monto', '-fecha', 'id'),
                                                              '-importe': ('-monto', '-fecha', 'id')}[d['orden']])
        if d.get('texto'):
            t = d['texto']
            importe = _importe_escrito(t)
            qs = qs.filter((Q(importe__in=(importe, -importe)) if importe else Q(pk__in=[])) | Q(concepto__icontains=t) | Q(detalle_banco__icontains=t) | Q(referencia__icontains=t)
                           | Q(proveedor__nombre__icontains=t) | Q(comprobante_numero__icontains=t)
                           | Q(observaciones__icontains=t))
    return form, qs


def _ejercicio_nombre(anio):
    return ej.nombre(int(anio)) if str(anio).isdigit() else ''


@solo_ver
def movimientos(request):
    form, qs = _filtrar(request)
    if request.GET.get('exportar') == 'xlsx':
        return _exportar(qs)
    totales = qs.aggregate(ingresos=Sum('importe', filter=Q(importe__gt=0)), egresos=Sum('importe', filter=Q(importe__lt=0)),
                           saldo=Sum('importe'), n=Count('id'))
    pagina = Paginator(qs.prefetch_related('aplicaciones__inscripcion__persona', 'aplicaciones__cuota__personaAsociada'), 100
                       ).get_page(request.GET.get('pagina'))
    params = request.GET.copy()
    params.pop('pagina', None)
    actual = str(ej.anio_de(date.today()))
    return render(request, 'tesoreria/movimientos.html', _contexto(
        request, seccion='movimientos', form=form, pagina=pagina, totales=totales, params=params.urlencode(),
        filtrado=any(v for k, v in params.items() if k != 'orden' and (k, v) != ('ejercicio', actual)), ejercicio_actual=actual, ejercicio_nombre=_ejercicio_nombre(form['ejercicio'].value()),
        asignar=AsignarForm() if puede_cargar(request.user) else None))


@solo_cargar
def asignar(request):
    """Categoria, gestion y unidad para varios movimientos tildados en la lista; quedan revisados."""
    destino = _a_movimientos(request)
    if request.method != 'POST':
        return destino
    form = AsignarForm(request.POST)
    ids = [int(x) for x in request.POST.getlist('mov') if x.isdigit()]
    if not ids or not form.is_valid():
        messages.error(request, 'Tildá al menos un movimiento.')
        return destino
    cambios = {k: v for k, v in form.cleaned_data.items() if v}
    n = Movimiento.objects.filter(pk__in=ids, transferencia__isnull=True).update(revisar=False, **cambios)
    messages.success(request, f'Listo: {n} movimiento{"s" if n != 1 else ""} '
                              + ('actualizado' + ('s' if n != 1 else '') if cambios else 'marcado' + ('s' if n != 1 else '') + ' como revisado' + ('s' if n != 1 else '')) + '.')
    return destino


def _exportar(qs):
    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Movimientos'
    hoja.append(['Fecha', 'Cuenta', 'Ingreso', 'Egreso', 'Categoría contable', 'Gestión', 'Unidad / evento', 'Concepto',
                 'Detalle banco', 'Proveedor', 'Comprobante', 'Nº', 'Referencia', 'Observaciones'])
    for celda in hoja[1]:
        celda.font = Font(bold=True)
    for m in qs.iterator(chunk_size=2000):
        hoja.append([m.fecha, str(m.cuenta), m.ingreso and float(m.ingreso), m.egreso and float(m.egreso),
                     str(m.categoria or ''), str(m.gestion or ''), str(m.unidad or ''), m.concepto, m.detalle_banco,
                     str(m.proveedor or ''), m.get_comprobante_tipo_display(), m.comprobante_numero, m.referencia,
                     m.observaciones])
    for celda in hoja['A'][1:]:
        celda.number_format = 'DD/MM/YYYY'
    for col in 'CD':
        for celda in hoja[col][1:]:
            celda.number_format = '#,##0.00'
    hoja.freeze_panes = 'A2'
    hoja.auto_filter.ref = hoja.dimensions
    r = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r['Content-Disposition'] = f'attachment; filename="movimientos-{date.today():%Y-%m-%d}.xlsx"'
    libro.save(r)
    return r


@solo_cargar
def movimiento_form(request, pk=None):
    m = get_object_or_404(Movimiento, pk=pk) if pk else None
    if m and m.transferencia_id:
        messages.info(request, 'Es parte de una transferencia: se corrige anulándola y cargándola de nuevo.')
        return _despues(request, m.cuenta)
    if request.method == 'POST':
        form = MovimientoForm(request.POST, request.FILES, instance=m)
        if form.is_valid():
            nuevo = form.save(commit=False)
            nuevo.revisar = False          # lo vio una persona
            if not m:
                nuevo.creado_por = request.user
                nuevo.origen = Movimiento.ORIGEN_MANUAL
            nuevo.save()
            messages.success(request, 'Movimiento guardado.')
            if request.POST.get('otro'):
                return redirect('tesoreria_movimiento_nuevo')
            return _despues(request, nuevo.cuenta)
    else:
        inicial = {}
        if not m:
            inicial = {'fecha': date.today(), 'tipo': 'egreso',
                       'cuenta': Cuenta.objects.filter(nombre='Caja Alejandro').first()}
            if request.GET.get('cuenta'):
                inicial['cuenta'] = Cuenta.objects.filter(pk=request.GET['cuenta']).first()
        form = MovimientoForm(instance=m, initial=inicial)
    cajas = Cuenta.objects.filter(activa=True, tipo=Cuenta.CAJA) if m and m.importe < 0 else None
    return render(request, 'tesoreria/movimiento_form.html', _contexto(request, form=form, mov=m, cajas=cajas, volver=request.GET.get('volver', ''),
                                                                       seccion='editar' if m else 'nuevo'))


@solo_cargar
def movimiento_borrar(request, pk):
    m = get_object_or_404(Movimiento, pk=pk, transferencia__isnull=True)
    if request.method == 'POST':
        cuenta = m.cuenta
        m.delete()
        messages.success(request, 'Movimiento borrado.')
        return _despues(request, cuenta)
    return redirect('tesoreria_movimiento_editar', pk)


@solo_cargar
def transferencia_form(request):
    if request.method == 'POST':
        form = TransferenciaForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            t = Transferencia.registrar(fecha=d['fecha'], origen=d['origen'], destino=d['destino'], importe=d['importe'],
                                        concepto=d['concepto'], referencia=d['referencia'], usuario=request.user)
            messages.success(request, f'Listo: salieron {pesos(t.importe)} de {t.origen} y entraron a {t.destino}.')
            return redirect('tesoreria_caja', t.destino_id) if t.destino.es_caja else redirect('tesoreria_tablero')
    else:
        form = TransferenciaForm(initial={
            'fecha': date.today(), 'origen': Cuenta.objects.filter(nombre='Mercado Pago').first(),
            'destino': Cuenta.objects.filter(pk=request.GET.get('destino')).first()
            or Cuenta.objects.filter(nombre='Caja Alejandro').first()})
    return render(request, 'tesoreria/transferencia_form.html', _contexto(request, form=form, seccion='transferencia'))


@solo_cargar
def transferencia_anular(request, pk):
    t = get_object_or_404(Transferencia, pk=pk)
    if request.method == 'POST':
        destino, origen, importe = t.destino, t.origen, t.importe
        if t.anular():
            messages.success(request, f'Deshecho: {pesos(importe)} salieron de {destino} y el movimiento de {origen} quedó como estaba, a revisar.')
        else:
            messages.success(request, 'Transferencia anulada (se borraron sus dos movimientos).')
        if 'volver' in request.POST:
            return _a_movimientos(request, request.POST['volver'])
        return redirect('tesoreria_caja', destino.pk) if destino.es_caja else redirect('tesoreria_tablero')
    return redirect('tesoreria_tablero')


@solo_ver
def caja(request, pk):
    """Rendición de una caja de efectivo: lo entregado, lo rendido y lo que queda, mes a mes."""
    cuenta = get_object_or_404(Cuenta, pk=pk)
    movs = cuenta.movimientos.all()
    entregas = movs.filter(importe__gt=0)
    gastos = movs.filter(importe__lt=0)
    meses = list(movs.annotate(mes=TruncMonth('fecha')).values('mes')
                 .annotate(entregado=Sum('importe', filter=Q(importe__gt=0)),
                           rendido=Sum('importe', filter=Q(importe__lt=0)))
                 .order_by('mes'))
    acumulado = Decimal('0')
    for m in meses:
        m['entregado'] = m['entregado'] or Decimal('0')
        m['rendido'] = -(m['rendido'] or Decimal('0'))
        acumulado += m['entregado'] - m['rendido']
        m['saldo'] = acumulado
    meses.reverse()
    pagina = Paginator(movs.select_related('categoria', 'gestion', 'unidad', 'proveedor', 'transferencia__origen'), 50
                       ).get_page(request.GET.get('pagina'))
    return render(request, 'tesoreria/caja.html', _contexto(
        request, seccion='caja', params='', cuenta=cuenta, saldo=cuenta.saldo(), entregado=entregas.aggregate(s=Sum('importe'))['s'] or 0,
        rendido=-(gastos.aggregate(s=Sum('importe'))['s'] or 0), meses=meses[:18], pagina=pagina))


@login_required
def importar_planilla(request):
    if not request.user.is_staff:
        raise PermissionDenied
    resumen = None
    if request.method == 'POST':
        form = ImportarForm(request.POST, request.FILES)
        if form.is_valid():
            from .importacion import importar
            try:
                resumen = importar(form.cleaned_data['archivo'], log=lambda *_: None)
                messages.success(request, 'Planilla importada.')
            except Exception as e:   # archivo equivocado, hoja faltante, etc.
                messages.error(request, f'No se pudo importar: {e}')
    else:
        form = ImportarForm()
    return render(request, 'tesoreria/importar.html', _contexto(request, form=form, resumen=resumen, seccion='importar'))
