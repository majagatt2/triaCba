from logging import PlaceHolder
from django.db import models
from django.utils import timezone
from datetime import datetime, date, timedelta
from ckeditor.fields import RichTextField
#from apps.registro.models import AsociadoCosto, AsociadoFormasPago, AsociadoTipo , EntrenadoresKempe
from apps.usuarios.models import Persona
from apps.registro.validators import validate_field_size



# Create your models here.
class AsociadoTipo(models.Model):
    tipoAsociado = models.CharField(max_length=40)
    duracion = models.IntegerField(default=365)
    acceso_kempes = models.BooleanField('Con acceso al Kempes', default=False,
                                        help_text='Para pasar a esta condición se exige EMMAC vigente y entrenador.')

    def __str__(self):
        return f"{self.tipoAsociado}"


class AsociadoFormasPago(models.Model):
    formaPago = models.CharField(max_length=40)

    def __str__(self):
        return f"{self.formaPago}"


class AsociadoCosto(models.Model):
    tipoSocio = models.ForeignKey(AsociadoTipo, default=1,on_delete=models.CASCADE, null=True)
    formaPago = models.ForeignKey(
        AsociadoFormasPago, default=1, on_delete=models.CASCADE, null=True)
    precio = models.IntegerField()

    def __str__(self):
        return f"{self.tipoSocio} - {self.formaPago} - $ {self.precio}"
    # def get_tipoSocios(self):
    #     return ",".join([str(p) for p in self.tipoSocio.all()])

    # def get_formaPago(self):
    #     return ",".join([str(p) for p in self.formaPago.all()])


class EntrenamientoTurno(models.Model):
    nombre = models.CharField(max_length=8)
    cupo_turno = models.IntegerField()
    desde = models.TimeField()
    hasta = models.TimeField()

    def __str__(self):
        return f"{self.nombre}"


class EntrenadoresKempe(models.Model):
    nombre = models.CharField(max_length=40)
    cupo_entrenador = models.IntegerField(null=True, blank=True)
    turno = models.ForeignKey(EntrenamientoTurno, on_delete=models.CASCADE)
    mail = models.EmailField(null=True, blank=True)
    telefono = models.IntegerField(default=0, null=True, blank=True)
    fecha_nacimiento = models.DateField(null=True, blank=True)
    dni = models.IntegerField(null=True, blank=True)
    nacionalidad = models.CharField(max_length=12, default='Argentina')
    observacion = models.CharField(max_length=50, null=True, blank=True)
    habilitado = models.BooleanField(default=False)
    seguro = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.nombre}"

class AsociadoRequisitos(models.Model)    :
    requisitos = RichTextField()

    def __str__(self):
        return f"{self.requisitos}"



