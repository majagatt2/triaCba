"""EMMAC como registro propio: vencimientos, historial de cambios y sincronizacion con el carnet.

Reglas (decididas con Mariano el 17/12/2026):
- El vencimiento es un dato explicito del registro; no se recalcula desde la emision.
- Regimen nuevo del Gobierno (desde mediados de 2026): el EMMAC vence cerca del primer cumpleanios
  posterior a la emision. No es exacto (unos dias antes o despues): la fecha real esta en el QR.
  Por eso el cumpleanios es solo una estimacion y queda marcada como tal.
- Regimen anterior: emision + 365 dias.
- Todo cambio queda en EmmacCambio (quien, cuando, antes, despues, motivo).
"""
from datetime import date, timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.socio.models import Emmac, EmmacCambio

# Emisiones desde esta fecha se estiman con el cumpleanios; antes, con emision + 365.
# Mariano: "desde hace unos 4 a 6 meses" (al 17/12/2026). A confirmar la fecha exacta del cambio.
EMMAC_CUMPLE_DESDE = date(2026, 6, 1)

SIN_EMISION = date(2000, 1, 1)      # marca vieja de "EMMAC no presentado" en Asociado
ARCHIVO_FALTA = 'media/emmac/FALTA_EMMAC.png'


def _cumple_en(anio, nacimiento):
    try:
        return nacimiento.replace(year=anio)
    except ValueError:              # 29 de febrero en anio no bisiesto
        return date(anio, 2, 28)


def primer_cumple_despues(emision, nacimiento):
    """Primer cumpleanios estrictamente posterior a la emision."""
    cumple = _cumple_en(emision.year, nacimiento)
    if cumple <= emision:
        cumple = _cumple_en(emision.year + 1, nacimiento)
    return cumple


def vencimiento_sugerido(emision, nacimiento=None):
    """(fecha, fuente) estimados para una emision. None si no hay emision."""
    if not emision or emision == SIN_EMISION:
        return None, None
    if nacimiento and emision >= EMMAC_CUMPLE_DESDE:
        return primer_cumple_despues(emision, nacimiento), Emmac.FUENTE_CUMPLE
    return emision + timedelta(days=365), Emmac.FUENTE_365


def vencimiento_otro(emision):
    """Los certificados que no son EMMAC valen 1 año desde la emision."""
    return _cumple_en(emision.year + 1, emision)


def emmac_actual(persona):
    """El EMMAC vigente de la persona: el registrado mas recientemente que no fue rechazado.
    Solo EMMAC (carnet, Kempes, Anexo): los otros certificados sirven para eventos (certificado_para).
    Usa el prefetch de persona.emmacs si esta (ver con_emmac); si no, hace una consulta."""
    if persona is None:
        return None
    cache = getattr(persona, '_prefetched_objects_cache', {})
    if 'emmacs' in cache:
        regs = [e for e in cache['emmacs'] if e.rechazado_en is None and e.tipo == Emmac.TIPO_EMMAC]
        if not regs:
            return None
        return max(regs, key=lambda e: (e.registrado, e.id))
    return persona.emmacs.filter(rechazado_en__isnull=True, tipo=Emmac.TIPO_EMMAC).order_by('-registrado', '-id').first()


def certificado_para(persona, fecha, solo_emmac=False):
    """El certificado no rechazado que sigue vigente en esa fecha (el dia del evento), o None.
    Primero los verificados; despues, el registrado mas recientemente."""
    if persona is None:
        return None
    qs = persona.emmacs.filter(rechazado_en__isnull=True, vencimiento__gte=fecha)
    if solo_emmac:
        qs = qs.filter(tipo=Emmac.TIPO_EMMAC)
    return qs.order_by('-verificado', '-registrado', '-id').first()


def pendientes():
    """EMMAC que subieron los atletas y el staff todavia no reviso (lo mas viejo primero)."""
    return (Emmac.objects.filter(a_verificar=True, verificado=False, rechazado_en__isnull=True)
            .select_related('persona').order_by('registrado', 'id'))


def cantidad_pendientes():
    return Emmac.objects.filter(a_verificar=True, verificado=False, rechazado_en__isnull=True).count()


def con_emmac(queryset, campo_persona='persona'):
    """Agrega el prefetch de los EMMAC a un queryset de Asociado (o de Persona con campo_persona='')."""
    ruta = f'{campo_persona}__emmacs' if campo_persona else 'emmacs'
    return queryset.prefetch_related(ruta)


