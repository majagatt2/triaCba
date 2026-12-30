"""
Generador de stickers con QR (etapa 3 del QR, 30/12/2026). Solo el staff.

- /inscripcion/acreditacion/stickers/             formulario (rango y colores) y tandas anteriores
- /inscripcion/acreditacion/stickers/<id>/pdf/    descarga el PDF del pliego. Se arma una sola vez (al generar la
  tanda) y queda en PRIVADO_ROOT/stickers/, fuera de /media/ porque lleva el codigo secreto.
"""
import re
from pathlib import Path

from django import forms
from django.contrib.admin.views.decorators import staff_member_required
from django.http import FileResponse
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


def archivo_pdf(imp):
    """Ruta del PDF de la tanda; lo arma si todavia no existe (tandas anteriores a este cambio)."""
    ruta = Path(settings.PRIVADO_ROOT) / 'stickers' / f'stickers_{imp.desde}-{imp.hasta}_{imp.juego}.pdf'
    if not ruta.exists():
        ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = ruta.with_suffix('.tmp')
        temporal.write_bytes(stickers.pdf(imp.desde, imp.hasta, imp.juego, imp.color_fondo, imp.color_letras,
                                          settings.SITIO_URL))
        temporal.replace(ruta)
    return ruta


@staff_member_required
def stickers_inicio(request):
    if request.method == 'POST':
        form = ImpresionForm(request.POST)
        if form.is_valid():
            imp = form.save(commit=False)
            imp.creada_por = request.user
            imp.save()
            archivo_pdf(imp)
            return redirect(f'{request.path}?nueva={imp.pk}')
    else:
        form = ImpresionForm()
    return render(request, 'inscripcion/acreditacion/stickers.html', {
        'form': form, 'impresiones': ImpresionStickers.objects.select_related('creada_por')[:30],
        'nueva': request.GET.get('nueva'), 'colores': stickers.COLORES, 'maximo': stickers.MAXIMO,
        'base_acreditacion': base_para(request.user)})


@staff_member_required
def stickers_pdf(request, pk):
    ruta = archivo_pdf(get_object_or_404(ImpresionStickers, pk=pk))
    return FileResponse(open(ruta, 'rb'), as_attachment=True, filename=ruta.name, content_type='application/pdf')
