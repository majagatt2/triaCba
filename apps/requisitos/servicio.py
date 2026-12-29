"""
Reglas de los requisitos de una inscripcion.

- asegurar(inscripcion): crea los que pide el evento (y aprueba solos los que ya se cumplen).
- aprobar() / rechazar() / reenviar_*(): lo que hacen Alejandro, Guada y el atleta.
- recalcular(): la inscripcion queda aprobada sola cuando estan todos aprobados.
- certificado_*(): los llama apps/socio/emmac.py, para que verificar o rechazar un certificado desde
  cualquier pantalla (escritorio, mesa de acreditacion, admin) tenga el mismo efecto.
"""
from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from apps.inscripcion.models import Eventos, Inscripcion, hoy_cordoba
from apps.requisitos.models import Requisito, RequisitoCambio

R = Requisito
SALT = 'requisito-reenviar'
SIN_ARCHIVO = ('', 'emmac_file', 'media/pagos/sin_costo.jpg')      # valores por defecto de los FileField


def con_nota(motivo, nota):
    """Motivo del historial del certificado con la nota de quien revisa (entra en 200 caracteres)."""
    nota = (nota or '').strip()
    return (f'{motivo} · Nota: {nota}' if nota else motivo)[:200]


class ErrorRequisito(Exception):
    """Algo que le falta corregir a quien revisa: el texto se muestra en la pantalla."""


def archivo_real(archivo):
    """El FileField si tiene un archivo subido; None si tiene el valor por defecto del modelo."""
    return archivo if (getattr(archivo, 'name', '') or '') not in SIN_ARCHIVO else None


# ------------------------------------------------------------------------------------- que pide el evento

def tipos_pedidos(inscripcion):
    evento = inscripcion.eventoRelacionado
    tipos = []
    if evento.pide_certificado != Eventos.CERTIFICADO_NO:
        tipos.append(R.CERTIFICADO)
    if evento.pide_pago:
        tipos.append(R.PAGO)
    if evento.pide_autorizacion_menor and inscripcion.persona.fechaNacimiento and inscripcion.get_edad < 18:
        tipos.append(R.MENOR)
    return tipos + [R.DESLINDE]


def certificado_sirve(evento, certificado, vencimiento=None, tipo=None):
    """Si el certificado cumple lo que pide el evento (tipo y vigencia ese dia)."""
    if (vencimiento or certificado.vencimiento) < evento.fechaEvento:
        return False
    return evento.pide_certificado != Eventos.CERTIFICADO_EMMAC or (tipo or certificado.tipo) == 'emmac'


def _certificado_de(inscripcion):
    from apps.socio.emmac import certificado_para
    evento = inscripcion.eventoRelacionado
    return certificado_para(inscripcion.persona, evento.fechaEvento,
                            solo_emmac=evento.pide_certificado == Eventos.CERTIFICADO_EMMAC)


def _cambiar(r, estado, usuario=None, detalle='', automatico=False, archivo_anterior='', avisar=True):
    """Unico lugar que cambia el estado: guarda y deja el renglon en el historial."""
    ahora = timezone.now()
    r.estado, r.automatico = estado, automatico
    r.motivo = detalle[:300] if estado == R.RECHAZADO else ''
    if estado != R.APROBADO:
        r.nota = ''
    if estado in (R.APROBADO, R.RECHAZADO):
        r.revisado_por, r.revisado_en = usuario, ahora
    r.sin_avisar, r.avisado_en = estado == R.RECHAZADO and not avisar, None
    if estado == R.RECHAZADO:
        r.recordatorio_en = None
    r.save()
    RequisitoCambio.objects.create(requisito=r, usuario=usuario, estado=estado, detalle=detalle[:300],
                                   archivo_anterior=archivo_anterior[:200])


