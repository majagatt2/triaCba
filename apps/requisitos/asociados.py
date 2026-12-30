"""
Alta y renovacion de asociado con requisitos (29/12/2026): el mismo circuito que las inscripciones (servicio.py).

Que se pide, segun la condicion:
- con acceso al Kempes (AsociadoTipo.acceso_kempes): EMMAC vigente y verificado, entrenador y pago;
- sin acceso: solo el pago;
- si es menor de 18, ademas, los datos del adulto responsable.

El carnet se activa solo (Asociado.estado) cuando esta todo aprobado, y se le avisa al asociado. Si renovo antes de
vencer, el carnet anterior sigue valiendo hasta su vencimiento: no se toca.
Una vez activo, que venza, se corrija o se rechace el EMMAC desde otra pantalla no lo desactiva (el carnet y el Anexo ya
muestran esa situacion aparte). Para desactivarlo se rechaza un requisito desde la ficha del asociado.
"""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.urls import reverse

from apps.inscripcion.models import hoy_cordoba
from apps.requisitos.models import Requisito, RequisitoCambio
from apps.requisitos.servicio import ErrorRequisito, _cambiar, archivo_real, con_nota, url_reenvio
from apps.socio.models import Asociado, AsociadoPagos, Emmac

R = Requisito
SIN_ENTRENADOR = 12
DIAS_EN_CURSO = 365           # un pedido mas viejo ya vencio: no se sigue mostrando


# ------------------------------------------------------------------------------------- que se pide

def tipos_pedidos(a):
    tipos = [R.CERTIFICADO, R.ENTRENADOR] if a.tipoAsociado.acceso_kempes else []
    tipos.append(R.PAGO)
    if a.persona.get_edad < 18:
        tipos.append(R.MENOR)
    return tipos


def fecha_necesaria(a):
    """El dia en que el EMMAC tiene que estar vigente: hoy o, si renovo antes de vencer, cuando empieza el periodo nuevo."""
    return max(hoy_cordoba(), a.inicio_periodo)


def emmac_alcanza(a, e, vencimiento=None, tipo=None):
    return (tipo or e.tipo) == Emmac.TIPO_EMMAC and (vencimiento or e.vencimiento) >= fecha_necesaria(a)


def _emmac_de(a):
    """El que mejor sirve: uno que alcance (primero los verificados) o, si no hay, el ultimo que presento."""
    from apps.socio.emmac import certificado_para, emmac_actual
    return certificado_para(a.persona, fecha_necesaria(a), solo_emmac=True) or emmac_actual(a.persona)


def _cuota_de(a):
    """El pago informado con el pedido, para los que se cargaron antes de este circuito. Primero uno de la misma condicion;
    si no hay, el ultimo que informo (pudo elegir la opcion de otra: la ficha lo avisa)."""
    pagos = list(AsociadoPagos.objects.filter(personaAsociada=a.persona, requisitos__isnull=True, cambio_condicion__isnull=True,
                                              fechaPago__gte=a.fecha - timedelta(days=60)).select_related('opcionElegida').order_by('-pk'))
    return next((p for p in pagos if p.opcionElegida and p.opcionElegida.tipoSocio_id == a.tipoAsociado_id), pagos[0] if pagos else None)


def unir_pagos(menos=()):
    """Pedidos cuyo requisito de pago quedo sin el pago que la persona si informo: los une. Devuelve los requisitos unidos."""
    unidos = []
    for r in (R.objects.filter(_en_curso('asociado__'), tipo=R.PAGO, estado__in=R.A_REVISAR, cuota__isnull=True, asociado__estado=False)
              .exclude(asociado__in=menos).select_related('asociado__persona', 'asociado__tipoAsociado')):
        r.cuota = _cuota_de(r.asociado)
        if r.cuota:
            r.save(update_fields=['cuota'])
            RequisitoCambio.objects.create(requisito=r, estado=r.estado, detalle='Se unió el pago que ya había informado')
            unidos.append(r)
    return unidos


