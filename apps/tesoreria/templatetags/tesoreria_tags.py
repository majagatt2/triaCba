from decimal import Decimal

from django import template

register = template.Library()


def pesos(valor, decimales=2):
    """1234567.8 -> '$ 1.234.567,80' (formato argentino); negativos con signo menos."""
    if valor in (None, ''):
        return ''
    v = Decimal(valor)
    texto = f'{abs(v):,.{decimales}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f'{"−" if v < 0 else ""}$ {texto}'


register.filter('pesos', pesos)
register.filter('pesos0', lambda v: pesos(v, 0))


@register.filter
def puede_tesoreria(user):
    """{{ request.user|puede_tesoreria }}: True si ve el modulo de Tesoreria (staff o grupos Tesorería)."""
    from apps.tesoreria.views import puede_ver
    return puede_ver(user)
