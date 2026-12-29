"""
Cambio de condicion asociativa (24/12/2026; reglas en condicion.py).

- /asociado/condicion/            el asociado pide el cambio, lo corrige o lo cancela
- /aprobaciones/condicion/        pedidos a revisar y ultimos resueltos (grupo Aprobador: Alejandro y Mariano)
- /aprobaciones/condicion/<pk>/   ficha: bonificar, aprobar o rechazar
"""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render

from apps.requisitos.permisos import hora_de_cordoba, quiere_avisar, solo_aprobador_general, tipos_que_aprueba
from apps.requisitos.servicio import archivo_real
from apps.socio import condicion as srv
from apps.socio.emmac import emmac_actual
from apps.socio.forms import validar_archivo_emmac
from apps.socio.models import CambioCondicion
from apps.socio.situacion import hoy_cordoba


def _importe(texto):
    from apps.tesoreria.views import _importe_escrito
    n = _importe_escrito(texto or '')
    return None if n is None else int(n.to_integral_value())


class PedidoForm(forms.Form):
    tipo = forms.ModelChoiceField(label='Quiero pasar a', queryset=None, empty_label='Elegí la condición nueva',
                                  widget=forms.Select(attrs={'class': 'form-select'}))
    entrenador = forms.ModelChoiceField(label='Mi entrenador en el Kempes', queryset=None, required=False, empty_label='Elegí tu entrenador',
                                        widget=forms.Select(attrs={'class': 'form-select'}))
    despues = forms.BooleanField(label='Todavía no pagué: quiero que la Asociación lo revise antes', required=False,
                                 widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))
    monto = forms.CharField(label='Importe que pagaste', required=False,
                            widget=forms.TextInput(attrs={'class': 'form-control', 'inputmode': 'numeric', 'autocomplete': 'off'}))
    fecha = forms.DateField(label='Fecha del pago', required=False,
                            widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}))
    archivo = forms.FileField(label='Comprobante (foto o PDF, hasta 2 MB)', required=False, validators=[validar_archivo_emmac],
                              widget=forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/jpeg,image/png,image/webp,application/pdf'}))
    comentario = forms.CharField(label='Comentario (opcional)', required=False, max_length=200,
                                 widget=forms.TextInput(attrs={'class': 'form-control'}))

    def __init__(self, *args, persona, opciones, abierto=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.persona, self.abierto = persona, abierto
        self.diferencias = {o['tipo'].pk: o['diferencia'] for o in opciones}
        if abierto:
            self.diferencias[abierto.tipo_nuevo_id] = abierto.a_pagar
        from apps.socio.models import AsociadoTipo
        self.fields['tipo'].queryset = AsociadoTipo.objects.filter(pk__in=self.diferencias).order_by('pk')
        self.fields['entrenador'].queryset = srv.entrenadores()

    def clean(self):
        d = super().clean()
        tipo = d.get('tipo')
        self.pago = None
        if not tipo:
            return d
        if tipo.acceso_kempes and not d.get('entrenador'):
            self.add_error('entrenador', 'Elegí tu entrenador.')
        a_pagar = self.diferencias.get(tipo.pk, 0)
        previo = self.abierto.pago if self.abierto else None
        if a_pagar and not (d.get('despues') and not previo):
            monto = _importe(d.get('monto'))
            if not monto or monto < 0:
                self.add_error('monto', 'Escribí el importe que pagaste, por ejemplo 116.875.')
            if not d.get('fecha'):
                self.add_error('fecha', 'Poné la fecha del pago.')
            elif d['fecha'] > hoy_cordoba():
                self.add_error('fecha', 'La fecha del pago no puede ser futura.')
            if d.get('archivo'):
                repetido = srv.comprobante_repetido(self.persona, d['archivo'], previo.pk if previo else None)
                if repetido and not (d.get('comentario') or '').strip():
                    self.add_error('archivo', f'Ese comprobante ya lo cargaste: {repetido}. Si con una sola transferencia pagaste dos cosas, '
                                              'contalo en Comentario y volvé a enviarlo.')
            elif not previo and 'archivo' not in self.errors:
                self.add_error('archivo', 'Adjuntá el comprobante.')
            if not self.errors:
                self.pago = {'monto': monto, 'fecha': d['fecha'], 'archivo': d.get('archivo')}
        return d


@hora_de_cordoba
@login_required
def pedir(request):
    persona = request.user
    carnet = srv.carnet_a_cambiar(persona)
    abierto = (CambioCondicion.objects.filter(persona=persona, estado__in=CambioCondicion.ABIERTOS)
               .select_related('tipo_nuevo', 'tipo_anterior', 'pago', 'entrenador').first())
    contexto = {'carnet': carnet, 'abierto': abierto, 'anteriores': persona.cambios_condicion.filter(estado=CambioCondicion.APROBADO)[:5]}
    if not carnet:
        return render(request, 'socio/cambiar_condicion.html', contexto)
    if request.method == 'POST' and request.POST.get('accion') == 'cancelar' and abierto:
        try:
            srv.cancelar(abierto)
            messages.success(request, 'Cancelaste el pedido. Tu condición sigue igual.')
        except srv.NoSePuede as e:
            messages.error(request, str(e))
        return redirect('cambiar_condicion')
    opciones = srv.opciones(carnet)
    inicial = {'entrenador': carnet.entrenador_id if carnet.entrenador_id != srv.SIN_ENTRENADOR else None}
    if abierto:
        inicial = {'tipo': abierto.tipo_nuevo_id, 'entrenador': abierto.entrenador_id or inicial['entrenador'], 'comentario': abierto.comentario}
        if abierto.pago:
            inicial.update(monto=f'{abierto.pago.montoAbonado or 0:,}'.replace(',', '.'), fecha=abierto.pago.fechaPago)
    form = PedidoForm(request.POST or None, request.FILES or None, persona=persona, opciones=opciones, abierto=abierto, initial=inicial)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        try:
            srv.pedir(persona, d['tipo'], d['entrenador'], ' '.join(d['comentario'].split()), form.pago)
        except srv.NoSePuede as e:
            form.add_error(None, str(e))
        else:
            messages.success(request, 'Listo: recibimos tu pedido. Te avisamos cuando la Asociación lo revise.')
            return redirect('cambiar_condicion')
    kempes = {t.pk: t.acceso_kempes for t in form.fields['tipo'].queryset}
    contexto.update(form=form, emmac_ok=srv.emmac_sirve(persona),
                    datos={str(pk): {'pagar': n, 'kempes': kempes[pk]} for pk, n in form.diferencias.items() if pk in kempes},
                    editar=not abierto or abierto.estado == CambioCondicion.RECHAZADO or abierto.falta_pagar > 0 or request.method == 'POST')
    return render(request, 'socio/cambiar_condicion.html', contexto)


@hora_de_cordoba
@login_required
@solo_aprobador_general
def lista(request):
    from apps.requisitos.views import _pestanias
    qs = CambioCondicion.objects.select_related('persona', 'tipo_anterior', 'tipo_nuevo', 'pago', 'resuelto_por')
    anio = hoy_cordoba().year
    return render(request, 'requisitos/condiciones.html', {
        'pendientes': qs.filter(estado=CambioCondicion.PENDIENTE).order_by('creado'),
        'esperando': qs.filter(estado=CambioCondicion.RECHAZADO).order_by('-resuelto_en'),
        'resueltos': qs.filter(estado=CambioCondicion.APROBADO).order_by('-resuelto_en')[:30], 'anio': anio,
        'bonificado': CambioCondicion.objects.filter(estado=CambioCondicion.APROBADO, resuelto_en__year=anio).aggregate(s=Sum('bonificacion'))['s'] or 0,
        **_pestanias('condiciones', tipos_que_aprueba(request.user))})


@hora_de_cordoba
@login_required
@solo_aprobador_general
def revisar(request, pk):
    from apps.tesoreria.views import puede_cargar
    c = get_object_or_404(CambioCondicion.objects.select_related('persona', 'asociado__tipoAsociado', 'tipo_anterior', 'tipo_nuevo', 'pago', 'entrenador'), pk=pk)
    if request.method == 'POST':
        accion, motivo = request.POST.get('accion'), ' '.join((request.POST.get('bonificacion_motivo') or '').split())
        texto = (request.POST.get('bonificacion') or '').strip()
        monto = _importe(texto) if texto else 0
        try:
            if accion in ('aprobar', 'bonificar') and (monto is None or monto < 0):
                raise srv.NoSePuede('Escribí la bonificación en números, por ejemplo 50.000.')
            if accion == 'aprobar':
                srv.aprobar(pk, request.user, monto, motivo)
                messages.success(request, f'{c.persona.last_name}, {c.persona.first_name} pasó a "{c.tipo_nuevo}". Se le avisó.')
                return redirect('aprobaciones_condiciones')
            if accion == 'rechazar':
                srv.rechazar(pk, request.user, ' '.join((request.POST.get('motivo') or '').split()), avisar=quiere_avisar(request.POST))
                messages.success(request, 'Rechazado. Se le avisa en su cuenta y por email.' if quiere_avisar(request.POST) else 'Rechazado sin avisarle.')
                return redirect('aprobaciones_condiciones')
            if accion == 'avisar':
                if srv.avisar_rechazo(pk):
                    messages.success(request, 'Listo: se le avisa en su cuenta y por email.')
                return redirect('aprobaciones_condiciones')
            if accion == 'bonificar':
                c = srv.bonificar(pk, monto, motivo)
                messages.success(request, f'Bonificación guardada: tiene que pagar {srv.pesos(c.a_pagar)}.')
        except srv.NoSePuede as e:
            messages.error(request, str(e))
        return redirect('aprobaciones_condicion', pk)
    archivo = archivo_real(c.pago.comprobPago) if c.pago else None
    return render(request, 'requisitos/condicion.html', {
        'c': c, 'p': c.persona, 'faltan': srv.problemas(c) if c.estado == CambioCondicion.PENDIENTE else [], 'emmac': emmac_actual(c.persona),
        'archivo': {'url': archivo.url, 'pdf': archivo.name.lower().endswith('.pdf')} if archivo else None,
        'clave_pago': f's{c.pago_id}', 'unidas': c.pago.pagos_aplicados.select_related('movimiento__cuenta') if c.pago else [], 'puede_unir': puede_cargar(request.user)})