def en_tramite(a):
    """Tiene requisitos y todavia no se activo."""
    return bool(a and not a.estado and a.requisitos.exists())


# ------------------------------------------------------------------------------------- crear y calcular

def _evaluar_emmac(r, a):
    """Lo que el sistema resuelve solo: si ya tiene un EMMAC verificado y vigente, no se le pide otro."""
    if r.estado == R.APROBADO and r.emmac_id and r.emmac.verificado and emmac_alcanza(a, r.emmac):
        return
    e = _emmac_de(a)
    if e and e.verificado and emmac_alcanza(a, e):
        r.emmac = e
        _cambiar(r, R.APROBADO, detalle=f'EMMAC ya verificado, vence el {e.vencimiento:%d/%m/%Y}', automatico=True)
        return
    if r.estado == R.APROBADO:
        r.emmac = e
        _cambiar(r, R.PENDIENTE, detalle='El EMMAC aprobado ya no alcanza')
    elif r.a_revisar and e and r.emmac_id != e.pk:
        r.emmac = e
        r.save(update_fields=['emmac'])
    if r.emmac and not r.emmac.verificado and not r.emmac.a_verificar and r.emmac.origen == Emmac.ORIGEN_ATLETA:
        r.emmac.a_verificar = True               # para que el atleta lo vea "en revision" en Certificaciones medicas
        r.emmac.save(update_fields=['a_verificar'])


@transaction.atomic
def asegurar(a, cuota=None, usuario=None, avisar=True):
    """Deja el pedido con los requisitos de su condicion. Se puede llamar las veces que haga falta."""
    existentes = {r.tipo: r for r in a.requisitos.select_related('emmac', 'cuota')}
    pedidos = tipos_pedidos(a)
    for tipo in pedidos:
        r = existentes.get(tipo)
        if r is None:
            r = R.objects.create(asociado=a, tipo=tipo, cuota=(cuota or _cuota_de(a)) if tipo == R.PAGO else None)
            if tipo == R.PAGO and r.cuota and r.cuota.confirm_pago:
                _cambiar(r, R.APROBADO, usuario, 'El pago ya estaba confirmado', automatico=True)
                continue
            RequisitoCambio.objects.create(requisito=r, estado=R.PENDIENTE, detalle='Presentado con el pedido')
        elif r.estado == R.NO_CORRESPONDE:
            _cambiar(r, R.PENDIENTE, usuario, 'La condición lo volvió a pedir')
        if tipo == R.CERTIFICADO:
            _evaluar_emmac(r, a)
    for tipo, r in existentes.items():
        if tipo not in pedidos and r.estado != R.NO_CORRESPONDE:
            _cambiar(r, R.NO_CORRESPONDE, usuario, 'La condición ya no lo pide')
    recalcular(a, avisar=avisar)


def recalcular(a, avisar=True):
    """Asociado.estado = todos aprobados; confirm_pago de la cuota = el pago aprobado."""
    reqs = {r.tipo: r for r in R.objects.filter(asociado=a).exclude(estado=R.NO_CORRESPONDE).select_related('emmac')}
    if not reqs:
        return
    antes = Asociado.objects.filter(pk=a.pk).values_list('estado', flat=True).get()
    emmac = reqs.get(R.CERTIFICADO)
    if emmac and not antes and emmac.estado == R.APROBADO:      # pudo vencer mientras se esperaba lo demas
        _evaluar_emmac(emmac, a)
    activo = all(r.estado == R.APROBADO for r in reqs.values())
    pago = reqs.get(R.PAGO)
    if pago and pago.cuota_id:
        AsociadoPagos.objects.filter(pk=pago.cuota_id).update(confirm_pago=pago.estado == R.APROBADO)
    # con update: save() volveria a registrar el EMMAC del carnet
    a.estado = activo
    Asociado.objects.filter(pk=a.pk).update(estado=activo)
    if activo and not antes and avisar:
        _avisar_activo(a)


# ------------------------------------------------------------------------------------- revisar