def _evaluar(r, inscripcion):
    """Lo que el sistema puede resolver solo: deslinde declarado y certificado ya verificado."""
    if r.tipo == R.DESLINDE:
        en_papel = inscripcion.eventoRelacionado.deslinde_en_papel
        if not en_papel and r.estado != R.APROBADO:
            _cambiar(r, R.APROBADO, detalle='Declarado al inscribirse', automatico=True)
        elif en_papel and r.estado == R.APROBADO and r.automatico:
            _cambiar(r, R.PENDIENTE, detalle='El evento lo pide en papel')
    elif r.tipo == R.CERTIFICADO:
        if r.estado == R.APROBADO and r.emmac_id and certificado_sirve(inscripcion.eventoRelacionado, r.emmac):
            return
        cert = _certificado_de(inscripcion)
        if cert and cert.verificado:
            r.emmac = cert
            _cambiar(r, R.APROBADO, detalle=f'{cert.etiqueta} ya verificado, vence el {cert.vencimiento:%d/%m/%Y}',
                     automatico=True)
        elif r.estado == R.APROBADO and r.emmac_id:
            r.emmac = cert
            _cambiar(r, R.PENDIENTE, detalle='El certificado aprobado no cumple lo que pide el evento')
        elif r.a_revisar and cert and r.emmac_id != cert.pk:
            r.emmac = cert
            r.save(update_fields=['emmac'])


@transaction.atomic
def asegurar(inscripcion, usuario=None):
    """Deja la inscripcion con los requisitos que pide el evento. Se puede llamar las veces que haga falta.
    Una inscripcion que ya estaba aprobada (o con el CP tildado) antes de este sistema conserva su estado."""
    existentes = {r.tipo: r for r in inscripcion.requisitos.select_related('emmac')}
    primera_vez = not existentes
    pedidos = tipos_pedidos(inscripcion)
    for tipo in pedidos:
        r = existentes.get(tipo)
        if r is None:
            r = R.objects.create(inscripcion=inscripcion, tipo=tipo)
            ya = primera_vez and (inscripcion.confirm_pago or (tipo == R.PAGO and inscripcion.control_pago))
            if tipo == R.CERTIFICADO:
                r.emmac = _certificado_de(inscripcion)
                r.save(update_fields=['emmac'])
            if ya:
                _cambiar(r, R.APROBADO, usuario, 'Ya estaba aprobado antes del escritorio', automatico=True)
                continue
            RequisitoCambio.objects.create(requisito=r, estado=R.PENDIENTE, detalle='Presentado con la inscripción')
        elif r.estado == R.NO_CORRESPONDE:
            _cambiar(r, R.PENDIENTE, usuario, 'El evento lo volvió a pedir')
        _evaluar(r, inscripcion)
    for tipo, r in existentes.items():
        if tipo not in pedidos and r.estado != R.NO_CORRESPONDE:
            _cambiar(r, R.NO_CORRESPONDE, usuario, 'El evento ya no lo pide')
    recalcular(inscripcion, avisar=not primera_vez)


def recalcular(inscripcion, avisar=True):
    """confirm_pago = todos los requisitos aprobados; control_pago = el pago aprobado (o no se pide)."""
    estados = dict(R.objects.filter(inscripcion=inscripcion).exclude(estado=R.NO_CORRESPONDE)
                   .values_list('tipo', 'estado'))
    if not estados:
        return
    aprobada = all(e == R.APROBADO for e in estados.values())
    pago = estados.get(R.PAGO, R.APROBADO) == R.APROBADO
    antes = Inscripcion.objects.filter(pk=inscripcion.pk).values_list('confirm_pago', flat=True).get()
    inscripcion.confirm_pago, inscripcion.control_pago = aprobada, pago
    Inscripcion.objects.filter(pk=inscripcion.pk).update(confirm_pago=aprobada, control_pago=pago)
    if aprobada and not antes and avisar:
        from apps.avisos import servicio as avisos
        avisos.crear(inscripcion.persona, avisos.TIPO_INSCRIPCION_OK, 'Tu inscripción está aprobada',
                     f'{inscripcion.eventoRelacionado.nombreEvento}, '
                     f'{inscripcion.eventoRelacionado.fechaEvento:%d/%m/%Y}. Ya tenés tu QR para acreditarte.', enlace=reverse('mis_inscripciones'))
        from apps.inscripcion import qr
        qr.aprobada(inscripcion)                     # le manda el email con el QR para acreditarse


