"""
Cambio de condicion asociativa: el asociado lo pide, Alejandro o Mariano (grupo Aprobador) lo resuelven (24/12/2026).

Reglas de Mariano:
- Si la condicion nueva es mas cara paga la diferencia completa (los dos precios, del mes en curso). Si es mas barata, no hay devolucion.
- Quien aprueba puede poner una bonificacion: baja lo que se paga. No es plata que entro, asi que no va a Tesoreria.
- Para pasar a una condicion con acceso al Kempes hace falta EMMAC vigente y verificado, y entrenador.
- El carnet conserva su vencimiento.
"""
from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.avisos import servicio as avisos
from apps.registro.correo import enviar_html
from apps.socio.emmac import emmac_actual
from apps.socio.models import Asociado, AsociadoCosto, AsociadoPagos, AsociadoTipo, CambioCondicion, EntrenadoresKempe
from apps.socio.situacion import hoy_cordoba, situacion_de

SIN_ENTRENADOR = 12
FORMA_PAGO = 'Diferencia por cambio de condición'
MESES = ('Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre')


class NoSePuede(Exception):
    """El motivo se muestra en la pantalla."""


def pesos(n):
    return f'${n:,}'.replace(',', '.')


def a_revisar():
    return CambioCondicion.objects.filter(estado=CambioCondicion.PENDIENTE)


def precios():
    """{tipo_id: precio de contado de este mes}."""
    forma = f'Contado {MESES[hoy_cordoba().month - 1]}'
    return dict(AsociadoCosto.objects.filter(formaPago__formaPago=forma, tipoSocio__isnull=False).values_list('tipoSocio', 'precio'))


def carnet_a_cambiar(persona):
    """El carnet que se cambia: si ya renovo, el del periodo nuevo. None si no es socio o si todavia no le aprobaron el alta."""
    from apps.requisitos.asociados import en_tramite
    sit = situacion_de(persona)
    carnet = (sit.renovacion or sit.actual) if sit.es_socio else None
    return None if en_tramite(carnet) else carnet


def opciones(carnet):
    """Las condiciones a las que puede pasar, con lo que tendria que pagar."""
    valor = precios()
    antes = valor.get(carnet.tipoAsociado_id, 0)
    return [{'tipo': t, 'precio': valor[t.pk], 'diferencia': max(valor[t.pk] - antes, 0)}
            for t in AsociadoTipo.objects.exclude(pk=carnet.tipoAsociado_id).order_by('pk') if t.pk in valor]


def entrenadores():
    return EntrenadoresKempe.objects.filter(habilitado=True).exclude(pk=SIN_ENTRENADOR).order_by('nombre')


def emmac_sirve(persona, verificado=False):
    e = emmac_actual(persona)
    return bool(e and e.vigencia != 'vencido' and not (verificado and e.pendiente))


def comprobante_repetido(persona, archivo, menos=None):
    """'$185.625 del 18/10/2026' si la persona ya subio ese mismo archivo en otro pago; si no, ''."""
    from apps.inscripcion.models import Inscripcion
    from apps.requisitos.servicio import archivo_real
    archivo.seek(0)
    nuevo = archivo.read()
    archivo.seek(0)
    pagos = list(AsociadoPagos.objects.filter(personaAsociada=persona).exclude(pk=menos).order_by('-pk')[:15])
    pagos += list(Inscripcion.objects.filter(persona=persona).order_by('-pk')[:15])
    for p in pagos:
        viejo = archivo_real(p.comprobPago)
        try:
            if viejo and viejo.size == len(nuevo):
                with viejo.open('rb') as f:
                    if f.read() == nuevo:
                        return f'{pesos(p.montoAbonado or 0)} del {p.fechaPago:%d/%m/%Y}'
        except OSError:                       # el archivo viejo ya no esta en el servidor
            continue
    return ''