def _bloquear(r):
    return R.objects.select_for_update(of=('self',)).select_related(
        'emmac', 'cuota', 'asociado__persona', 'asociado__tipoAsociado', 'asociado__entrenador').get(pk=r.pk)


@transaction.atomic
def aprobar(r, usuario, nota='', vencimiento=None, tipo_certificado=None, nombre_certificado=None, entrenador=None):
    r = _bloquear(r)
    a = r.asociado
    if r.estado in (R.APROBADO, R.NO_CORRESPONDE):
        return r
    nota, detalle = (nota or '').strip()[:300], ''
    if r.tipo == R.CERTIFICADO:
        _aprobar_emmac(r, usuario, vencimiento, tipo_certificado, nota)
        r.refresh_from_db()
    elif r.tipo == R.ENTRENADOR:
        elegido = entrenador or a.entrenador
        if elegido.pk == SIN_ENTRENADOR:
            raise ErrorRequisito('Para tener acceso al Kempes hace falta un entrenador: elegilo o rechazalo para que lo elija el asociado.')
        if elegido != a.entrenador:
            detalle = f'Se cambió el entrenador: {a.entrenador} → {elegido}'
        a.entrenador, a.con_entrenador = elegido, '1'
        Asociado.objects.filter(pk=a.pk).update(entrenador=elegido, con_entrenador='1')
    elif r.tipo == R.PAGO and not r.cuota_id and not nota:
        raise ErrorRequisito('No hay un pago informado. Si lo aprobás igual, contá por qué en la nota interna.')
    elif r.tipo == R.MENOR and not (a.responsable_tutor and a.dni_responsable):
        raise ErrorRequisito('Faltan el nombre o el DNI del adulto responsable: rechazalo para que los complete.')
    if nota:
        detalle = ' · '.join(x for x in (detalle, f'Nota: {nota}') if x)
    if r.estado != R.APROBADO:
        _cambiar(r, R.APROBADO, usuario, detalle)
    elif nota:
        RequisitoCambio.objects.create(requisito=r, usuario=usuario, estado=r.estado, detalle=detalle[:300])
    if nota:
        r.nota = nota
        r.save(update_fields=['nota'])
    recalcular(a)
    return r


def _aprobar_emmac(r, usuario, vencimiento, tipo, nota):
    from apps.socio import emmac as srv
    a, fecha = r.asociado, fecha_necesaria(r.asociado)
    if r.emmac is None and not vencimiento:
        raise ErrorRequisito('No tiene un EMMAC en su historial: cargá el vencimiento que figura en el certificado para poder aprobarlo.')
    if (tipo or (r.emmac.tipo if r.emmac else Emmac.TIPO_EMMAC)) != Emmac.TIPO_EMMAC:
        raise ErrorRequisito('Para el acceso al Kempes vale solo el EMMAC: rechazalo y pedile el EMMAC.')
    vence = vencimiento or r.emmac.vencimiento
    if vence < fecha:
        raise ErrorRequisito(f'Vence el {vence:%d/%m/%Y} y tiene que estar vigente el {fecha:%d/%m/%Y}: no se puede aprobar. Rechazalo para que mande otro.')
    if r.emmac is None:
        archivo = archivo_del_emmac(r)
        r.emmac = srv.registrar(a.persona, vence, usuario=usuario, origen=Emmac.ORIGEN_ATLETA, archivo=archivo.name if archivo else None,
                                asociado=a, detalle_origen='Alta o renovación de asociado')
        r.save(update_fields=['emmac'])
    # verificar() llama a certificado_cambiado(), que aprueba este requisito (y los de sus inscripciones)
    srv.verificar(r.emmac, usuario, vencimiento=vence, tipo=Emmac.TIPO_EMMAC, motivo=con_nota('Verificado contra el certificado', nota))


