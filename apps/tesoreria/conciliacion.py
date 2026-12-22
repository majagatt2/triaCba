"""
Une los ingresos del banco y de Mercado Pago con lo que declararon los atletas (22/12/2026).

Se asigna SOLO si no hay dudas: misma persona (por CUIL / DNI o, en Mercado Pago, nombre y apellido), mismo importe y
fecha cercana. Lo demás se ofrece como sugerencia en Tesorería > Conciliar pagos y lo confirma una persona.
Un ingreso puede cubrir varios pagos (una familia) y un pago no se puede unir a mas plata de la que declara.
"""
import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from apps.inscripcion.models import Inscripcion
from apps.socio.models import AsociadoPagos

from .models import Categoria, Cuenta, Gestion, Movimiento, PagoAplicado, Unidad

DIAS_CUIL, DIAS_NOMBRE = 10, 5
DESDE = date(2026, 10, 1)              # desde cuando hay movimientos importados
CERO = Decimal('0')


def _palabras(texto):
    t = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()
    return re.findall(r'[a-z]{2,}', t)


class Pago:
    """Lo que alguien declaro haber pagado: una inscripcion ('i') o una cuota de asociado ('s')."""
    def __init__(self, tipo, obj, aplicado=None):
        self.tipo, self.obj, self.clave = tipo, obj, f'{tipo}{obj.pk}'
        self.persona = obj.persona if tipo == 'i' else obj.personaAsociada
        self.persona_id = obj.persona_id if tipo == 'i' else obj.personaAsociada_id
        self.importe, self.fecha = Decimal(obj.montoAbonado or 0), obj.fechaPago
        self.resta = self.importe - (aplicado or CERO)
        self.apellido = set(_palabras(self.persona.last_name)) if self.persona else set()
        self.nombres = _palabras(self.persona.first_name) if self.persona else []
        self.que = obj.eventoRelacionado.nombreEvento if tipo == 'i' else 'Cuota de asociado'

    def nombre_en(self, palabras):
        return bool(self.apellido and self.nombres and self.apellido <= palabras and self.nombres[0] in palabras)


def pagos_declarados(solo_pendientes=True):
    aplicado = {}
    for a in PagoAplicado.objects.values('inscripcion', 'cuota').annotate(s=Sum('importe')):
        aplicado[f'i{a["inscripcion"]}' if a['inscripcion'] else f's{a["cuota"]}'] = a['s']
    desde = DESDE - timedelta(days=DIAS_CUIL)
    pagos = [Pago('i', i, aplicado.get(f'i{i.pk}')) for i in
             Inscripcion.objects.filter(fechaPago__gte=desde, montoAbonado__gt=0, eventoRelacionado__isnull=False)
             .select_related('persona', 'eventoRelacionado')]
    pagos += [Pago('s', s, aplicado.get(f's{s.pk}')) for s in
              AsociadoPagos.objects.filter(fechaPago__gte=desde, montoAbonado__gt=0, personaAsociada__isnull=False)
              .select_related('personaAsociada')]
    return [p for p in pagos if p.resta > 0] if solo_pendientes else pagos


def ingresos_sin_asignar():
    """Ingresos importados que falta revisar y todavia tienen plata sin unir."""
    movs = (Movimiento.objects.filter(revisar=True, importe__gt=0, transferencia__isnull=True, fecha__gte=DESDE,
                                      origen=Movimiento.ORIGEN_IMPORTADO)
            .select_related('cuenta', 'persona').annotate(unido=Sum('aplicaciones__importe')).order_by('fecha', 'id'))
    movs = list(movs)
    for m in movs:
        m.resta = m.importe - (m.unido or CERO)
    return [m for m in movs if m.resta > 0]


def _misma_persona(m, p, palabras):
    """'cuil', 'nombre' o ''."""
    if m.persona_id:
        return 'cuil' if m.persona_id == p.persona_id else ''
    return 'nombre' if p.nombre_en(palabras) else ''


def _clasificar(m, pago):
    """Categoria, gestion y unidad del ingreso. Queda revisado si esta todo y no sobra plata sin explicar."""
    if pago.tipo == 'i':
        cat, ges, unidad = 'Recaudación', 'Inscripciones', Unidad.objects.filter(evento=pago.obj.eventoRelacionado, activa=True).first()
    else:
        cat, ges, unidad = 'Cuota asociativa', 'Cuota Asociativa', Unidad.objects.filter(nombre__iexact='General').first()
    m.categoria = m.categoria or Categoria.objects.filter(nombre__iexact=cat).first()
    m.gestion = m.gestion or Gestion.objects.filter(nombre__iexact=ges).first()
    m.unidad = m.unidad or unidad
    m.save(update_fields=['categoria', 'gestion', 'unidad'])
    _cerrar(m)


def _cerrar(m):
    unido = m.aplicaciones.aggregate(s=Sum('importe'))['s'] or CERO
    m.revisar = not (unido >= m.importe and m.categoria_id and m.gestion_id and m.unidad_id)
    m.save(update_fields=['revisar'])