@transaction.atomic
def pedir(persona, tipo_nuevo, entrenador=None, comentario='', pago=None):
    """Crea el pedido o corrige el que esta abierto. pago: {'monto', 'fecha', 'archivo'} o None."""
    carnet = carnet_a_cambiar(persona)
    if not carnet:
        raise NoSePuede('Para cambiar la condición primero tenés que tener la asociación vigente.')
    carnet = Asociado.objects.select_for_update(of=('self',)).get(pk=carnet.pk)
    opcion = next((o for o in opciones(carnet) if o['tipo'].pk == tipo_nuevo.pk), None)
    if not opcion:
        raise NoSePuede('Esa condición no está disponible.')
    if tipo_nuevo.acceso_kempes:
        if not entrenador:
            raise NoSePuede('Para tener acceso al Kempes elegí tu entrenador.')
        if not emmac_sirve(persona):
            raise NoSePuede('Para tener acceso al Kempes necesitás un EMMAC vigente. Subilo primero en Certificaciones médicas.')
    c = CambioCondicion.objects.select_for_update(of=('self',)).filter(persona=persona, estado__in=CambioCondicion.ABIERTOS).first()
    c = c or CambioCondicion(persona=persona)
    if c.pk and c.tipo_nuevo_id != tipo_nuevo.pk:      # la bonificacion era para otro cambio
        c.bonificacion, c.bonificacion_motivo = 0, ''
    if not c.pk or (c.tipo_nuevo_id, c.tipo_anterior_id) != (tipo_nuevo.pk, carnet.tipoAsociado_id):
        c.diferencia, c.precio_nuevo = opcion['diferencia'], opcion['precio']       # si solo corrige, vale el precio del dia del pedido
        c.precio_anterior = precios().get(carnet.tipoAsociado_id, 0)
    c.asociado, c.tipo_anterior, c.tipo_nuevo = carnet, carnet.tipoAsociado, tipo_nuevo
    c.entrenador = entrenador if tipo_nuevo.acceso_kempes else None
    c.comentario, c.estado, c.motivo_rechazo = comentario[:200], CambioCondicion.PENDIENTE, ''
    if pago:
        p = c.pago or AsociadoPagos(personaAsociada=persona)
        p.tipoAsociadoPago, p.formaPago = str(tipo_nuevo)[:40], FORMA_PAGO
        p.montoDebeAbonar, p.montoAbonado, p.fechaPago = c.a_pagar, pago['monto'], pago['fecha']
        if pago.get('archivo'):
            p.comprobPago = pago['archivo']
        p.save()
        c.pago = p
    c.save()
    return c


def cancelar(c):
    if c.pago_id:
        raise NoSePuede('Ya informaste un pago: escribinos para anular el pedido.')
    c.estado = CambioCondicion.CANCELADO
    c.save(update_fields=['estado', 'modificado'])


def problemas(c):
    """Lo que falta para poder aprobar."""
    faltan = []
    if c.asociado.tipoAsociado_id != c.tipo_anterior_id:
        faltan.append(f'El carnet ya no es "{c.tipo_anterior}": alguien lo cambió después del pedido.')
    if c.tipo_nuevo.acceso_kempes:
        e = emmac_actual(c.persona)
        if not emmac_sirve(c.persona):
            faltan.append('No tiene un EMMAC vigente.' if not e else f'El EMMAC venció el {e.vencimiento:%d/%m/%Y}.')
        elif not emmac_sirve(c.persona, verificado=True):
            faltan.append('El EMMAC todavía no está verificado.')
        if not c.entrenador_id or c.entrenador_id == SIN_ENTRENADOR:
            faltan.append('No eligió entrenador.')
    if c.falta_pagar:
        faltan.append(f'Falta pagar {pesos(c.falta_pagar)}' + (f' (informó {pesos(c.pagado)}).' if c.pagado else ' (no informó ningún pago).'))
    return faltan


def _abierto(pk):
    c = CambioCondicion.objects.select_for_update(of=('self',)).get(pk=pk)
    if c.estado != CambioCondicion.PENDIENTE:
        raise NoSePuede(f'Este pedido ya no está para revisar ({c.get_estado_display().lower()}).')
    return c


def _bonificar(c, monto, motivo):
    monto = min(monto, c.diferencia)
    if monto and not motivo:
        raise NoSePuede('Escribí el motivo de la bonificación.')
    cambio = monto != c.bonificacion
    c.bonificacion, c.bonificacion_motivo = monto, motivo[:150] if monto else ''
    c.save(update_fields=['bonificacion', 'bonificacion_motivo', 'modificado'])
    if c.pago_id:
        AsociadoPagos.objects.filter(pk=c.pago_id).update(montoDebeAbonar=c.a_pagar)
    return cambio


