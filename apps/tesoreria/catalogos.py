"""Proveedores y Unidades / eventos desde la app: alta con control de repetidos, edición y activar / desactivar.

No se borran: un proveedor o una unidad que ya no se usa se desactiva, así los movimientos viejos no cambian.
"""
import re
import unicodedata
from datetime import timedelta
from difflib import SequenceMatcher

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Max, Q, prefetch_related_objects
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.inscripcion.models import Eventos, hoy_cordoba

from .models import Proveedor, Unidad
from .conciliacion import completar_unidades
from .views import _contexto, solo_cargar

UNIDAD_DEL_SISTEMA = 'Transferencia'          # la usan las entregas a caja: no se renombra ni se desactiva
SIGLAS = {'sa', 'srl', 'sas', 'sh', 'sociedad', 'anonima', 'de', 'del', 'la', 'el', 'los', 'las', 'y'}


def clave(texto):
    """'Gráfica  Sur S.R.L.' -> 'grafica sur srl': sin tildes, mayúsculas, puntos ni espacios de más."""
    t = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', re.sub(r"[.']", '', t)).split())


def _digitos(texto):
    return re.sub(r'\D', '', texto or '')


def _se_parecen(a, b):
    """Para avisar (no bloquea): mismas palabras en otro orden, uno contenido en el otro o un error de tipeo."""
    pa, pb = set(a.split()) - SIGLAS, set(b.split()) - SIGLAS
    if pa and pb and max(len(p) for p in pa & pb or {''}) >= 4 and (pa <= pb or pb <= pa):
        return True
    na, nb = re.findall(r'\d+', a), re.findall(r'\d+', b)
    return na == nb and SequenceMatcher(None, a, b).ratio() >= 0.87      # "Fecha 1" y "Fecha 2" son distintas


class _CatalogoForm(forms.ModelForm):
    """Bloquea el repetido exacto; si hay uno parecido lo muestra y pide confirmar (campo 'igual')."""
    igual = forms.BooleanField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.parecidos = []
        for nombre, campo in self.fields.items():
            if nombre != 'igual':
                campo.widget.attrs['class'] = 'form-select' if isinstance(campo.widget, forms.Select) else 'form-control'

    def _otros(self):
        return self._meta.model.objects.exclude(pk=self.instance.pk)

    def clean_nombre(self):
        nombre = ' '.join(self.cleaned_data['nombre'].split())
        k = clave(nombre)
        if not k:
            raise ValidationError('Escribí un nombre.')
        if self.instance.pk and clave(self.initial.get('nombre')) == k:
            return nombre                              # no cambió: no se controla contra repetidos viejos
        for o in self._otros():
            if clave(o.nombre) == k:
                raise ValidationError(f'Ya existe "{o.nombre}"' + ('.' if o.activa else ', pero está inactivo: activalo en la lista.'))
        self.parecidos = [o for o in self._otros() if _se_parecen(k, clave(o.nombre))][:5]
        return nombre

    def clean(self):
        d = super().clean()
        if self.parecidos and not d.get('igual') and not self.errors:
            raise ValidationError('Hay nombres parecidos. Si es otro, confirmá para guardarlo igual.', code='parecidos')
        return d

    @property
    def pide_confirmar(self):
        return self.has_error('__all__', code='parecidos')


class ProveedorForm(_CatalogoForm):
    class Meta:
        model = Proveedor
        fields = ['nombre', 'cuit', 'rubro', 'contacto', 'telefono', 'email']

    def clean_cuit(self):
        cuit = (self.cleaned_data.get('cuit') or '').strip()
        if not cuit or cuit == self.initial.get('cuit'):
            return cuit
        n = _digitos(cuit)
        if len(n) != 11:
            raise ValidationError('El CUIT tiene 11 números.')
        for o in self._otros().exclude(cuit=''):
            if _digitos(o.cuit) == n:
                raise ValidationError(f'Ese CUIT ya lo tiene "{o.nombre}"' + ('.' if o.activa else ' (inactivo).'))
        return f'{n[:2]}-{n[2:10]}-{n[10]}'