def evento_cambiado(evento, usuario=None):
    """Cambio lo que pide el evento: se ajustan las inscripciones que todavia no estaban aprobadas."""
    if evento.fechaEvento < hoy_cordoba():
        return 0
    n = 0
    for i in Inscripcion.objects.filter(eventoRelacionado=evento, confirm_pago=False).select_related('persona'):
        i.eventoRelacionado = evento
        asegurar(i, usuario)
        n += 1
    return n


# ------------------------------------------------------------------------------------- revisar

def _bloquear(r):
    """Relee el requisito y lo bloquea hasta terminar (dos personas revisando a la vez)."""
    return R.objects.select_for_update(of=('self',)).select_related(
        'emmac', 'inscripcion__persona', 'inscripcion__eventoRelacionado').get(pk=r.pk)


@transaction.atomic
def aprobar(r, usuario, vencimiento=None, tipo_certificado=None, nombre_certificado=None, nota=''):
    """nota: interna, para quien revisa (ej: 'pagó menos: promoción especial'). No la ve el atleta."""
    r = _bloquear(r)
    if r.estado in (R.APROBADO, R.NO_CORRESPONDE):
        return r
    nota = (nota or '').strip()[:300]
    if r.tipo == R.CERTIFICADO:
        _aprobar_certificado(r, usuario, vencimiento, tipo_certificado, nombre_certificado, nota)
        r.refresh_from_db()
        if nota and r.estado == R.APROBADO:
            RequisitoCambio.objects.create(requisito=r, usuario=usuario, estado=r.estado, detalle=f'Nota: {nota}'[:300])
    if r.estado != R.APROBADO:
        _cambiar(r, R.APROBADO, usuario, f'Nota: {nota}' if nota else '')
    if nota:
        r.nota = nota
        r.save(update_fields=['nota'])
    recalcular(r.inscripcion)
    return r


def _aprobar_certificado(r, usuario, vencimiento, tipo, nombre, nota=''):
    from apps.socio import emmac as srv
    from apps.socio.models import Emmac
    evento, insc = r.inscripcion.eventoRelacionado, r.inscripcion
    if r.emmac is None:
        if not vencimiento:
            raise ErrorRequisito('Este atleta no tiene un certificado vigente en su historial: '
                                 'cargá el vencimiento que figura en el certificado para poder aprobarlo.')
        tipo = tipo or Emmac.TIPO_EMMAC
    vence, tipo_final = vencimiento or r.emmac.vencimiento, tipo or r.emmac.tipo
    if vence < evento.fechaEvento:
        raise ErrorRequisito(f'Vence el {vence:%d/%m/%Y}, antes del evento ({evento.fechaEvento:%d/%m/%Y}): '
                             'no se puede aprobar. Rechazalo y elegí "no alcanza para este evento".')
    if not certificado_sirve(evento, r.emmac, vence, tipo_final):
        raise ErrorRequisito('Este evento acepta solo EMMAC.')
    if r.emmac is None:
        archivo = archivo_real(insc.emmac_file)
        r.emmac = srv.registrar(insc.persona, vence, usuario=usuario, origen=Emmac.ORIGEN_ATLETA,
                                archivo=archivo.name if archivo else None, tipo=tipo_final, nombre_tipo=nombre or '',
                                detalle_origen=f'Inscripción: {evento}'[:80])
        r.save(update_fields=['emmac'])
    # verificar() avisa a certificado_cambiado(), que aprueba este requisito y los de sus otras inscripciones
    srv.verificar(r.emmac, usuario, vencimiento=vence, tipo=tipo_final, nombre_tipo=nombre,
                  motivo=con_nota('Verificado contra el certificado', nota))


