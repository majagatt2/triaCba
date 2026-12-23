"""
Corregir el monto o la fecha del pago que informo un atleta, con el comprobante al lado (23/12/2026).

Se llega desde la ficha de la persona, Aprobaciones, Conciliar pagos e Inscriptos. Cada correccion queda en InscripcionCambio.
"""
from datetime import timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.inscripcion.correcciones import corregir_pago as corregir
from apps.inscripcion.models import Inscripcion, hoy_cordoba
from apps.requisitos.models import Requisito
from apps.requisitos.permisos import hora_de_cordoba, tipos_que_aprueba
from apps.requisitos.servicio import archivo_real


def puede_corregir_pago(user):
    from apps.tesoreria.views import puede_cargar
    return Requisito.PAGO in tipos_que_aprueba(user) or puede_cargar(user)


class PagoForm(forms.Form):
    monto = forms.CharField(label='Monto que pagó', widget=forms.TextInput(
        attrs={'class': 'form-control', 'inputmode': 'numeric', 'autocomplete': 'off'}))
    fecha = forms.DateField(label='Fecha del pago', widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}))
    motivo = forms.CharField(label='Motivo (opcional)', required=False, max_length=200, widget=forms.TextInput(
        attrs={'class': 'form-control', 'placeholder': 'Ej: cargó mal el número'}))

    def clean_monto(self):
        from apps.tesoreria.views import _importe_escrito
        monto = _importe_escrito(self.cleaned_data['monto'])
        if monto is None or monto > 100_000_000:
            raise forms.ValidationError('Escribí el importe en números, por ejemplo 155.000.')
        return int(monto.to_integral_value())

    def clean_fecha(self):
        fecha = self.cleaned_data['fecha']
        if fecha > hoy_cordoba() + timedelta(days=1):
            raise forms.ValidationError('La fecha del pago no puede ser futura.')
        return fecha


@hora_de_cordoba
@login_required
@user_passes_test(puede_corregir_pago)
def corregir_pago(request, pk):
    from apps.requisitos.views import _datos_pago
    insc = get_object_or_404(Inscripcion.objects.select_related('persona', 'eventoRelacionado'), pk=pk, eventoRelacionado__isnull=False)
    desde_aprobaciones, volver = request.GET.get('a') == 'aprobaciones' and bool(tipos_que_aprueba(request.user)), request.GET.get('volver', '')
    if desde_aprobaciones:
        salida = reverse('aprobaciones_ficha', args=[insc.pk]) + ('?' + volver if volver else '')
    else:
        salida = reverse('lista_inscriptos_admin', args=[insc.eventoRelacionado_id]) if request.user.is_staff else reverse('hoy')
    form = PagoForm(request.POST or None, initial={'monto': f'{insc.montoAbonado:,}'.replace(',', '.'), 'fecha': insc.fechaPago})
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        hecho = corregir(insc, d['monto'], d['fecha'], ' '.join(d['motivo'].split()), request.user)
        if hecho:
            unido = insc.pagos_aplicados.aggregate(s=Sum('importe'))['s'] or Decimal(0)
            aviso = f'{insc.persona.last_name}, {insc.persona.first_name}. {hecho}.'
            if unido > d['monto'] + 100:
                messages.warning(request, aviso + f' Ojo: ya tenía unidos ${unido:,.0f} de la cuenta, más que esto.'.replace(',', '.'))
            else:
                messages.success(request, aviso)
        else:
            messages.info(request, 'No había nada para cambiar.')
        return redirect(salida)
    archivo = archivo_real(insc.comprobPago)
    return render(request, 'requisitos/pago.html', {
        'i': insc, 'p': insc.persona, 'form': form, 'salida': salida, 'desde_aprobaciones': desde_aprobaciones,
        'archivo': {'url': archivo.url, 'pdf': archivo.name.lower().endswith('.pdf')} if archivo else None,
        'pago': _datos_pago(insc, request.user), 'cambios': insc.cambios.select_related('usuario')})