def _texto(valor):
    if valor is None:
        return ''
    if isinstance(valor, date):
        return valor.strftime('%d/%m/%Y')
    return str(valor)[:120]


@transaction.atomic
def registrar(persona, vencimiento, *, usuario=None, origen=Emmac.ORIGEN_ASOCIACION,
              fuente=Emmac.FUENTE_MANUAL, fecha_emision=None, numero='', archivo=None,
              asociado=None, detalle_origen='', motivo='', registrado=None, tipo=Emmac.TIPO_EMMAC, nombre_tipo=''):
    e = Emmac.objects.create(
        tipo=tipo, nombre_tipo='' if tipo == Emmac.TIPO_EMMAC else nombre_tipo[:60], persona=persona, asociado=asociado, fecha_emision=fecha_emision, vencimiento=vencimiento,
        fuente_vencimiento=fuente, numero=numero or '', archivo=archivo, origen=origen,
        detalle_origen=detalle_origen, creado_por=usuario, modificado_por=usuario,
        registrado=registrado or timezone.now())
    EmmacCambio.objects.create(emmac=e, usuario=usuario, campo='alta',
                               despues=f'vence {_texto(vencimiento)} ({e.get_fuente_vencimiento_display()})',
                               motivo=motivo or e.get_origen_display())
    return e


CAMPOS_EDITABLES = ('vencimiento', 'fuente_vencimiento', 'fecha_emision', 'numero', 'archivo',
                    'verificado', 'detalle_origen', 'tipo', 'nombre_tipo')


@transaction.atomic
def actualizar(emmac, *, usuario=None, motivo='', **campos):
    """Cambia los campos indicados y deja un renglon de historial por cada uno que cambio.
    Si se cambia el vencimiento sin decir la fuente, queda como 'manual'."""
    desconocidos = set(campos) - set(CAMPOS_EDITABLES)
    if desconocidos:
        raise ValueError(f'Campos no editables: {", ".join(sorted(desconocidos))}')
    if 'vencimiento' in campos and 'fuente_vencimiento' not in campos \
            and campos['vencimiento'] != emmac.vencimiento:
        campos['fuente_vencimiento'] = Emmac.FUENTE_MANUAL
    cambios = []
    for campo, nuevo in campos.items():
        antes = getattr(emmac, campo)
        if campo == 'archivo':
            antes_txt, nuevo_txt = (antes.name if antes else ''), (getattr(nuevo, 'name', nuevo) or '')
            if antes_txt == nuevo_txt:
                continue
        else:
            if antes == nuevo:
                continue
            antes_txt, nuevo_txt = _texto(antes), _texto(nuevo)
        setattr(emmac, campo, nuevo)
        cambios.append(EmmacCambio(emmac=emmac, usuario=usuario, campo=campo,
                                   antes=antes_txt, despues=nuevo_txt, motivo=motivo))
    if 'verificado' in campos and any(c.campo == 'verificado' for c in cambios):
        emmac.verificado_por = usuario if emmac.verificado else None
        emmac.verificado_en = timezone.now() if emmac.verificado else None
    if cambios:
        emmac.modificado_por = usuario
        emmac.save()
        EmmacCambio.objects.bulk_create(cambios)
        if {c.campo for c in cambios} & {'verificado', 'vencimiento', 'tipo'}:
            from apps.requisitos import servicio as requisitos
            requisitos.certificado_cambiado(emmac, usuario)     # aprueba o reabre las inscripciones que lo usan
    return cambios


def verificar(emmac, usuario, motivo='Verificado contra el certificado', vencimiento=None, avisar=True,
              tipo=None, nombre_tipo=None):
    """Verifica el certificado (y corrige el vencimiento o el tipo si se indican). Le deja un aviso al atleta."""
    if emmac.rechazado:                    # el staff cambio de opinion: se deshace el rechazo
        EmmacCambio.objects.create(emmac=emmac, usuario=usuario, campo='rechazo', antes='rechazado',
                                   despues='', motivo='Se deshizo el rechazo')
        emmac.rechazado_en, emmac.rechazado_por, emmac.motivo_rechazo = None, None, ''
        emmac.save(update_fields=['rechazado_en', 'rechazado_por', 'motivo_rechazo'])
    campos = {'verificado': True}
    if vencimiento and vencimiento != emmac.vencimiento:
        campos['vencimiento'] = vencimiento
    if tipo in dict(Emmac.TIPOS):
        campos['tipo'] = tipo
        campos['nombre_tipo'] = '' if tipo == Emmac.TIPO_EMMAC else (
            emmac.nombre_tipo if nombre_tipo is None else nombre_tipo[:60])
    cambios = actualizar(emmac, usuario=usuario, motivo=motivo, **campos)
    if avisar and emmac.a_verificar and usuario != emmac.persona:
        from apps.avisos import servicio as avisos
        texto = f'Vence el {emmac.vencimiento:%d/%m/%Y}.'
        if 'vencimiento' in campos:
            texto = f'La Asociación corrigió el vencimiento: vence el {emmac.vencimiento:%d/%m/%Y}.'
        avisos.crear(emmac.persona, avisos.TIPO_EMMAC_VERIFICADO, f'Tu {emmac.etiqueta} fue verificado', texto,
                     enlace=reverse('mis_emmac'))
    return cambios