def archivo_del_emmac(r):
    """El archivo del EMMAC o, si se registro sin comprobante, el que subio con el pedido."""
    from apps.socio.emmac import ARCHIVO_FALTA
    if r.emmac and r.emmac.archivo:
        return r.emmac.archivo
    propio = archivo_real(r.asociado.emmac_file)
    return propio if propio and propio.name != ARCHIVO_FALTA else None


@transaction.atomic
def rechazar(r, usuario, motivo, solo_no_alcanza=False, vencimiento=None, avisar=True):
    """solo_no_alcanza: el EMMAC es bueno pero vence antes; queda verificado en su historial y se le pide otro."""
    r = _bloquear(r)
    motivo = (motivo or '').strip()[:300]
    if not motivo:
        raise ErrorRequisito('Para rechazar hace falta escribir el motivo (lo ve el asociado).')
    if r.estado in (R.RECHAZADO, R.NO_CORRESPONDE):
        return r
    if r.tipo == R.CERTIFICADO and r.emmac:
        from apps.socio import emmac as srv
        if solo_no_alcanza:
            if emmac_alcanza(r.asociado, r.emmac, vencimiento):
                raise ErrorRequisito('Con ese vencimiento sí alcanza: corregí la fecha o aprobalo.')
            srv.verificar(r.emmac, usuario, vencimiento=vencimiento, avisar=False)
        else:
            Asociado.objects.filter(pk=r.asociado_id).update(estado=False)      # si ya estaba activo, deja de estarlo
            srv.rechazar(r.emmac, usuario, motivo, avisar=avisar)          # certificado_rechazado() rechaza este requisito y avisa
        r.refresh_from_db()
        if r.estado == R.RECHAZADO:
            return r
    _rechazar(r, usuario, motivo, avisar=avisar)
    return r


def _rechazar(r, usuario, motivo, avisar=True):
    _cambiar(r, R.RECHAZADO, usuario, motivo, avisar=avisar)
    recalcular(r.asociado)
    if avisar:
        _avisar_rechazo(r)


def _avisar_rechazo(r):
    from apps.avisos import servicio as avisos
    avisos.crear(r.asociado.persona, avisos.TIPO_REQUISITO_RECHAZADO, f'{r.get_tipo_display()}: hay que corregirlo',
                 f'Tu asociación. Motivo: {r.motivo}', enlace=url_reenvio(r))
    transaction.on_commit(lambda: enviar_email(r.asociado, [r]))


# ------------------------------------------------------------------------------------- reenvio del asociado

def se_puede_reenviar(r):
    return r.estado == R.RECHAZADO and r.asociado.get_vencimiento >= hoy_cordoba()


@transaction.atomic
def reenviar(r, datos):
    r = _bloquear(r)
    if not se_puede_reenviar(r):
        return False
    a, anterior = r.asociado, ''
    if r.tipo == R.CERTIFICADO:
        from apps.socio import emmac as srv
        srv.subir_atleta(a.persona, datos['archivo'], datos['emision'], datos.get('vencimiento'), tipo=datos['tipo'],
                         nombre_tipo=datos.get('nombre_tipo') or '', detalle_origen='Reenvío: asociación')    # llama a certificado_subido()
        return True
    if r.tipo == R.PAGO:
        anterior = _reenviar_pago(r, a, datos)
    elif r.tipo == R.ENTRENADOR:
        Asociado.objects.filter(pk=a.pk).update(entrenador=datos['entrenador'], con_entrenador='1')
    else:
        if datos.get('archivo'):
            anterior, r.archivo = r.archivo.name if r.archivo else '', datos['archivo']
        Asociado.objects.filter(pk=a.pk).update(**{c: datos[c] for c in ('responsable_tutor', 'dni_responsable', 'telefono_responsable')})
    _cambiar(r, R.REENVIADO, detalle='El asociado envió la corrección', archivo_anterior=anterior)
    return True


