"""
Une los ingresos del banco y de Mercado Pago con lo que declararon los atletas (22/12/2026).

Se asigna SOLO si no hay dudas: misma persona (por CUIL / DNI o, en Mercado Pago, nombre y apellido), mismo importe (hasta
$ 100 de diferencia) y fecha cercana. Mercado Pago manda las letras con acento como un espacio ("Mart N Nicol S Sparano"). Lo demás se ofrece como sugerencia en Tesorería > Conciliar pagos y lo confirma una persona.
Las transferencias sin nombre se unen por el codigo que figura en el comprobante (ver comprobantes.py).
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

from .comprobantes import coincide
from .models import Categoria, Cuenta, Gestion, LecturaComprobante, Movimiento, PagoAplicado, Unidad

DIAS = {'cuil': 10, 'nombre': 5, 'parecido': 2}       # segun como se reconocio a la persona
DIAS_CUIL = DIAS['cuil']
TOLERANCIA = Decimal('100')            # hay quien transfiere unos pesos de mas o de menos para que lo identifiquen
DESDE = date(2026, 10, 1)              # desde cuando hay movimientos importados
CERO = Decimal('0')


def _palabras(texto):
    return [p for p in _texto(texto).split() if len(p) > 1]


def _texto(texto):
    """Minusculas, sin acentos y con un espacio a cada lado de cada palabra (tambien las letras sueltas)."""
    t = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()
    return ' ' + ' '.join(re.findall(r'[a-z]+', t)) + ' '


def _aparece(palabra, texto):
    """La palabra esta en el texto, entera o con una vocal o una eñe perdida (Martin = "mart n", Nuñez = "nu ez")."""
    if f' {palabra} ' in texto:
        return True
    for i, letra in enumerate(palabra):
        if len(palabra) < 4 or letra not in 'aeioun' or (i == len(palabra) - 1 and letra in 'an'):   # Martina no es Martin
            continue
        if f' {(palabra[:i] + " " + palabra[i + 1:]).strip()} ' in texto:
            return True
    return False


def _sobrenombre(nombre, texto):
    """Nico por Nicolas, Seba por Sebastian. Un nombre completo (Maria, Juan) no es sobrenombre de otro."""
    return any(4 <= len(p) <= len(nombre) - 2 and nombre.startswith(p) and p not in ('maria', 'juan', 'jose', 'luis')
               for p in texto.split())


def _saldado(resta, total):
    return resta <= 0 or (resta < total and resta <= TOLERANCIA)


class Pago:
    """Lo que alguien declaro haber pagado: una inscripcion ('i') o una cuota de asociado ('s')."""
    leido = ''                                    # texto del comprobante, si ya se leyo

    def __init__(self, tipo, obj, aplicado=None):
        self.tipo, self.obj, self.clave = tipo, obj, f'{tipo}{obj.pk}'
        self.persona = obj.persona if tipo == 'i' else obj.personaAsociada
        self.persona_id = obj.persona_id if tipo == 'i' else obj.personaAsociada_id
        self.importe, self.fecha = Decimal(obj.montoAbonado or 0), obj.fechaPago
        self.resta = self.importe - (aplicado or CERO)
        self.apellidos = _palabras(self.persona.last_name) if self.persona else []
        self.nombres = _palabras(self.persona.first_name) if self.persona else []
        self.que = obj.eventoRelacionado.nombreEvento if tipo == 'i' else 'Cuota de asociado'

    def nombre_en(self, texto):
        """'nombre' (apellido completo y primer nombre), 'parecido' (segundo nombre, sobrenombre o un solo apellido) o ''."""
        if not self.apellidos or not self.nombres:
            return ''
        completo = all(_aparece(a, texto) for a in self.apellidos)
        if completo and _aparece(self.nombres[0], texto):
            return 'nombre'
        if not (completo or self.apellido_en(texto)):
            return ''
        return 'parecido' if any(len(n) > 2 and (_aparece(n, texto) or _sobrenombre(n, texto)) for n in self.nombres) else ''

    def apellido_en(self, texto):
        """Todos los apellidos, o el primero si no es una particula (De la Torre)."""
        return bool(self.apellidos) and (all(_aparece(a, texto) for a in self.apellidos)
                                         or (len(self.apellidos[0]) > 3 and _aparece(self.apellidos[0], texto)))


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
    leidos = {(f'i{i}' if i else f's{c}'): t for i, c, t in
              LecturaComprobante.objects.exclude(texto='').values_list('inscripcion', 'cuota', 'texto')}
    for p in pagos:
        p.leido = leidos.get(p.clave, '')
    return [p for p in pagos if not _saldado(p.resta, p.importe)] if solo_pendientes else pagos


def ingresos_sin_asignar():
    """Ingresos importados que falta revisar y todavia tienen plata sin unir."""
    from .nacion import BANCOR                                    # a Bancor no pagan los atletas
    return [m for m in ingresos_libres(revisar=True, origen=Movimiento.ORIGEN_IMPORTADO) if m.cuenta.nombre != BANCOR]


def ingresos_libres(**filtros):
    """Ingresos con plata sin unir, tambien los ya clasificados a mano o que vinieron de la planilla."""
    movs = (Movimiento.objects.filter(importe__gt=0, transferencia__isnull=True, fecha__gte=DESDE, **filtros)
            .select_related('cuenta', 'persona').annotate(unido=Sum('aplicaciones__importe')).order_by('fecha', 'id'))
    movs = list(movs)
    for m in movs:
        m.resta = m.importe - (m.unido or CERO)
    return [m for m in movs if not _saldado(m.resta, m.importe)]


def _misma_persona(m, p, texto):
    """'cuil', 'nombre', 'parecido' o ''."""
    if m.persona_id:
        return 'cuil' if m.persona_id == p.persona_id else ''
    return p.nombre_en(texto)


def _clasificar(m, pago):
    """Categoria, gestion y unidad del ingreso. Queda revisado si esta todo y no sobra plata sin explicar."""
    if pago.tipo == 'i':
        cat, ges, unidad = 'Recaudación', 'Inscripciones', Unidad.objects.filter(eventos=pago.obj.eventoRelacionado, activa=True).first()
    else:
        cat, ges, unidad = 'Cuota asociativa', 'Cuota Asociativa', Unidad.objects.filter(nombre__iexact='General').first()
    m.categoria = m.categoria or Categoria.objects.filter(nombre__iexact=cat).first()
    m.gestion = m.gestion or Gestion.objects.filter(nombre__iexact=ges).first()
    m.unidad = m.unidad or unidad
    m.save(update_fields=['categoria', 'gestion', 'unidad'])
    _cerrar(m)


def _cerrar(m):
    unido = m.aplicaciones.aggregate(s=Sum('importe'))['s'] or CERO
    m.revisar = not (_saldado(m.importe - unido, m.importe) and m.categoria_id and m.gestion_id and m.unidad_id)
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
    m.revisar = m.no_asignar = True
    m.save(update_fields=['revisar', 'no_asignar'])


def completar_unidades():
    """Pone la unidad a los ingresos ya unidos que esperaban que su evento tuviera una. Devuelve cuantos quedaron revisados."""
    n = 0
    for a in (PagoAplicado.objects.filter(movimiento__revisar=True, movimiento__unidad__isnull=True, inscripcion__isnull=False)
              .select_related('movimiento', 'inscripcion__persona', 'inscripcion__eventoRelacionado')):
        _clasificar(a.movimiento, Pago('i', a.inscripcion))
        n += not a.movimiento.revisar
    return n


@transaction.atomic
def asignar_automaticamente(usuario=None):
    """Une los que no dejan dudas. Devuelve cuantos ingresos unio."""
    completar_unidades()
    pagos = pagos_declarados()
    unidos = 0
    for m in ingresos_sin_asignar():
        if m.unido or m.no_asignar:                 # ya lo empezo a unir, o lo separo, una persona
            continue
        por_codigo = [p for p in pagos if p.leido and p.resta == p.importe and abs(p.importe - m.importe) <= TOLERANCIA
                      and coincide(m, p, con_errores=True)]
        if por_codigo:
            if len(por_codigo) == 1 and unir(m, por_codigo[0], usuario, automatico=True):
                unidos += 1
            continue                                # el mismo comprobante en dos pagos: que lo mire alguien
        texto = _texto(m.concepto)
        posibles = []
        for p in pagos:
            diferencia, dias = abs(p.importe - m.importe), abs((p.fecha - m.fecha).days)
            if p.resta != p.importe or diferencia > TOLERANCIA or dias > DIAS_CUIL:
                continue
            como = _misma_persona(m, p, texto)
            if como and dias <= DIAS[como]:
                posibles.append(((diferencia, dias), p))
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
    texto = _texto(f'{m.concepto} {m.persona.last_name if m.persona_id else ""}')
    salida = []
    for p in pagos:
        dias = abs((p.fecha - m.fecha).days)
        if p.resta <= 0 or dias > 45:
            continue
        puntos, razones = 0, []
        como = _misma_persona(m, p, texto)
        if como:
            puntos += 40 if como == 'parecido' else 50
            razones.append({'cuil': 'mismo CUIL', 'nombre': 'mismo nombre', 'parecido': 'nombre parecido'}[como])
        elif p.apellido_en(texto):
            puntos += 25
            razones.append('mismo apellido')
        cod = coincide(m, p, con_errores=abs(p.resta - m.resta) <= TOLERANCIA)
        if cod:
            puntos += 60
            razones.insert(0, 'el código está en su comprobante' if cod == 'codigo' else 'el CUIL de quien pagó está en su comprobante')
        if p.resta == m.resta:
            puntos += 30
            razones.append('mismo importe')
        elif abs(p.resta - m.resta) <= TOLERANCIA:
            puntos += 28
            razones.append('casi el mismo importe')
        elif p.resta > m.resta and not como and not cod:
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


def ingresos_parecidos(pago, ingresos, maximo=3):
    """Al reves: los ingresos que mas se parecen a un pago declarado: [(puntos, movimiento, razones)]."""
    salida = [(n, m, razones) for m in ingresos for n, _, razones in sugerencias(m, [pago])]
    salida.sort(key=lambda x: (-x[0], abs((pago.fecha - x[1].fecha).days)))
    return salida[:maximo]


def del_mismo_importe(importe, lista, fecha, menos=()):
    """Todos los pendientes (pagos o ingresos) de ese importe, de cualquier fecha, los mas cercanos primero."""
    iguales = [x for x in lista if abs(x.resta - importe) <= TOLERANCIA and x not in menos]
    return sorted(iguales, key=lambda x: (abs((x.fecha - fecha).days), abs(x.resta - importe)))


def para_aprobaciones(inscripcion):
    """Lo que ofrece la ficha de Aprobaciones para unir ahi mismo: [(movimiento, razones, fuerte)]. Vacio si ya esta unido."""
    clave = f'i{inscripcion.pk}'
    pago = next((p for p in pagos_declarados() if p.clave == clave), None)
    if pago is None:
        return None
    libres = ingresos_libres()
    parecidos = ingresos_parecidos(pago, libres)
    filas = [(m, r, n >= 80) for n, m, r in parecidos]
    otros = [m for m in del_mismo_importe(pago.resta, libres, pago.fecha, [m for _, m, _ in parecidos]) if abs((m.fecha - pago.fecha).days) <= 30]
    return {'pago': pago, 'filas': filas + [(m, ['mismo importe'], False) for m in otros[:5 - len(filas)]]}


def datos_hasta():
    """[(cuenta, ultima fecha con datos)] de las cuentas que se importan."""
    from .models import ExtractoBanco
    from .nacion import CUENTA
    salida = []
    mp = Movimiento.objects.filter(cuenta__nombre='Mercado Pago', origen=Movimiento.ORIGEN_IMPORTADO).order_by('-fecha').first()
    if mp:
        salida.append(('Mercado Pago', mp.fecha))
    e = ExtractoBanco.objects.filter(cuenta__nombre=CUENTA).order_by('-hasta').select_related('cuenta').first()
    if e:
        salida.append((str(e.cuenta), e.hasta))
    return salida


def estado_del_pago(inscripcion):
    """Para la ficha de Aprobaciones: donde se encontro el pago, o hasta que dia hay datos."""
    if inscripcion.fechaPago < DESDE or not inscripcion.montoAbonado:
        return None
    unidas = list(inscripcion.pagos_aplicados.select_related('movimiento__cuenta', 'movimiento__persona'))
    total, declarado = sum((a.importe for a in unidas), CERO), Decimal(inscripcion.montoAbonado)
    return {'unidas': unidas, 'total': total, 'falta': CERO if _saldado(declarado - total, declarado) else declarado - total,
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