@transaction.atomic
def quitar_verificacion(emmac, usuario, motivo):
    """Deshace una verificacion (hecha a mano o por el sistema). Si el certificado sigue vigente vuelve a
    'Certificados a verificar'; las inscripciones que lo usaban vuelven a revision. No se le avisa al atleta."""
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValueError('Hace falta el motivo.')
    if not emmac.verificado:
        return False
    actualizar(emmac, usuario=usuario, motivo=f'Se quitó la verificación: {motivo}'[:200], verificado=False)
    from apps.socio.situacion import hoy_cordoba
    if emmac.vencimiento >= hoy_cordoba() and not emmac.a_verificar:
        emmac.a_verificar = True
        emmac.save(update_fields=['a_verificar'])
    return True


def ultima_verificacion(emmac):
    """El renglon del historial de la ultima verificacion (quien, cuando, motivo y nota), o None."""
    return emmac.cambios.filter(campo='verificado', despues='True').select_related('usuario').order_by('-fecha', '-pk').first()


@transaction.atomic
def subir_atleta(persona, archivo, fecha_emision, vencimiento, *, usuario=None, detalle_origen='Desde su cuenta',
                 tipo=Emmac.TIPO_EMMAC, nombre_tipo=''):
    """EMMAC que declara el atleta (desde su cuenta o al inscribirse): queda a verificar por el staff.
    La fuente es 'cumple' si coincide con la estimacion; si no, 'declarado' (lo que dice el certificado)."""
    if tipo != Emmac.TIPO_EMMAC:                # el atleta carga la emision; el vencimiento lo calcula el sistema
        vencimiento = sugerido = vencimiento_otro(fecha_emision)
        fuente = Emmac.FUENTE_ANIO
    else:
        sugerido, fuente = vencimiento_sugerido(fecha_emision, getattr(persona, 'fechaNacimiento', None))
    fuente = fuente if sugerido == vencimiento else Emmac.FUENTE_ATLETA
    e = registrar(persona, vencimiento, usuario=usuario or persona, origen=Emmac.ORIGEN_ATLETA, fuente=fuente,
                  fecha_emision=fecha_emision, archivo=archivo, detalle_origen=detalle_origen[:80],
                  motivo='Subido por el atleta', tipo=tipo, nombre_tipo=nombre_tipo)
    e.a_verificar = True
    e.save(update_fields=['a_verificar'])
    from apps.requisitos import servicio as requisitos
    requisitos.certificado_subido(e)             # si una inscripcion esperaba el reemplazo, vuelve a la cola
    return e


@transaction.atomic
def rechazar(emmac, usuario, motivo, avisar=True):
    """Rechaza el EMMAC con motivo: deja de contar como vigente y el atleta ve el motivo para subir otro.
    Le llega un aviso en su cuenta y un email."""
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValueError('Hace falta el motivo del rechazo.')
    if emmac.rechazado:
        return False
    emmac.rechazado_en = timezone.now()
    emmac.rechazado_por = usuario
    emmac.motivo_rechazo = motivo[:200]
    emmac.verificado = False
    emmac.sin_avisar = not avisar
    emmac.modificado_por = usuario
    emmac.save()
    EmmacCambio.objects.create(emmac=emmac, usuario=usuario, campo='rechazo', despues='rechazado',
                               motivo=motivo[:200])
    from apps.requisitos import servicio as requisitos
    # si es el certificado de una inscripcion, el aviso sale de ahi (con el link para subir el reemplazo)
    ya_avisado = requisitos.certificado_rechazado(emmac, usuario, avisar=avisar)
    if avisar and not ya_avisado:
        transaction.on_commit(lambda: _avisar_rechazo(emmac))
    return True