@transaction.atomic
def bonificar(pk, monto, motivo):
    c = _abierto(pk)
    if _bonificar(c, monto, motivo) and c.falta_pagar:
        _avisar(c, avisos.TIPO_GENERAL, 'Tenés una bonificación en tu cambio de condición',
                [f'La Asociación te bonificó {pesos(c.bonificacion)} para pasar a "{c.tipo_nuevo}".' if c.bonificacion
                 else f'Se actualizó el importe para pasar a "{c.tipo_nuevo}".',
                 f'Te queda por pagar {pesos(c.falta_pagar)}. Cargá el comprobante desde tu cuenta.'], 'Informar el pago')
    return c


@transaction.atomic
def aprobar(pk, usuario, bonificacion=0, motivo=''):
    c = _abierto(pk)
    _bonificar(c, bonificacion, motivo)
    faltan = problemas(c)
    if faltan:
        raise NoSePuede(' '.join(faltan))
    # con update: cambiar la condicion no toca el EMMAC, las fechas ni el estado del carnet
    con = c.tipo_nuevo.acceso_kempes
    datos = {'tipoAsociado': c.tipo_nuevo, 'con_entrenador': '1' if con else '2'}
    if con:
        datos['entrenador'] = c.entrenador
    elif EntrenadoresKempe.objects.filter(pk=SIN_ENTRENADOR).exists():
        datos['entrenador_id'] = SIN_ENTRENADOR
    Asociado.objects.filter(pk=c.asociado_id).update(**datos)
    if c.pago_id:
        AsociadoPagos.objects.filter(pk=c.pago_id).update(confirm_pago=True)
    c.estado, c.resuelto_por, c.resuelto_en = CambioCondicion.APROBADO, usuario, timezone.now()
    c.save(update_fields=['estado', 'resuelto_por', 'resuelto_en', 'modificado'])
    _avisar(c, avisos.TIPO_INSCRIPCION_OK, 'Cambiamos tu condición de asociado',
            [f'Tu carnet pasó de "{c.tipo_anterior}" a "{c.tipo_nuevo}".', f'El vencimiento sigue siendo el mismo: {c.asociado.get_vencimiento:%d/%m/%Y}.'],
            'Ver mi carnet', 'carnet')
    return c


@transaction.atomic
def rechazar(pk, usuario, motivo, avisar=True):
    if not motivo:
        raise NoSePuede('Para rechazar hace falta escribir el motivo (lo ve el asociado).')
    c = _abierto(pk)
    c.estado, c.motivo_rechazo, c.resuelto_por, c.resuelto_en = CambioCondicion.RECHAZADO, motivo[:200], usuario, timezone.now()
    c.sin_avisar = not avisar
    c.save(update_fields=['estado', 'motivo_rechazo', 'resuelto_por', 'resuelto_en', 'sin_avisar', 'modificado'])
    if avisar:
        _avisar_rechazo(c)
    return c


@transaction.atomic
def avisar_rechazo(pk):
    """Le avisa ahora de un rechazo que se hizo sin avisar. True si se le aviso."""
    c = CambioCondicion.objects.select_for_update(of=('self',)).select_related('persona', 'tipo_nuevo').get(pk=pk)
    if c.estado != CambioCondicion.RECHAZADO or not c.sin_avisar:
        return False
    c.sin_avisar = False
    c.save(update_fields=['sin_avisar', 'modificado'])
    _avisar_rechazo(c)
    return True


def _avisar_rechazo(c):
    _avisar(c, avisos.TIPO_REQUISITO_RECHAZADO, 'Tu cambio de condición necesita una corrección',
            [f'Revisamos tu pedido para pasar a "{c.tipo_nuevo}" y todavía no lo pudimos aprobar.', f'Motivo: {c.motivo_rechazo}',
             'Podés corregirlo y volver a enviarlo desde tu cuenta.'], 'Corregir mi pedido')


def _avisar(c, tipo, titulo, parrafos, boton, destino='cambiar_condicion'):
    enlace = reverse(destino)
    base = getattr(settings, 'SITIO_URL', 'https://portal.triatloncordoba.org').rstrip('/')
    avisos.crear(c.persona, tipo, titulo, ' '.join(parrafos), enlace=enlace)
    transaction.on_commit(lambda: enviar_html(titulo, 'email/cambio_condicion.html', {
        'persona': c.persona, 'titulo': titulo, 'parrafos': parrafos, 'url': base + enlace, 'boton': boton}, [c.persona.email]))