class UnidadForm(_CatalogoForm):
    class Meta:
        model = Unidad
        fields = ['nombre', 'eventos']
        labels = {'eventos': 'Eventos del portal (opcional)'}
        widgets = {'eventos': forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        campo = self.fields['eventos']
        campo.widget.attrs['class'] = 'form-check-input'
        # los recientes y por venir que no tiene otra unidad, mas los de esta
        propios = Q(unidades=self.instance) if self.instance.pk else Q(pk__in=[])
        campo.queryset = (Eventos.objects.filter(Q(fechaEvento__gte=hoy_cordoba() - timedelta(days=400), unidades__isnull=True) | propios)
                          .distinct().order_by('-fechaEvento', 'nombreEvento'))
        campo.label_from_instance = lambda e: f'{e.fechaEvento:%d/%m/%Y} · {e.nombreEvento}'
        campo.error_messages['invalid_choice'] = 'Uno de los eventos ya está en otra unidad.'

    def clean_nombre(self):
        nombre = super().clean_nombre()
        if self.instance.pk and self.initial.get('nombre') == UNIDAD_DEL_SISTEMA and nombre != UNIDAD_DEL_SISTEMA:
            raise ValidationError('Esta unidad la usa el sistema para las entregas a caja: no se puede renombrar.')
        return nombre


CATALOGOS = {
    'proveedores': {'modelo': Proveedor, 'form': ProveedorForm, 'titulo': 'Proveedores', 'uno': 'proveedor',
                    'nuevo': 'Nuevo proveedor'},
    'unidades': {'modelo': Unidad, 'form': UnidadForm, 'titulo': 'Unidades / eventos', 'uno': 'unidad / evento',
                 'nuevo': 'Nueva unidad / evento'},
}


def _catalogo(tipo):
    if tipo not in CATALOGOS:
        raise Http404
    return CATALOGOS[tipo]


@solo_cargar
def catalogo(request, tipo, pk=None):
    """Lista + alta (sin pk) o edición (con pk). El alta rápida de la carga de un gasto pide JSON."""
    c = _catalogo(tipo)
    objeto = get_object_or_404(c['modelo'], pk=pk) if pk else None
    json = request.headers.get('x-requested-with') == 'XMLHttpRequest'
    form = c['form'](request.POST or None, instance=objeto)
    if request.method == 'POST':
        if form.is_valid():
            nuevo = form.save()
            if json:
                return JsonResponse({'ok': True, 'id': nuevo.pk, 'nombre': str(nuevo)})
            n = completar_unidades() if tipo == 'unidades' else 0
            messages.success(request, f'Guardado: {nuevo}.' + (f' {n} ingreso{"s" if n != 1 else ""} de sus inscripciones: clasificado{"s" if n != 1 else ""}.' if n else ''))
            return redirect('tesoreria_catalogo', tipo)
        if json:
            return JsonResponse({'ok': False, 'confirmar': form.pide_confirmar,
                                 'errores': [e for lista in form.errors.values() for e in lista],
                                 'parecidos': [str(p) for p in form.parecidos] if form.pide_confirmar else []})
    lista = list(c['modelo'].objects.annotate(usos=Count('movimientos'), ultimo=Max('movimientos__fecha'))
                 .order_by('-activa', 'nombre'))
    if tipo == 'unidades':
        prefetch_related_objects(lista, 'eventos')
    for o in lista:
        o.del_sistema = tipo == 'unidades' and o.nombre == UNIDAD_DEL_SISTEMA
        o.texto = clave(f"{o.nombre} {getattr(o, 'rubro', '')}") + ' ' + _digitos(getattr(o, 'cuit', ''))
    return render(request, 'tesoreria/catalogo.html', _contexto(
        request, seccion=tipo, tipo=tipo, cat=c, form=form, objeto=objeto, lista=lista,
        activos=sum(o.activa for o in lista), inactivos=sum(not o.activa for o in lista)))


@solo_cargar
def catalogo_activar(request, tipo, pk):
    c = _catalogo(tipo)
    o = get_object_or_404(c['modelo'], pk=pk)
    if request.method == 'POST':
        activa = request.POST.get('activa') == '1'
        if not activa and tipo == 'unidades' and o.nombre == UNIDAD_DEL_SISTEMA:
            messages.error(request, 'Esa unidad la usa el sistema para las entregas a caja: no se puede desactivar.')
        else:
            c['modelo'].objects.filter(pk=o.pk).update(activa=activa)
            messages.success(request, f'{o}: ' + ('activo, ya se ofrece al cargar.' if activa else
                                                  'inactivo. No se ofrece más al cargar; los movimientos que lo usan no cambian.'))
    return redirect(reverse('tesoreria_catalogo', args=[tipo]))
