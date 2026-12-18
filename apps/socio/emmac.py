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


def emmac_actual(persona):
    """El EMMAC vigente de la persona: el registrado mas recientemente que no fue rechazado.
    Usa el prefetch de persona.emmacs si esta (ver con_emmac); si no, hace una consulta."""
    if persona is None:
        return None
    cache = getattr(persona, '_prefetched_objects_cache', {})
    if 'emmacs' in cache:
        regs = [e for e in cache['emmacs'] if e.rechazado_en is None]
        if not regs:
            return None
        return max(regs, key=lambda e: (e.registrado, e.id))
    return persona.emmacs.filter(rechazado_en__isnull=True).order_by('-registrado', '-id').first()


def emmac_vigente_al(persona, fecha):
    """El EMMAC actual si sigue vigente en esa fecha (por ejemplo, el dia del evento); si no, None."""
    e = emmac_actual(persona)
    return e if e and e.vencimiento >= fecha else None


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
              asociado=None, detalle_origen='', motivo='', registrado=None):
    e = Emmac.objects.create(
        persona=persona, asociado=asociado, fecha_emision=fecha_emision, vencimiento=vencimiento,
        fuente_vencimiento=fuente, numero=numero or '', archivo=archivo, origen=origen,
        detalle_origen=detalle_origen, creado_por=usuario, modificado_por=usuario,
        registrado=registrado or timezone.now())
    EmmacCambio.objects.create(emmac=e, usuario=usuario, campo='alta',
                               despues=f'vence {_texto(vencimiento)} ({e.get_fuente_vencimiento_display()})',
                               motivo=motivo or e.get_origen_display())
    return e


CAMPOS_EDITABLES = ('vencimiento', 'fuente_vencimiento', 'fecha_emision', 'numero', 'archivo',
                    'verificado', 'detalle_origen')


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
    return cambios


def verificar(emmac, usuario, motivo='Verificado contra el certificado', vencimiento=None, avisar=True):
    """Verifica el EMMAC (y corrige el vencimiento si se indica). Le deja un aviso al atleta."""
    if emmac.rechazado:                    # el staff cambio de opinion: se deshace el rechazo
        EmmacCambio.objects.create(emmac=emmac, usuario=usuario, campo='rechazo', antes='rechazado',
                                   despues='', motivo='Se deshizo el rechazo')
        emmac.rechazado_en, emmac.rechazado_por, emmac.motivo_rechazo = None, None, ''
        emmac.save(update_fields=['rechazado_en', 'rechazado_por', 'motivo_rechazo'])
    campos = {'verificado': True}
    if vencimiento and vencimiento != emmac.vencimiento:
        campos['vencimiento'] = vencimiento
    cambios = actualizar(emmac, usuario=usuario, motivo=motivo, **campos)
    if avisar and emmac.a_verificar and usuario != emmac.persona:
        from apps.avisos import servicio as avisos
        texto = f'Vence el {emmac.vencimiento:%d/%m/%Y}.'
        if 'vencimiento' in campos:
            texto = f'La Asociación corrigió el vencimiento: vence el {emmac.vencimiento:%d/%m/%Y}.'
        avisos.crear(emmac.persona, avisos.TIPO_EMMAC_VERIFICADO, 'Tu EMMAC fue verificado', texto,
                     enlace=reverse('mis_emmac'))
    return cambios


@transaction.atomic
def subir_atleta(persona, archivo, fecha_emision, vencimiento, *, usuario=None, detalle_origen='Desde su cuenta'):
    """EMMAC que declara el atleta (desde su cuenta o al inscribirse): queda a verificar por el staff.
    La fuente es 'cumple' si coincide con la estimacion; si no, 'declarado' (lo que dice el certificado)."""
    sugerido, fuente = vencimiento_sugerido(fecha_emision, getattr(persona, 'fechaNacimiento', None))
    fuente = fuente if sugerido == vencimiento else Emmac.FUENTE_ATLETA
    e = registrar(persona, vencimiento, usuario=usuario or persona, origen=Emmac.ORIGEN_ATLETA, fuente=fuente,
                  fecha_emision=fecha_emision, archivo=archivo, detalle_origen=detalle_origen[:80],
                  motivo='Subido por el atleta')
    e.a_verificar = True
    e.save(update_fields=['a_verificar'])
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
    emmac.modificado_por = usuario
    emmac.save()
    EmmacCambio.objects.create(emmac=emmac, usuario=usuario, campo='rechazo', despues='rechazado',
                               motivo=motivo[:200])
    if avisar:
        transaction.on_commit(lambda: _avisar_rechazo(emmac))
    return True


def _avisar_rechazo(emmac):
    from apps.avisos import servicio as avisos
    from apps.registro.correo import enviar_html
    from django.conf import settings
    persona = emmac.persona
    enlace = reverse('mis_emmac')
    avisos.crear(persona, avisos.TIPO_EMMAC_RECHAZADO, 'Tu EMMAC fue rechazado',
                 f'Motivo: {emmac.motivo_rechazo}. Subí uno nuevo desde "Mis certificados médicos".', enlace=enlace)
    base = getattr(settings, 'SITIO_URL', 'https://portal.triatloncordoba.org').rstrip('/')
    enviar_html('Tu EMMAC fue rechazado: subí uno nuevo', 'email/emmac_rechazado.html',
                {'persona': persona, 'emmac': emmac, 'url': base + enlace}, [persona.email])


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
    if persona.emmacs.filter(fecha_emision=emision).exists():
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