def unir(m, pago, usuario=None, automatico=False):
    """Une el ingreso con el pago por lo que alcance. Devuelve la aplicacion, o None si no quedaba nada para unir."""
    unido = m.aplicaciones.aggregate(s=Sum('importe'))['s'] or CERO
    importe = min(m.importe - unido, pago.resta)
    if importe <= 0:
        return None
    a = PagoAplicado.objects.create(movimiento=m, inscripcion=pago.obj if pago.tipo == 'i' else None,
                                    cuota=pago.obj if pago.tipo == 's' else None, importe=importe, automatico=automatico, creado_por=usuario)
    pago.resta -= importe
    _clasificar(m, pago)
    return a


def separar(aplicacion):
    m = aplicacion.movimiento
    aplicacion.delete()
    m.revisar = True
    m.save(update_fields=['revisar'])


@transaction.atomic
def asignar_automaticamente(usuario=None):
    """Une los que no dejan dudas. Devuelve cuantos ingresos unio. Tambien cierra los que esperaban la unidad del evento."""
    for a in (PagoAplicado.objects.filter(movimiento__revisar=True, movimiento__unidad__isnull=True, inscripcion__isnull=False)
              .select_related('movimiento', 'inscripcion__persona', 'inscripcion__eventoRelacionado')):
        _clasificar(a.movimiento, Pago('i', a.inscripcion))
    pagos = pagos_declarados()
    por_importe = {}
    for p in pagos:
        por_importe.setdefault(p.importe, []).append(p)
    unidos = 0
    for m in ingresos_sin_asignar():
        if m.unido:                                 # ya lo empezo a unir una persona
            continue
        palabras = set(_palabras(m.concepto))
        posibles = []
        for p in por_importe.get(m.importe, []):
            if p.resta != p.importe:
                continue
            como, dias = _misma_persona(m, p, palabras), abs((p.fecha - m.fecha).days)
            if (como == 'cuil' and dias <= DIAS_CUIL) or (como == 'nombre' and dias <= DIAS_NOMBRE):
                posibles.append((dias, p))
        posibles.sort(key=lambda x: x[0])
        if not posibles or len({p.persona_id for _, p in posibles}) > 1:
            continue
        if len(posibles) > 1 and posibles[0][0] == posibles[1][0]:      # dos pagos iguales el mismo dia: que lo mire alguien
            continue
        if unir(m, posibles[0][1], usuario, automatico=True):
            unidos += 1
    return unidos


def sugerencias(m, pagos, maximo=5):
    """Los pagos declarados que mas se parecen a este ingreso: [(puntos, pago, razones)]."""
    palabras = set(_palabras(m.concepto)) | (set(_palabras(m.persona.last_name)) if m.persona_id else set())
    salida = []
    for p in pagos:
        dias = abs((p.fecha - m.fecha).days)
        if p.resta <= 0 or dias > 45:
            continue
        puntos, razones = 0, []
        como = _misma_persona(m, p, palabras)
        if como:
            puntos += 50
            razones.append('mismo CUIL' if como == 'cuil' else 'mismo nombre')
        elif p.apellido & palabras:
            puntos += 25
            razones.append('mismo apellido')
        if p.resta == m.resta:
            puntos += 30
            razones.append('mismo importe')
        elif p.resta > m.resta and not como:
            continue
        if dias <= 3:
            puntos += 15
            razones.append('misma fecha' if not dias else f'{dias} día{"s" if dias > 1 else ""} de diferencia')
        elif dias <= 10:
            puntos += 6
            razones.append(f'{dias} días de diferencia')
        if puntos >= 40:
            salida.append((puntos, p, razones))
    salida.sort(key=lambda x: (-x[0], abs((x[1].fecha - m.fecha).days)))
    return salida[:maximo]


def datos_hasta():
    """[(cuenta, ultima fecha con datos)] de las cuentas que se importan."""
    from .models import ExtractoBanco
    salida = []
    mp = Movimiento.objects.filter(cuenta__nombre='Mercado Pago', origen=Movimiento.ORIGEN_IMPORTADO).order_by('-fecha').first()
    if mp:
        salida.append(('Mercado Pago', mp.fecha))
    e = ExtractoBanco.objects.order_by('-hasta').select_related('cuenta').first()
    if e:
        salida.append((str(e.cuenta), e.hasta))
    return salida


def estado_del_pago(inscripcion):
    """Para la ficha de Aprobaciones: donde se encontro el pago, o hasta que dia hay datos."""
    if inscripcion.fechaPago < DESDE or not inscripcion.montoAbonado:
        return None
    unidas = list(inscripcion.pagos_aplicados.select_related('movimiento__cuenta', 'movimiento__persona'))
    return {'unidas': unidas, 'total': sum((a.importe for a in unidas), CERO), 'falta': Decimal(inscripcion.montoAbonado) - sum((a.importe for a in unidas), CERO),
            'hasta': datos_hasta()}


def no_encontrados():
    """Inscripciones a eventos por venir cuyo pago no aparece, aunque ya hay datos de esa fecha en todas las cuentas."""
    from apps.inscripcion.models import hoy_cordoba
    datos = datos_hasta()
    if not datos:
        return []
    limite = min(f for _, f in datos) - timedelta(days=2)
    return sorted((p for p in pagos_declarados() if p.tipo == 'i' and p.obj.eventoRelacionado.fechaEvento >= hoy_cordoba()
                   and DESDE <= p.fecha <= limite), key=lambda p: p.fecha)