class Asociado(models.Model):
    persona = models.ForeignKey(Persona, null=True, blank=True, on_delete=models.CASCADE)
    fecha = models.DateField(auto_now_add=True)
    tipoAsociado = models.ForeignKey(
        AsociadoTipo, null=False, blank=False, on_delete=models.CASCADE , verbose_name='Tipo asociado')
    fecha_emision_emmac = models.DateField(auto_now=False, null = True ,
                                           blank=True)  # default=date(2000, 1, 1)
    emmac_file = models.FileField(
        upload_to='media/emmac', null=True, blank=False, default="media/emmac/FALTA_EMMAC.png", validators=[validate_field_size])
    numero_emmac = models.CharField(
        ("numero Emmac"), max_length=10, default='s/d', blank=True)
    obra_social = models.CharField(max_length=60, null=False, blank=False)
    con_entrenador = models.CharField(
        max_length=2, choices=[('1', 'SI'), ('2', 'NO')], default=2)
    entrenador = models.ForeignKey(EntrenadoresKempe, on_delete=models.CASCADE, null=False,blank=False, default=12, verbose_name='Entrenador Kempes')
    responsable_tutor = models.CharField(max_length=40, null=True, blank=True,default='', help_text="campos obligatorios en caso de ser menor de 18 años")
    relacion_legal = models.CharField(
        max_length=2, choices=[('1', 'Madre'), ('2', 'Padre'), ('3', 'Tutor Legal')], default='1', help_text="campo obligatorios en caso de ser menor de 18 años", blank=True)
    dni_responsable = models.IntegerField(
        null=True, blank=True, help_text="campo obligatorios en caso de ser menor de 18 años")
    mail_responsable = models.EmailField(
        null=True, blank=True, help_text="campo obligatorios en caso de ser menor de 18 años")
    telefono_responsable = models.CharField(
        max_length=30,
        blank=True, null=True, help_text="campo obligatorios en caso de ser menor de 18 años")
    estado = models.BooleanField(default=False)
    asiste = models.BooleanField(default=False)
    # Inicio del periodo asociativo. Si se renueva antes de vencer, arranca el dia siguiente al
    # vencimiento anterior; si no, el dia del pago. Vacio en los registros viejos: se usa "fecha".
    inicio = models.DateField('Inicio del período', null=True, blank=True,
                              help_text='Desde cuándo cuenta el año asociativo. Vacío = fecha de alta.')
    recordatorio_enviado = models.DateTimeField('Recordatorio de vencimiento enviado', null=True, blank=True)




    def __str__(self):
        return f"{self.persona}"

    @property
    def inst_emmac_file(self):
        if self.emmac_file :
            return self.emmac_file.url
        return ''

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # el EMMAC declarado en el carnet pasa al registro propio (apps/socio/emmac.py).
        # Quien lo carga: la vista o el admin lo dejan en _usuario_emmac antes de guardar.
        from apps.socio.emmac import desde_asociado
        desde_asociado(self, usuario=getattr(self, '_usuario_emmac', None))

    @property
    def emmac_actual(self):
        """El EMMAC vigente de la persona (registro propio). None si nunca se cargo uno."""
        from apps.socio.emmac import emmac_actual
        return emmac_actual(self.persona) if self.persona_id else None

    @property
    def get_vencimiento_emmac(self):
        e = self.emmac_actual
        if e:
            return e.vencimiento
        # Sin registro ni fecha de emision se toma como vencido (antes la pagina daba error 500)
        if not self.fecha_emision_emmac:
            return date(2000, 1, 1)
        vencimiento = self.fecha_emision_emmac + timedelta(days=365)
        return vencimiento

    @property
    def get_emmac_no_presentado(self):
        if self.emmac_actual:
            return False
        if self.fecha_emision_emmac == date(2000,1,1):
            return True


    @property
    def get_sit_emmac(self):
        if date.today() > self.get_vencimiento_emmac:
            return False
        else:
            return True

    @property
    def inicio_periodo(self):
        return self.inicio or self.fecha

    @property
    def get_vencimiento(self):
        vencimiento = self.inicio_periodo + timedelta(days=self.tipoAsociado.duracion)
        return vencimiento


    @property
    def get_vigente(self):
        hoy = date.today()
        if self.get_vencimiento < hoy:
            return False
        else:
            return True

   # @property
    # def vigentes(self):
    #     cantidad = 0
    #     if self.get_vigente:
    #         cantidad += 1
    #     return cantidad


    @property
    def dias_vencer(self):
        if self.get_vencimiento >= date.today():
            self.estado=True
        else:
            self.estado=False
        return self.estado



    @property
    def get_estado(self):
        if self.dias_vencer and self.estado and self.get_sit_emmac:
            self.estado = True
        else:
           self.estado = False
        return self.estado


    @property
    def situacion(self):
        """(texto, clase css) de la situacion del socio, sin modificar nada (get_estado y dias_vencer
        cambian self.estado al calcular). Para las listas de Administracion."""
        carnet_ok = self.get_vigente
        emmac_ok = self.get_sit_emmac
        if carnet_ok and emmac_ok:
            return 'Activo', 'estado-acreditado'
        if carnet_ok:
            return 'EMMAC vencido', 'estado-aprobado'
        if emmac_ok:
            return 'Carnet vencido', 'estado-pendiente'
        return 'Carnet y EMMAC vencidos', 'estado-pendiente'

    @property
    def fecha_actual(self):
        fecha_hora = datetime.now()
        return fecha_hora

    @property
    def get_edad_persona(self):
        edad = self.persona.get_edad
        return edad