def _reenviar_pago(r, a, datos):
    from apps.socio.situacion import inicio_nuevo_periodo
    c = r.cuota or AsociadoPagos(personaAsociada=a.persona, tipoAsociadoPago=str(a.tipoAsociado)[:40], fechaPago=hoy_cordoba())
    viejo = archivo_real(c.comprobPago) if c.pk else None
    c.comprobPago = datos['archivo']
    c.monto_leido = datos.get('monto_leido')          # lo lee PagoForm, antes de esta transaccion
    if datos.get('monto') is not None:
        c.montoAbonado = datos['monto']
    if datos.get('fecha') and datos['fecha'] != c.fechaPago:
        c.fechaPago = datos['fecha']
        # el año asociativo arranca con el pago (o al vencer el periodo anterior, si renovo antes)
        Asociado.objects.filter(pk=a.pk).update(inicio=inicio_nuevo_periodo(a.persona, c.fechaPago, menos=a.pk))
    c.save()
    r.cuota = c
    return viejo.name if viejo else ''


# ------------------------------------------------------------------------------------- avisos y emails

ASUNTO_RECHAZO, ASUNTO_RECORDATORIO, ASUNTO_ACTIVO = (
    'Hay que corregir algo de tu asociación', 'Recordatorio: falta corregir tu asociación', 'Tu asociación está aprobada')


def emails_de(a):
    """Los emails de este pedido que salieron o fallaron, el mas nuevo primero (los anota registro/correo.py)."""
    from apps.avisos.models import EmailEnviado
    return EmailEnviado.objects.filter(persona=a.persona_id, asunto__in=(ASUNTO_RECHAZO, ASUNTO_RECORDATORIO, ASUNTO_ACTIVO),
                                       creado__date__gte=a.fecha - timedelta(days=1))   # un dia de margen: fecha del pedido y hora UTC del email no coinciden de noche


def ultimo_email(personas):
    """{persona_id: su ultimo email de rechazo o recordatorio}, con una sola consulta."""
    from apps.avisos.models import EmailEnviado
    qs = EmailEnviado.objects.filter(persona__in=personas, asunto__in=(ASUNTO_RECHAZO, ASUNTO_RECORDATORIO))
    return {e.persona_id: e for e in qs.order_by('creado', 'pk')}


def _base():
    return settings.SITIO_URL.rstrip('/')


def _email(a, titulo, parrafos, url, boton):
    from apps.registro.correo import enviar_html
    return enviar_html(titulo, 'email/cambio_condicion.html', {
        'persona': a.persona, 'titulo': titulo, 'parrafos': parrafos, 'url': _base() + url, 'boton': boton}, [a.persona.email])


def _avisar_activo(a):
    from apps.avisos import servicio as avisos
    a = Asociado.objects.select_related('persona', 'tipoAsociado').get(pk=a.pk)
    texto = f'{a.tipoAsociado}: del {a.inicio_periodo:%d/%m/%Y} al {a.get_vencimiento:%d/%m/%Y}.'
    avisos.crear(a.persona, avisos.TIPO_INSCRIPCION_OK, 'Tu asociación está aprobada', texto, enlace=reverse('carnet'))
    parrafos = ['Revisamos todo y tu asociación ya está aprobada.', texto]
    if a.inicio_periodo > hoy_cordoba():
        parrafos.append('Hasta que empiece el período nuevo sigue valiendo tu carnet actual.')
    transaction.on_commit(lambda: _email(a, ASUNTO_ACTIVO, parrafos, reverse('carnet'), 'Ver mi carnet'))


def enviar_email(a, requisitos, recordatorio=False):
    """Un solo email con todo lo que hay que corregir. Con un solo requisito el boton lleva directo a corregirlo."""
    lineas = [f'{r.get_tipo_display()}. Motivo: {r.motivo}' for r in requisitos]
    if len(requisitos) == 1:
        url, final = url_reenvio(requisitos[0]), 'El botón abre la página para corregirlo, sin entrar a tu cuenta.'
    else:
        url, final = reverse('carnet'), 'Entrá a tu carnet: ahí está el botón para corregir cada cosa.'
    primero = ('Tu asociación todavía no está activa: falta que corrijas lo que te pedimos.' if recordatorio
               else 'Revisamos tu asociación y hay algo para corregir. No hace falta que te asocies de nuevo.')
    return _email(a, ASUNTO_RECORDATORIO if recordatorio else ASUNTO_RECHAZO,
                  [primero, *lineas, final], url, 'Corregirlo')