@transaction.atomic
def aprobar_todo(inscripcion, usuario):
    """Para la mesa de acreditacion: aprueba juntos los que falten (o ninguno, si alguno no se puede)."""
    asegurar(inscripcion, usuario)
    for r in inscripcion.requisitos.exclude(estado__in=[R.APROBADO, R.NO_CORRESPONDE]):
        if r.tipo == R.CERTIFICADO and r.estado == R.RECHAZADO:
            raise ErrorRequisito(f'El certificado está rechazado ({r.motivo}): falta que suba otro.')
        aprobar(r, usuario)
    inscripcion.refresh_from_db(fields=['confirm_pago', 'control_pago'])


@transaction.atomic
def rechazar(r, usuario, motivo, solo_este_evento=False, vencimiento=None, tipo_certificado=None,
             nombre_certificado=None, avisar=True):
    """Rechaza con motivo y, salvo avisar=False, le avisa al atleta (cuenta y email, con el link para reenviar).
    solo_este_evento: el certificado es bueno pero no alcanza (vence antes o no es EMMAC). Se verifica con los
    datos corregidos, sigue en su historial y se le pide otro para este evento."""
    r = _bloquear(r)
    motivo = (motivo or '').strip()
    if not motivo:
        raise ErrorRequisito('Para rechazar hace falta escribir el motivo (lo ve el atleta).')
    if r.estado in (R.RECHAZADO, R.NO_CORRESPONDE):
        return r
    if r.tipo == R.CERTIFICADO and r.emmac:
        from apps.socio import emmac as srv
        if solo_este_evento:
            if certificado_sirve(r.inscripcion.eventoRelacionado, r.emmac, vencimiento, tipo_certificado):
                raise ErrorRequisito('Con ese vencimiento y ese tipo sí alcanza para este evento: '
                                     'corregí los datos del certificado o aprobalo.')
            srv.verificar(r.emmac, usuario, vencimiento=vencimiento, tipo=tipo_certificado,
                          nombre_tipo=nombre_certificado, avisar=False)
        else:
            srv.rechazar(r.emmac, usuario, motivo, avisar=avisar)        # certificado_rechazado() rechaza este requisito y avisa
        r.refresh_from_db()
        if r.estado == R.RECHAZADO:
            return r
    _rechazar(r, usuario, motivo, avisar=avisar)
    return r


def _rechazar(r, usuario, motivo, avisar=True):
    _cambiar(r, R.RECHAZADO, usuario, motivo, avisar=avisar)
    recalcular(r.inscripcion)
    if avisar:
        _avisar_rechazo(r)


def _avisar_rechazo(r):
    from apps.avisos import servicio as avisos
    avisos.crear(r.inscripcion.persona, avisos.TIPO_REQUISITO_RECHAZADO,
                 f'{r.get_tipo_display()}: hay que corregirlo',
                 f'{r.inscripcion.eventoRelacionado.nombreEvento}. Motivo: {r.motivo}'[:300], enlace=url_reenvio(r))
    transaction.on_commit(lambda: enviar_email(r.inscripcion, [r]))


@transaction.atomic
def avisar(r, usuario):
    """Le avisa ahora de un rechazo que se hizo sin avisar (de una inscripcion o de un asociado). True si se le aviso."""
    from apps.requisitos import asociados
    r = asociados._bloquear(r) if r.asociado_id else _bloquear(r)
    if r.estado != R.RECHAZADO or not r.sin_avisar:
        return False
    r.sin_avisar, r.avisado_en = False, timezone.now()          # los recordatorios cuentan desde este aviso
    r.save(update_fields=['sin_avisar', 'avisado_en'])
    if r.emmac_id and r.emmac.rechazado and r.emmac.sin_avisar:
        type(r.emmac).objects.filter(pk=r.emmac_id).update(sin_avisar=False)
    RequisitoCambio.objects.create(requisito=r, usuario=usuario, estado=r.estado, detalle='Se le avisó al atleta')
    (asociados._avisar_rechazo if r.asociado_id else _avisar_rechazo)(r)
    return True


