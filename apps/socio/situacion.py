"""
Situacion asociativa de una persona: que carnet vale hoy, si esta por vencer, si ya renovo,
si es alumno activo de la Escuela, y desde cuando empieza un periodo nuevo.

Lo usan el menu del atleta, el carnet, el formulario de asociarse/renovar, el recordatorio
automatico y la lista "Asociados a vencer" de Administracion.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional


DIAS_AVISO_RENOVACION = 15
TIPO_ESCUELA_ID = 5          # el mismo que usa el grupo "Escuela" del modulo de emails


def es_tipo_escuela(tipo):
    return bool(tipo) and (tipo.pk == TIPO_ESCUELA_ID or 'escuela' in (tipo.tipoAsociado or '').lower())


@dataclass
class Situacion:
    """estado: 'nunca' | 'vigente' | 'por_vencer' | 'vencido'"""
    estado: str
    actual: Optional[object] = None          # el carnet que vale hoy (o el ultimo, si vencio)
    renovacion: Optional[object] = None      # un periodo nuevo ya cargado que empieza mas adelante
    vencimiento: Optional[date] = None
    dias: Optional[int] = None               # dias que faltan para vencer (negativo: hace cuanto vencio)
    carnets: list = field(default_factory=list)

    @property
    def es_socio(self):
        return self.estado in ('vigente', 'por_vencer')

    @property
    def aprobado(self):
        return bool(self.actual and self.actual.estado)

    @property
    def mostrar_renovar(self):
        """Renovar aparece desde 15 dias antes del vencimiento (y si ya vencio), salvo que ya haya renovado."""
        return self.estado in ('por_vencer', 'vencido') and not self.renovacion

    @property
    def mostrar_asociarme(self):
        return self.estado == 'nunca'

    @property
    def emmac_vencido(self):
        a = self.actual
        return bool(a and self.es_socio and ((not a.fecha_emision_emmac and not a.emmac_actual) or not a.get_sit_emmac))

    @property
    def alumno_escuela(self):
        a = self.actual
        return bool(a and self.es_socio and a.asiste and es_tipo_escuela(a.tipoAsociado))


def hoy_cordoba():
    from apps.inscripcion.models import hoy_cordoba as hoy
    return hoy()


def situacion_de(persona, hoy=None):
    from apps.socio.models import Asociado
    hoy = hoy or hoy_cordoba()
    if not getattr(persona, 'pk', None):
        return Situacion('nunca')
    carnets = list(Asociado.objects.filter(persona=persona).select_related('tipoAsociado').order_by('id'))
    for c in carnets:
        c.persona = persona          # evita volver a leer la persona (el EMMAC se busca por ella)
    if not carnets:
        return Situacion('nunca')
    ultimo = carnets[-1]
    actual, renovacion = ultimo, None
    if ultimo.inicio_periodo > hoy and len(carnets) > 1:
        # renovo antes de tiempo: hasta que empiece el nuevo periodo vale el anterior
        actual, renovacion = carnets[-2], ultimo
    dias_actual = (actual.get_vencimiento - hoy).days
    if renovacion:
        estado = 'vigente'
    elif dias_actual < 0:
        estado = 'vencido'
    elif dias_actual <= DIAS_AVISO_RENOVACION:
        estado = 'por_vencer'
    else:
        estado = 'vigente'
    return Situacion(estado, actual, renovacion, actual.get_vencimiento, dias_actual, carnets)


def inicio_nuevo_periodo(persona, fecha_pago, menos=None):
    """Si renueva antes de que venza su periodo, el nuevo empieza el dia siguiente al vencimiento.
    Si ya habia vencido (o nunca fue socio), empieza el dia del pago.
    menos: el pk de un carnet que no se tiene en cuenta (el mismo pedido, cuando se corrige su pago)."""
    from apps.socio.models import Asociado
    anteriores = Asociado.objects.filter(persona=persona).exclude(pk=menos).select_related('tipoAsociado')
    if not anteriores:
        return fecha_pago
    ultimo_vencimiento = max(a.get_vencimiento for a in anteriores)
    return max(ultimo_vencimiento + timedelta(days=1), fecha_pago)