# ------------------------------------------------------------------------------------- certificados (los llama servicio.py)

def _en_curso(prefijo=''):
    """Periodos que no pueden estar vencidos (los registros viejos no tienen `inicio`)."""
    desde = hoy_cordoba() - timedelta(days=DIAS_EN_CURSO)
    return (Q(**{f'{prefijo}inicio__gte': desde}) | Q(**{f'{prefijo}inicio__isnull': True, f'{prefijo}fecha__gte': desde}))


def _de_la_persona(e):
    return (R.objects.filter(_en_curso('asociado__'), tipo=R.CERTIFICADO, asociado__persona=e.persona_id, asociado__estado=False)
            .exclude(estado=R.NO_CORRESPONDE).select_related('emmac', 'asociado__persona', 'asociado__tipoAsociado'))


def certificado_subido(e):
    for r in _de_la_persona(e).exclude(estado=R.APROBADO):
        if not emmac_alcanza(r.asociado, e):
            continue
        anterior = r.emmac.archivo.name if r.emmac and r.emmac.archivo else ''
        r.emmac = e
        if r.estado == R.RECHAZADO:
            _cambiar(r, R.REENVIADO, detalle='El asociado subió otro EMMAC', archivo_anterior=anterior)
        else:
            r.save(update_fields=['emmac'])


def certificado_cambiado(e, usuario=None):
    for r in _de_la_persona(e):
        sirve = e.verificado and not e.rechazado and emmac_alcanza(r.asociado, e)
        if sirve and r.estado != R.APROBADO:
            r.emmac = e
            _cambiar(r, R.APROBADO, usuario, f'EMMAC verificado, vence el {e.vencimiento:%d/%m/%Y}')
            recalcular(r.asociado)
        elif not sirve and r.estado == R.APROBADO and r.emmac_id == e.pk:
            r.emmac = e
            _evaluar_emmac(r, r.asociado)


def certificado_rechazado(e, usuario=None, avisar=True):
    """True si se le aviso al asociado."""
    avisado = False
    for r in _de_la_persona(e).filter(emmac=e).exclude(estado=R.RECHAZADO):
        otro = _emmac_de(r.asociado)
        if otro and otro.verificado and emmac_alcanza(r.asociado, otro):
            r.emmac = otro
            _cambiar(r, R.APROBADO, usuario, 'Se usa otro EMMAC ya verificado', automatico=True)
            recalcular(r.asociado)
            continue
        _rechazar(r, usuario, e.motivo_rechazo, avisar=avisar)
        avisado = avisado or avisar
    return avisado


# ------------------------------------------------------------------------------------- consultas del escritorio

def a_revisar(tipos):
    return R.objects.filter(_en_curso('asociado__'), asociado__isnull=False, estado__in=R.A_REVISAR, tipo__in=tipos)


def cola(tipos):
    """Altas y renovaciones con algo para revisar, por orden de llegada."""
    return (Asociado.objects.filter(pk__in=a_revisar(tipos).values('asociado')).select_related('persona', 'tipoAsociado')
            .prefetch_related('requisitos').order_by('pk'))


def esperando(tipos):
    return (R.objects.filter(_en_curso('asociado__'), asociado__isnull=False, estado=R.RECHAZADO, tipo__in=tipos)
            .select_related('asociado__persona', 'asociado__tipoAsociado').order_by('revisado_en'))


def sin_circuito():
    """Pedidos sin activar cargados antes de este circuito (los suma crear_requisitos_asociados)."""
    return (Asociado.objects.filter(_en_curso(), estado=False, persona__isnull=False, requisitos__isnull=True)
            .select_related('persona', 'tipoAsociado').order_by('pk'))