# ------------------------------------------------------------------------------------- reenvio del atleta

def url_reenvio(r):
    """Link firmado: sirve sin entrar a la cuenta (hay atletas de otras provincias que no la usan)."""
    return reverse('requisito_reenviar', args=[signing.dumps(r.pk, salt=SALT)])


def requisito_del_link(token):
    """El requisito del link, o None si la firma no es valida."""
    try:
        pk = signing.loads(token, salt=SALT)
    except signing.BadSignature:
        return None
    return (R.objects.select_related('emmac', 'inscripcion__persona', 'inscripcion__eventoRelacionado',
                                     'asociado__persona', 'asociado__tipoAsociado', 'cuota').filter(pk=pk).first())


def se_puede_reenviar(r):
    if r.asociado_id:
        from apps.requisitos import asociados
        return asociados.se_puede_reenviar(r)
    return r.estado == R.RECHAZADO and r.inscripcion.eventoRelacionado.fechaEvento >= hoy_cordoba()


@transaction.atomic
def reenviar(r, datos):
    """Guarda el reemplazo que subio el atleta (datos ya validados) y lo devuelve a la cola."""
    if r.asociado_id:
        from apps.requisitos import asociados
        return asociados.reenviar(r, datos)
    r = _bloquear(r)
    if not se_puede_reenviar(r):
        return False
    insc = r.inscripcion
    if r.tipo == R.CERTIFICADO:
        from apps.socio import emmac as srv
        srv.subir_atleta(insc.persona, datos['archivo'], datos['emision'], datos.get('vencimiento'),
                         tipo=datos['tipo'], nombre_tipo=datos.get('nombre_tipo') or '',
                         detalle_origen=f'Reenvío: {insc.eventoRelacionado}')     # llama a certificado_subido()
        return True
    anterior = ''
    if r.tipo == R.PAGO:
        viejo = archivo_real(insc.comprobPago)
        anterior = viejo.name if viejo else ''
        insc.comprobPago = datos['archivo']
        campos = ['comprobPago']
        if datos.get('monto') is not None:
            insc.montoAbonado = datos['monto']
            campos.append('montoAbonado')
        if datos.get('fecha'):
            insc.fechaPago = datos['fecha']
            campos.append('fechaPago')
        insc.save(update_fields=campos)
    else:
        if datos.get('archivo'):
            anterior = r.archivo.name if r.archivo else ''
            r.archivo = datos['archivo']
        if r.tipo == R.MENOR:
            campos = ['responsable_tutor', 'dni_responsable', 'telefono_responsable']
            for c in campos:
                setattr(insc, c, datos[c])
            insc.save(update_fields=campos)
    _cambiar(r, R.REENVIADO, detalle='El atleta envió el reemplazo', archivo_anterior=anterior)
    return True


def enviar_email(inscripcion, requisitos, recordatorio=False):
    from apps.registro.correo import enviar_html
    base = settings.SITIO_URL.rstrip('/')
    evento = inscripcion.eventoRelacionado
    lista = [{'r': r, 'url': base + url_reenvio(r)} for r in requisitos]
    asunto = (f'Recordatorio: falta corregir tu inscripción a {evento.nombreEvento}' if recordatorio
              else f'Hay que corregir algo de tu inscripción a {evento.nombreEvento}')
    return enviar_html(asunto, 'email/requisito_rechazado.html',
                       {'persona': inscripcion.persona, 'evento': evento, 'lista': lista, 'recordatorio': recordatorio,
                        'faltan': (evento.fechaEvento - hoy_cordoba()).days}, [inscripcion.persona.email])


