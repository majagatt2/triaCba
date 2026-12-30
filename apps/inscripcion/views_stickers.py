"""
Generador de stickers con QR (etapa 3 del QR, 30/12/2026). Solo el staff.

- /inscripcion/acreditacion/stickers/             formulario (rango y colores) y tandas anteriores
- /inscripcion/acreditacion/stickers/<id>/pdf/    el PDF del pliego (se vuelve a armar cada vez, igual)
"""
import re

from django import forms
from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.conf import settings

from apps.inscripcion import stickers
from apps.inscripcion.models import ImpresionStickers
from apps.inscripcion.views_acreditacion import base_para

RE_COLOR = re.compile(r'^#[0-9A-Fa-f]{6}$')


class ImpresionForm(forms.ModelForm):
    class Meta:
        model = ImpresionStickers
        fields = ['desde', 'hasta', 'uso', 'color_fondo', 'color_letras']
        widgets = {'color_fondo': forms.TextInput(attrs={'type': 'color', 'list': 'colores'}),
                   'color_letras': forms.TextInput(attrs={'type': 'color', 'list': 'colores'})}

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get('desde'), datos.get('hasta')
        if desde is not None and hasta is not None:
            if hasta < desde:
                self.add_error('hasta', 'Tiene que ser mayor o igual que "Desde".')
            elif hasta - desde + 1 > stickers.MAXIMO:
                self.add_error('hasta', f'Hasta {stickers.MAXIMO} números por tanda: hacé varias.')
        for campo in ('color_fondo', 'color_letras'):
            if datos.get(campo) and not RE_COLOR.match(datos[campo]):
                self.add_error(campo, 'Color inválido.')
        if datos.get('color_fondo') and datos.get('color_fondo', '').lower() == datos.get('color_letras', '').lower():
            self.add_error('color_letras', 'Es igual al fondo: no se leería.')
        return datos


@staff_member_required
def stickers_inicio(request):
    if request.method == 'POST':
        form = ImpresionForm(request.POST)
        if form.is_valid():
            imp = form.save(commit=False)
            imp.creada_por = request.user
            imp.save()
            return redirect(f'{request.path}?nueva={imp.pk}')
    else:
        form = ImpresionForm()
    return render(request, 'inscripcion/acreditacion/stickers.html', {
        'form': form, 'impresiones': ImpresionStickers.objects.select_related('creada_por')[:30],
        'nueva': request.GET.get('nueva'), 'colores': stickers.COLORES, 'maximo': stickers.MAXIMO,
        'base_acreditacion': base_para(request.user)})


@staff_member_required
def stickers_pdf(request, pk):
    imp = get_object_or_404(ImpresionStickers, pk=pk)
    contenido = stickers.pdf(imp.desde, imp.hasta, imp.juego, imp.color_fondo, imp.color_letras, settings.SITIO_URL)
    r = HttpResponse(contenido, content_type='application/pdf')
    r['Content-Disposition'] = f'inline; filename="stickers_{imp.desde}-{imp.hasta}_{imp.juego}.pdf"'
    return r