class AsociadoPagos(models.Model):
    personaAsociada = models.ForeignKey(Persona, null=True, blank=True,
                                 on_delete=models.CASCADE, verbose_name='Persona Asociada')
    opcionElegida = models.ForeignKey(
        AsociadoCosto, null=True, blank=True, on_delete=models.CASCADE, verbose_name="Forma:")

    tipoAsociadoPago = models.CharField(
        max_length=40,  blank=True, null=True, verbose_name="Tipo:")
    formaPago = models.CharField(
        max_length=40,  blank=True, null=True, verbose_name="Forma pago:")
    montoDebeAbonar = models.IntegerField(
        null=True, blank=True, verbose_name="Monto debe abonar:")
    montoAbonado = models.IntegerField(("Monto Abonado"),null=True)
    comentario = models.CharField(
        ("Comentarios"), max_length=150, null=True, blank=True)
    fechaPago = models.DateField(verbose_name="Fecha pago")
    comprobPago = models.FileField(
        upload_to='media/pagos', null=True, default="comprobante de Pago", verbose_name="comprobante", validators=[validate_field_size])
    confirm_pago = models.BooleanField(default=False)
    monto_leido = models.IntegerField('Monto leído del comprobante', null=True, blank=True,
                                      help_text='Lo lee el sistema al subirlo (apps/socio/lector_comprobante.py). Vacío = no se pudo leer.')


    class Meta:
        ordering = ['fechaPago',]


    def estado_pagos(self):
        if self.confirm_pago == False:
            return 'Revisar'
        else:
            return 'ok'


    def get_diferencia(self):
        # montos vacios cuentan como 0 (antes un pago sin monto rompia la lista con error 500)
        dif = (self.montoDebeAbonar or 0) - (self.montoAbonado or 0)
        return dif

    def siAsociado(self):
        estado = False
        asociado = Asociado.objects.all()
        for a in asociado:
            if a.persona == self.personaAsociada:
                if a.estado == True:
                    estado = True
                else:
                    estado = False
        return estado