# ------------------------------------------------------------------------------------- certificados (apps/socio/emmac.py)

def _de_la_persona(certificado):
    """Requisitos de certificado que todavia importan: eventos de hoy en adelante, sin acreditar."""
    return (R.objects.filter(tipo=R.CERTIFICADO, inscripcion__persona=certificado.persona_id,
                             inscripcion__eventoRelacionado__fechaEvento__gte=hoy_cordoba(),
                             inscripcion__acreditacion=False)
            .exclude(estado=R.NO_CORRESPONDE)
            .select_related('emmac', 'inscripcion__persona', 'inscripcion__eventoRelacionado'))


def certificado_subido(certificado):
    """El atleta subio uno (desde el link, su cuenta u otra inscripcion): reemplaza al que falta o fue rechazado."""
    from apps.requisitos import asociados
    asociados.certificado_subido(certificado)
    for r in _de_la_persona(certificado).exclude(estado=R.APROBADO):
        if not certificado_sirve(r.inscripcion.eventoRelacionado, certificado):
            continue
        if r.estado == R.RECHAZADO:
            anterior = r.emmac.archivo.name if r.emmac and r.emmac.archivo else ''
            r.emmac = certificado
            _cambiar(r, R.REENVIADO, detalle='El atleta subió otro certificado', archivo_anterior=anterior)
        elif r.emmac is None:
            r.emmac = certificado
            r.save(update_fields=['emmac'])


def certificado_cambiado(certificado, usuario=None):
    """Se verifico o se corrigio un certificado: aprueba lo que lo esperaba y reabre lo que ya no cumple."""
    from apps.requisitos import asociados
    asociados.certificado_cambiado(certificado, usuario)
    for r in _de_la_persona(certificado):
        sirve = certificado.verificado and not certificado.rechazado and \
            certificado_sirve(r.inscripcion.eventoRelacionado, certificado)
        if sirve and r.estado != R.APROBADO:
            r.emmac = certificado
            _cambiar(r, R.APROBADO, usuario, f'{certificado.etiqueta} verificado, vence el {certificado.vencimiento:%d/%m/%Y}')
            recalcular(r.inscripcion)
        elif sirve and r.emmac_id is None:                 # aprobada antes del escritorio, sin certificado registrado
            r.emmac = certificado
            r.save(update_fields=['emmac'])
        elif not sirve and r.estado == R.APROBADO and (
                r.emmac_id == certificado.pk or (r.emmac_id is None and certificado.verificado)):
            otro = _certificado_de(r.inscripcion)
            if otro and otro.verificado and otro.pk != certificado.pk:     # tiene otro bueno: sigue aprobado
                r.emmac = otro
                r.save(update_fields=['emmac'])
                continue
            r.emmac = otro or certificado
            _cambiar(r, R.PENDIENTE, usuario, 'Se quitó la verificación del certificado' if not certificado.verificado
                     else 'El certificado ya no cumple lo que pide el evento')
            recalcular(r.inscripcion)


def certificado_rechazado(certificado, usuario=None, avisar=True):
    """Se rechazo un certificado: se rechazan los requisitos que lo usaban, salvo que haya otro verificado.
    Devuelve True si ya se le aviso al atleta."""
    from apps.requisitos import asociados
    avisado = asociados.certificado_rechazado(certificado, usuario, avisar)
    for r in _de_la_persona(certificado).filter(emmac=certificado).exclude(estado=R.RECHAZADO):
        otro = _certificado_de(r.inscripcion)
        if otro and otro.verificado:
            r.emmac = otro
            _cambiar(r, R.APROBADO, usuario, f'Se usa otro {otro.etiqueta} ya verificado', automatico=True)
            recalcular(r.inscripcion)
            continue
        _rechazar(r, usuario, certificado.motivo_rechazo, avisar=avisar)
        avisado = True
    return avisado


