"""
Administracion > Asociados a vencer: socios cuyo año asociativo vence en un mes elegido,
para ofrecerles la renovacion. Muestra quienes ya renovaron y si les llego el recordatorio.
"""
from calendar import monthrange
from datetime import date

from django.contrib.auth.mixins import UserPassesTestMixin
from django.views.generic import TemplateView

from apps.socio.models import Asociado
from apps.socio.situacion import hoy_cordoba

MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre',
         'octubre', 'noviembre', 'diciembre']


def _mes_de(texto, hoy):
    try:
        anio, mes = (int(x) for x in (texto or '').split('-'))
        return date(anio, mes, 1)
    except (ValueError, TypeError):
        return hoy.replace(day=1)


def _sumar_meses(d, n):
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def vencimientos_del_mes(primero):
    """Un renglon por persona cuyo periodo vence en el mes (el periodo mas nuevo que vence ese mes)."""
    ultimo_dia = date(primero.year, primero.month, monthrange(primero.year, primero.month)[1])
    por_persona = {}
    for a in (Asociado.objects.select_related('persona', 'tipoAsociado', 'entrenador').prefetch_related('persona__emmacs')
              .exclude(persona=None).order_by('id')):
        por_persona.setdefault(a.persona_id, []).append(a)
    filas = []
    for carnets in por_persona.values():
        del_mes = [a for a in carnets if primero <= a.get_vencimiento <= ultimo_dia]
        if not del_mes:
            continue
        a = del_mes[-1]
        posteriores = [x for x in carnets if x.id > a.id]
        filas.append({'asociado': a, 'persona': a.persona, 'vence': a.get_vencimiento,
                      'renovo': posteriores[-1] if posteriores else None})
    filas.sort(key=lambda f: (f['vence'], (f['persona'].last_name or '').lower()))
    return filas


class AsociadosAVencer(UserPassesTestMixin, TemplateView):
    template_name = 'administrador/asociados_a_vencer.html'

    def test_func(self):
        return self.request.user.is_staff

    def get(self, request, *args, **kwargs):
        if request.GET.get('exportar') == 'xlsx':
            from apps.registro.views import _exportar_asociados_xlsx
            primero = _mes_de(request.GET.get('mes'), hoy_cordoba())
            filas = self.filtrar(vencimientos_del_mes(primero), request.GET.get('ver', ''))
            return _exportar_asociados_xlsx(f'vencen-{primero:%Y-%m}', [f['asociado'] for f in filas])
        return super().get(request, *args, **kwargs)

    @staticmethod
    def filtrar(filas, ver):
        if ver == 'pendientes':
            return [f for f in filas if not f['renovo']]
        if ver == 'renovaron':
            return [f for f in filas if f['renovo']]
        return filas

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        hoy = hoy_cordoba()
        primero = _mes_de(self.request.GET.get('mes'), hoy)
        ver = self.request.GET.get('ver', '')
        todas = vencimientos_del_mes(primero)
        meses = [_sumar_meses(hoy.replace(day=1), n) for n in range(-2, 7)]
        if primero not in meses:
            meses = sorted(meses + [primero])
        ctx.update({
            'filas': self.filtrar(todas, ver),
            'ver': ver if ver in ('pendientes', 'renovaron') else '',
            'mes': f'{primero:%Y-%m}',
            'mes_nombre': f'{MESES[primero.month - 1].capitalize()} {primero.year}',
            'mes_anterior': f'{_sumar_meses(primero, -1):%Y-%m}',
            'mes_siguiente': f'{_sumar_meses(primero, 1):%Y-%m}',
            'total': len(todas),
            'renovaron': sum(1 for f in todas if f['renovo']),
            'pendientes': sum(1 for f in todas if not f['renovo']),
            'hoy': hoy,
            'proximos_meses': [{'valor': f'{m:%Y-%m}', 'nombre': f'{MESES[m.month - 1].capitalize()} {m.year}'}
                               for m in meses],
        })
        return ctx