# ---------------------------------------------------------------------------------------------
# EMMAC como registro propio (17/12/2026). Antes solo existia Asociado.fecha_emision_emmac y el
# vencimiento se calculaba como emision + 365. Desde 2026 el EMMAC nuevo vence cerca del primer
# cumpleanios posterior a la emision (no exacto: la fecha real esta en el QR del certificado).
# Cada registro guarda su vencimiento explicito, de donde salio, y un historial de cambios.
# Es dato de salud: solo staff.
# ---------------------------------------------------------------------------------------------
class Emmac(models.Model):
    ORIGEN_ATLETA = 'atleta'
    ORIGEN_ASOCIACION = 'asociacion'
    ORIGEN_FORMULARIO = 'formulario'
    ORIGEN_MIGRACION = 'migracion'
    ORIGENES = [
        (ORIGEN_ATLETA, 'Lo subió el atleta'),
        (ORIGEN_ASOCIACION, 'Lo cargó la Asociación'),
        (ORIGEN_FORMULARIO, 'Formulario de la Asociación (sin comprobante)'),
        (ORIGEN_MIGRACION, 'Migrado del carnet (emisión + 365)'),
    ]
    FUENTE_QR = 'qr'
    FUENTE_CUMPLE = 'cumple'
    FUENTE_365 = '365'
    FUENTE_FORMULARIO = 'formulario'
    FUENTE_MANUAL = 'manual'
    FUENTE_ATLETA = 'declarado'
    FUENTE_ANIO = 'anio'
    FUENTES_VENCIMIENTO = [
        (FUENTE_QR, 'Leído del QR del certificado'),
        (FUENTE_CUMPLE, 'Estimado: primer cumpleaños después de la emisión'),
        (FUENTE_365, 'Estimado: emisión + 365 días (régimen anterior)'),
        (FUENTE_FORMULARIO, 'Declarado en formulario de la Asociación'),
        (FUENTE_MANUAL, 'Cargado o corregido a mano por el staff'),
        (FUENTE_ATLETA, 'Declarado por el atleta (lo que dice su certificado)'),
        (FUENTE_ANIO, 'Calculado: emisión + 1 año (certificado que no es EMMAC)'),
    ]
    # Tipo de certificado (20/12/2026): para el Kempes vale solo el EMMAC; para los eventos, cualquiera
    # (cada evento lo define). Los dos van en este mismo historial de la persona.
    TIPO_EMMAC = 'emmac'
    TIPO_OTRO = 'otro'
    TIPOS = [(TIPO_EMMAC, 'EMMAC'), (TIPO_OTRO, 'Otro certificado médico')]

    persona = models.ForeignKey(Persona, on_delete=models.CASCADE, related_name='emmacs')
    tipo = models.CharField('Tipo de certificado', max_length=6, choices=TIPOS, default=TIPO_EMMAC)
    nombre_tipo = models.CharField('Qué certificado es', max_length=60, blank=True, default='',
                                   help_text='Solo si no es EMMAC. Ej: médico particular, oficial de otra provincia.')
    asociado = models.ForeignKey(Asociado, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='emmacs', help_text='Carnet con el que se presentó, si corresponde.')
    fecha_emision = models.DateField('Emisión', null=True, blank=True)
    vencimiento = models.DateField('Vencimiento')
    fuente_vencimiento = models.CharField('De dónde sale el vencimiento', max_length=12,
                                          choices=FUENTES_VENCIMIENTO, default=FUENTE_MANUAL)
    numero = models.CharField('Número', max_length=30, blank=True, default='')
    archivo = models.FileField(upload_to='media/emmac', null=True, blank=True, validators=[validate_field_size])
    origen = models.CharField(max_length=12, choices=ORIGENES, default=ORIGEN_ASOCIACION)
    detalle_origen = models.CharField(max_length=80, blank=True, default='',
                                      help_text='Por ejemplo: "Formulario Asociación 12/2026".')
    verificado = models.BooleanField('Verificado por el staff', default=False)
    verificado_por = models.ForeignKey(Persona, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    verificado_en = models.DateTimeField(null=True, blank=True)
    # Revision del staff (18/12/2026): lo que sube el atleta desde su cuenta o en una inscripcion
    # queda "a verificar" hasta que alguien del staff lo verifica o lo rechaza con motivo.
    a_verificar = models.BooleanField('Pendiente de revisión', default=False,
                                      help_text='Lo subió el atleta y el staff todavía no lo revisó.')
    rechazado_en = models.DateTimeField(null=True, blank=True)
    rechazado_por = models.ForeignKey(Persona, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    motivo_rechazo = models.CharField('Motivo del rechazo', max_length=200, blank=True, default='')
    sin_avisar = models.BooleanField('Rechazado sin avisarle', default=False,
                                     help_text='Quien lo rechazó eligió no avisarle. Se le puede avisar después.')
    registrado = models.DateTimeField('Registrado', default=timezone.now,
                                      help_text='Ordena los EMMAC de la persona: el más reciente es el vigente.')
    creado_por = models.ForeignKey(Persona, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    modificado_por = models.ForeignKey(Persona, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    modificado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'EMMAC'
        verbose_name_plural = 'EMMAC'
        ordering = ['-registrado', '-id']

    def __str__(self):
        return f"{self.etiqueta} {self.persona} vence {self.vencimiento:%d/%m/%Y}"

    @property
    def es_emmac(self):
        return self.tipo == self.TIPO_EMMAC

    @property
    def etiqueta(self):
        return 'EMMAC' if self.es_emmac else 'Certificado médico'

    @property
    def etiqueta_larga(self):
        return self.etiqueta + (f' ({self.nombre_tipo})' if self.nombre_tipo and not self.es_emmac else '')

    @property
    def vigente(self):
        return self.vencimiento >= date.today()

    @property
    def tiene_comprobante(self):
        return bool(self.archivo)

    FUENTES_CORTAS = {FUENTE_QR: 'QR', FUENTE_CUMPLE: 'Estimado (cumpleaños)', FUENTE_365: 'Estimado (+365)',
                      FUENTE_FORMULARIO: 'Formulario', FUENTE_MANUAL: 'Manual', FUENTE_ATLETA: 'Declarado por el atleta',
                      FUENTE_ANIO: 'Emisión + 1 año'}

    DIAS_VENCE_PRONTO = 30

    @property
    def rechazado(self):
        return self.rechazado_en is not None

    @property
    def pendiente(self):
        """Lo subio el atleta y el staff todavia no lo verifico ni lo rechazo."""
        return self.a_verificar and not self.verificado and not self.rechazado

    @property
    def revision(self):
        if self.rechazado:
            return 'rechazado'
        if self.verificado:
            return 'verificado'
        return 'pendiente' if self.a_verificar else ''

    @property
    def dias_para_vencer(self):
        from apps.socio.situacion import hoy_cordoba
        return (self.vencimiento - hoy_cordoba()).days

    @property
    def vigencia(self):
        """'vigente', 'vence_pronto' o 'vencido' (con la fecha de Cordoba)."""
        d = self.dias_para_vencer
        if d < 0:
            return 'vencido'
        return 'vence_pronto' if d <= self.DIAS_VENCE_PRONTO else 'vigente'

    @property
    def fuente_corta(self):
        return self.FUENTES_CORTAS.get(self.fuente_vencimiento, self.fuente_vencimiento)

    @property
    def vencimiento_estimado(self):
        return self.fuente_vencimiento in (self.FUENTE_CUMPLE, self.FUENTE_365)


class EmmacCambio(models.Model):
    """Historial: quién cambió qué dato de un EMMAC y cuándo."""
    emmac = models.ForeignKey(Emmac, on_delete=models.CASCADE, related_name='cambios')
    fecha = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(Persona, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    campo = models.CharField(max_length=40)
    antes = models.CharField(max_length=120, blank=True, default='')
    despues = models.CharField(max_length=120, blank=True, default='')
    motivo = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        verbose_name = 'cambio de EMMAC'
        verbose_name_plural = 'cambios de EMMAC'
        ordering = ['-fecha', '-id']

    def __str__(self):
        return f"{self.campo}: {self.antes} → {self.despues}"


# ---------------------------------------------------------------------------------------------
# Anexo I de la Agencia Cordoba Deportes (pileta del Kempes): nomina por entrenador (17/12/2026).
# La lista la arma la regla (carnet vigente y aprobado + EMMAC vigente + entrenador asignado);
# el staff puede incluir o excluir a alguien con motivo. Ver apps/socio/anexo.py
# ---------------------------------------------------------------------------------------------
class AnexoAjuste(models.Model):
    persona = models.ForeignKey(Persona, on_delete=models.CASCADE, related_name='ajustes_anexo')
    incluir = models.BooleanField(help_text='Sí: va en el Anexo aunque no cumpla la regla. No: no va aunque la cumpla.')
    motivo = models.CharField(max_length=200)
    activo = models.BooleanField(default=True, help_text='Al quitar el ajuste queda inactivo (historial).')
    usuario = models.ForeignKey(Persona, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'ajuste del Anexo Agencia'
        verbose_name_plural = 'ajustes del Anexo Agencia'
        ordering = ['-fecha', '-id']

    def __str__(self):
        return f"{self.persona}: {'incluir' if self.incluir else 'excluir'} ({self.motivo})"


class AnexoConfig(models.Model):
    """Encabezado fijo del Anexo (un solo registro, editable en el admin)."""
    entidad = models.CharField(max_length=120, default='ASOCIACIÓN CORDOBESA DE TRIATLÓN Y DUATLÓN - ASOCIACIÓN CIVIL')
    domicilio = models.CharField(max_length=120, default='POLO DEPORTIVO KEMPES')
    telefono = models.CharField(max_length=40, default='3541400454')
    contacto_emergencia = models.CharField('Contacto en caso de emergencia', max_length=80, default='Alejandro Contreras')
    telefono_emergencia = models.CharField('Teléfono de emergencia', max_length=40, default='3541400454')

    class Meta:
        verbose_name = 'encabezado del Anexo Agencia'
        verbose_name_plural = 'encabezado del Anexo Agencia'

    def __str__(self):
        return 'Encabezado del Anexo Agencia'

    @classmethod
    def actual(cls):
        return cls.objects.order_by('id').first() or cls.objects.create()


# ---------------------------------------------------------------------------------------------
# Cambio de condicion asociativa (24/12/2026, triacba/cambio-condicion-asociativa.md). Antes se pedia
# declarando un pago de $ 1. Ver apps/socio/condicion.py.
# ---------------------------------------------------------------------------------------------
class CambioCondicion(models.Model):
    PENDIENTE, RECHAZADO, APROBADO, CANCELADO = 'pendiente', 'rechazado', 'aprobado', 'cancelado'
    ESTADOS = [(PENDIENTE, 'A revisar'), (RECHAZADO, 'Rechazado: esperando al asociado'), (APROBADO, 'Aprobado'), (CANCELADO, 'Cancelado')]
    ABIERTOS = (PENDIENTE, RECHAZADO)

    persona = models.ForeignKey(Persona, on_delete=models.CASCADE, related_name='cambios_condicion')
    asociado = models.ForeignKey(Asociado, on_delete=models.CASCADE, related_name='cambios_condicion', verbose_name='Carnet')
    tipo_anterior = models.ForeignKey(AsociadoTipo, on_delete=models.PROTECT, related_name='+')
    tipo_nuevo = models.ForeignKey(AsociadoTipo, on_delete=models.PROTECT, related_name='+')
    precio_anterior = models.IntegerField(default=0)
    precio_nuevo = models.IntegerField(default=0)
    diferencia = models.IntegerField(default=0, help_text='Lo que cuesta de más la condición nueva. Si es más barata, 0: no hay devolución.')
    bonificacion = models.PositiveIntegerField('Bonificación', default=0)
    bonificacion_motivo = models.CharField('Motivo de la bonificación', max_length=150, blank=True, default='')
    entrenador = models.ForeignKey(EntrenadoresKempe, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    comentario = models.CharField(max_length=200, blank=True, default='')
    pago = models.OneToOneField(AsociadoPagos, null=True, blank=True, on_delete=models.SET_NULL, related_name='cambio_condicion')
    estado = models.CharField(max_length=10, choices=ESTADOS, default=PENDIENTE, db_index=True)
    motivo_rechazo = models.CharField(max_length=200, blank=True, default='')
    sin_avisar = models.BooleanField('Rechazado sin avisarle', default=False,
                                     help_text='Quien lo rechazó eligió no avisarle. Se le puede avisar después.')
    resuelto_por = models.ForeignKey(Persona, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    resuelto_en = models.DateTimeField(null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Cambio de condición asociativa'
        verbose_name_plural = 'Cambios de condición asociativa'
        ordering = ['-creado']
        constraints = [models.UniqueConstraint(fields=['persona'], condition=models.Q(estado__in=('pendiente', 'rechazado')),
                                               name='un_cambio_de_condicion_abierto')]

    def __str__(self):
        return f'{self.persona}: {self.tipo_anterior} → {self.tipo_nuevo}'

    @property
    def a_pagar(self):
        return max(self.diferencia - self.bonificacion, 0)

    @property
    def pagado(self):
        return (self.pago.montoAbonado or 0) if self.pago_id else 0

    @property
    def falta_pagar(self):
        return max(self.a_pagar - self.pagado, 0)