# ------------------------------------------------------------------------------------- consultas del escritorio

def a_revisar(tipos):
    """Requisitos que esperan a la Asociacion, de eventos de hoy en adelante."""
    return R.objects.filter(estado__in=R.A_REVISAR, tipo__in=tipos,
                            inscripcion__eventoRelacionado__fechaEvento__gte=hoy_cordoba())


def cola(tipos, evento=None, solo_reenviados=False):
    """Inscripciones con algo para revisar, por orden de inscripcion."""
    reqs = a_revisar(tipos)
    if evento:
        reqs = reqs.filter(inscripcion__eventoRelacionado=evento)
    if solo_reenviados:
        reqs = reqs.filter(estado=R.REENVIADO)
    return (Inscripcion.objects.filter(pk__in=reqs.values('inscripcion'))
            .select_related('persona', 'eventoRelacionado__tipo').prefetch_related('requisitos')
            .order_by('creado', 'pk'))


def esperando(tipos):
    """Rechazados que el atleta todavia no reenvio (lo mas urgente primero)."""
    return (R.objects.filter(estado=R.RECHAZADO, tipo__in=tipos,
                             inscripcion__eventoRelacionado__fechaEvento__gte=hoy_cordoba())
            .select_related('inscripcion__persona', 'inscripcion__eventoRelacionado__tipo')
            .order_by('inscripcion__eventoRelacionado__fechaEvento', 'revisado_en'))


def aprobadas_sin_registrar():
    """Inscripciones aprobadas antes del escritorio cuyo certificado nunca se cargo con fechas en el historial."""
    return (R.objects.filter(tipo=R.CERTIFICADO, estado=R.APROBADO, emmac__isnull=True,
                             inscripcion__eventoRelacionado__fechaEvento__gt=hoy_cordoba())
            .exclude(inscripcion__emmac_file__in=SIN_ARCHIVO))


def certificados_sueltos():
    """Certificados a verificar que no son de una inscripcion ni de un alta en la cola (los subieron desde su cuenta)."""
    from apps.requisitos import asociados
    from apps.socio.emmac import pendientes
    return (pendientes().exclude(pk__in=a_revisar([R.CERTIFICADO]).filter(emmac__isnull=False).values('emmac'))
            .exclude(pk__in=asociados.a_revisar([R.CERTIFICADO]).filter(emmac__isnull=False).values('emmac')))


def estadisticas(tipos):
    hoy = hoy_cordoba()
    pendientes = a_revisar(tipos)
    por_tipo = dict(pendientes.values_list('tipo').annotate(n=Count('id')))
    rechazados = esperando(tipos)
    mas_viejo = rechazados.order_by('revisado_en').first()
    eventos = (Eventos.objects.filter(fechaEvento__gte=hoy).select_related('tipo')
               .annotate(inscriptos=Count('inscripcion'),
                         sin_aprobar=Count('inscripcion', filter=Q(inscripcion__confirm_pago=False)))
               .filter(sin_aprobar__gt=0).order_by('fechaEvento'))
    return {
        'inscripciones': pendientes.values('inscripcion').distinct().count(),
        'por_tipo': [{'clave': t, 'nombre': n, 'cantidad': por_tipo.get(t, 0)}
                     for t, n in R.TIPOS if t in tipos and (por_tipo.get(t) or t not in (R.DESLINDE, R.ENTRENADOR))],
        'reenviados': pendientes.filter(estado=R.REENVIADO).count(),
        'esperando': rechazados.count(),
        'esperando_dias': (timezone.now() - mas_viejo.revisado_en).days if mas_viejo and mas_viejo.revisado_en else None,
        'eventos': [{'e': e, 'dias': (e.fechaEvento - hoy).days} for e in eventos[:4]],
    }