@transaction.atomic
def avisar_rechazo(emmac, usuario):
    """Le avisa ahora de un rechazo que se hizo sin avisar. True si se le aviso."""
    emmac = Emmac.objects.select_for_update(of=('self',)).select_related('persona').get(pk=emmac.pk)
    if not emmac.rechazado or not emmac.sin_avisar:
        return False
    from apps.requisitos import servicio as requisitos
    # si es el de una inscripcion o un alta, el aviso sale de ahi (con el link para subir el reemplazo)
    pedidos = [requisitos.avisar(r, usuario) for r in emmac.requisitos.filter(estado='rechazado', sin_avisar=True)]
    emmac.sin_avisar = False
    emmac.save(update_fields=['sin_avisar'])
    if not any(pedidos):
        transaction.on_commit(lambda: _avisar_rechazo(emmac))
    return True


def _avisar_rechazo(emmac):
    from apps.avisos import servicio as avisos
    from apps.registro.correo import enviar_html
    from django.conf import settings
    persona = emmac.persona
    enlace = reverse('mis_emmac')
    avisos.crear(persona, avisos.TIPO_EMMAC_RECHAZADO, f'Tu {emmac.etiqueta} fue rechazado',
                 f'Motivo: {emmac.motivo_rechazo}. Subí uno nuevo desde "Certificaciones médicas".', enlace=enlace)
    base = getattr(settings, 'SITIO_URL', 'https://portal.triatloncordoba.org').rstrip('/')
    enviar_html(f'Tu {emmac.etiqueta} fue rechazado: subí uno nuevo', 'email/emmac_rechazado.html',
                {'persona': persona, 'emmac': emmac, 'url': base + enlace}, [persona.email])


def linea_de_tiempo(emmac):
    """Historial para el atleta: presentado, verificado, rechazado, modificado (sin nombres del staff)."""
    salida = []
    for c in sorted(emmac.cambios.all(), key=lambda c: (c.fecha, c.pk)):
        if c.campo == 'alta':
            texto = 'Presentado'
        elif c.campo == 'verificado':
            texto = 'Verificado por la Asociación' if c.despues == 'True' else 'Volvió a revisión'
        elif c.campo == 'rechazo':
            texto = f'Rechazado: {c.motivo}' if c.despues else 'Se deshizo el rechazo'
        elif c.campo == 'vencimiento':
            texto = f'Modificado: el vencimiento pasó del {c.antes} al {c.despues}'
        elif c.campo == 'tipo':
            texto = 'Modificado: tipo de certificado'
        else:
            continue
        salida.append({'fecha': c.fecha, 'texto': texto})
    return salida


def desde_asociado(asociado, usuario=None):
    """Sincroniza el EMMAC declarado en un carnet (alta, renovacion o edicion en el admin).
    - Sin emision valida: no hace nada.
    - Si la persona ya tiene un EMMAC con esa emision: no crea otro (renovar con el mismo EMMAC).
    - Si este carnet ya tenia su EMMAC y cambio la emision: lo actualiza; el vencimiento se
      recalcula solo si era estimado (uno leido del QR o cargado a mano no se pisa).
    - Si no: crea uno nuevo con el vencimiento estimado."""
    emision = asociado.fecha_emision_emmac
    if isinstance(emision, str):
        emision = date.fromisoformat(emision)
    if not emision or emision == SIN_EMISION or not asociado.persona_id:
        return None
    persona = asociado.persona
    if persona.emmacs.filter(fecha_emision=emision, tipo=Emmac.TIPO_EMMAC).exists():
        return None
    nacimiento = getattr(persona, 'fechaNacimiento', None)
    vence, fuente = vencimiento_sugerido(emision, nacimiento)
    archivo = asociado.emmac_file.name if asociado.emmac_file and asociado.emmac_file.name != ARCHIVO_FALTA else None
    numero = '' if asociado.numero_emmac in (None, 's/d') else asociado.numero_emmac

    propio = asociado.emmacs.order_by('-registrado', '-id').first() if asociado.pk else None
    if propio:
        campos = {'fecha_emision': emision}
        if propio.vencimiento_estimado:
            campos.update(vencimiento=vence, fuente_vencimiento=fuente)
        if archivo:
            campos['archivo'] = archivo
        actualizar(propio, usuario=usuario, motivo='Cambio de emisión en el carnet', **campos)
        return propio
    origen = Emmac.ORIGEN_ASOCIACION if (usuario and usuario.is_staff and usuario != persona) else Emmac.ORIGEN_ATLETA
    return registrar(persona, vence, usuario=usuario, origen=origen, fuente=fuente, fecha_emision=emision,
                     numero=numero, archivo=archivo, asociado=asociado, motivo='Declarado en el carnet')
