"""
Tesoreria de la Asociacion: cuentas (bancos, Mercado Pago, cajas de efectivo por persona),
movimientos y transferencias entre cuentas.

Reemplaza la hoja CAJA de "MOVIMIENTO CAJA Y BANCO" + la app de AppSheet. Reglas principales:
- Cada movimiento tiene UN importe con signo: positivo = ingreso, negativo = egreso.
- Categoria, gestion y unidad se eligen de listas (antes se escribian a mano y habia
  "Cuota asociativa" escrita de 3 formas).
- Una transferencia entre cuentas (ej. retiro de Mercado Pago para la caja de Ale) es UNA
  operacion que crea las dos patas juntas: no se puede cargar una sin la otra.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models, transaction
from django.db.models import Sum


class Cuenta(models.Model):
    BANCO, BILLETERA, CAJA = 'banco', 'billetera', 'caja'
    TIPOS = [(BANCO, 'Banco'), (BILLETERA, 'Billetera virtual'), (CAJA, 'Caja de efectivo')]

    nombre = models.CharField(max_length=60, unique=True)
    tipo = models.CharField(max_length=12, choices=TIPOS)
    responsable = models.CharField('Responsable (cajas)', max_length=80, blank=True,
                                   help_text='Quién tiene el efectivo de esta caja.')
    nombre_en_planilla = models.CharField(
        max_length=200, blank=True,
        help_text='Cómo figuraba en la planilla vieja (columna Planilla o "Caja de"), separado por | si son varios.')
    activa = models.BooleanField(default=True)
    orden = models.PositiveSmallIntegerField(default=10)

    class Meta:
        ordering = ['orden', 'nombre']
        verbose_name_plural = 'Cuentas'

    def __str__(self):
        return self.nombre

    @property
    def es_caja(self):
        return self.tipo == self.CAJA

    def saldo(self, hasta=None):
        qs = self.movimientos.all()
        if hasta:
            qs = qs.filter(fecha__lte=hasta)
        return qs.aggregate(s=Sum('importe'))['s'] or Decimal('0')


class Categoria(models.Model):
    """Columna "Contabilidad" de la planilla: la que va al balance."""
    INGRESO, EGRESO, AMBOS = 'ingreso', 'egreso', 'ambos'
    nombre = models.CharField(max_length=60, unique=True)
    tipo = models.CharField(max_length=8, choices=[(INGRESO, 'Ingreso'), (EGRESO, 'Egreso'), (AMBOS, 'Ingreso o egreso')],
                            default=AMBOS)
    es_movimiento_interno = models.BooleanField(
        default=False, help_text='Transferencias entre cuentas propias: no son ingreso ni gasto, no van al resultado.')
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Categoría contable'
        verbose_name_plural = 'Categorías contables'

    def __str__(self):
        return self.nombre


class Gestion(models.Model):
    """Columna "Gestión" (rubro del gasto o ingreso: Combustible, Seguridad, Kit...)."""
    nombre = models.CharField(max_length=60, unique=True)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Gestión'
        verbose_name_plural = 'Gestiones'

    def __str__(self):
        return self.nombre


class Unidad(models.Model):
    """Columna "UNIDAD": a qué evento o centro de costo corresponde (General, Escuela, Cruce del Lago...)."""
    nombre = models.CharField(max_length=80, unique=True)
    eventos = models.ManyToManyField('inscripcion.Eventos', blank=True, related_name='unidades',
                                     help_text='Los eventos del portal que abarca (el triatlón y el duatlón del mismo día).')
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Unidad / evento'
        verbose_name_plural = 'Unidades / eventos'

    def __str__(self):
        return self.nombre


class Proveedor(models.Model):
    nombre = models.CharField(max_length=120)
    cuit = models.CharField('CUIT', max_length=13, blank=True)
    rubro = models.CharField(max_length=80, blank=True)
    contacto = models.CharField(max_length=80, blank=True)
    email = models.CharField(max_length=120, blank=True)
    telefono = models.CharField('Teléfono', max_length=60, blank=True)
    id_appsheet = models.CharField(max_length=20, blank=True, db_index=True)
    activa = models.BooleanField('Activo', default=True, help_text='Los inactivos no se ofrecen al cargar movimientos.')

    class Meta:
        ordering = ['nombre']
        verbose_name_plural = 'Proveedores'

    def __str__(self):
        return self.nombre


class Comprobante:
    FACTURA_A, FACTURA_B, FACTURA_C, FACTURA = 'FA', 'FB', 'FC', 'F'
    TICKET, RECIBO, TRANSFERENCIA, SIN, OTRO = 'TK', 'RC', 'TR', 'SC', 'OT'
    TIPOS = [(FACTURA_A, 'Factura A'), (FACTURA_B, 'Factura B'), (FACTURA_C, 'Factura C'), (FACTURA, 'Factura'),
             (TICKET, 'Ticket'), (RECIBO, 'Recibo'), (TRANSFERENCIA, 'Transferencia'),
             (SIN, 'Sin comprobante'), (OTRO, 'Otro')]


class Transferencia(models.Model):
    """Movimiento de dinero entre dos cuentas propias. Al guardarse crea sus dos movimientos."""
    fecha = models.DateField()
    origen = models.ForeignKey(Cuenta, on_delete=models.PROTECT, related_name='transferencias_salida')
    destino = models.ForeignKey(Cuenta, on_delete=models.PROTECT, related_name='transferencias_entrada')
    importe = models.DecimalField(max_digits=14, decimal_places=2)
    concepto = models.CharField(max_length=200, blank=True)
    referencia = models.CharField(max_length=60, blank=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha', '-id']

    def __str__(self):
        return f'{self.fecha:%d/%m/%Y} {self.origen} → {self.destino} ${self.importe}'

    @classmethod
    def registrar(cls, *, fecha, origen, destino, importe, concepto='', referencia='', usuario=None, unidad=None):
        """Crea la transferencia y sus dos movimientos en una sola operacion (o ninguno)."""
        if origen == destino:
            raise ValueError('La cuenta de origen y la de destino son la misma.')
        importe = Decimal(importe)
        if importe <= 0:
            raise ValueError('El importe tiene que ser mayor que cero.')
        categoria = Categoria.objects.get_or_create(
            nombre='Transferencia', defaults={'es_movimiento_interno': True})[0]
        gestion = Gestion.objects.get_or_create(nombre='Transferencia')[0]
        unidad = unidad or Unidad.objects.get_or_create(nombre='Transferencia')[0]
        texto = concepto or f'Transferencia de {origen} a {destino}'
        with transaction.atomic():
            t = cls.objects.create(fecha=fecha, origen=origen, destino=destino, importe=importe,
                                   concepto=concepto, referencia=referencia, creado_por=usuario)
            comun = dict(fecha=fecha, categoria=categoria, gestion=gestion, unidad=unidad, concepto=texto,
                         referencia=referencia, transferencia=t, origen=Movimiento.ORIGEN_TRANSFERENCIA,
                         creado_por=usuario, comprobante_tipo=Comprobante.TRANSFERENCIA)
            Movimiento.objects.create(cuenta=origen, importe=-importe, **comun)
            Movimiento.objects.create(cuenta=destino, importe=importe, **comun)
        return t

    def anular(self):
        """Deshace la transferencia. Lo que se creo con ella se borra; el movimiento que ya existia (el retiro del banco o de
        Mercado Pago que se paso a una caja) queda en su cuenta, sin clasificar y a revisar. Devuelve cuantos quedaron."""
        with transaction.atomic():
            propios = self.movimientos.exclude(origen=Movimiento.ORIGEN_TRANSFERENCIA)
            n = propios.update(transferencia=None, categoria=None, gestion=None, unidad=None, revisar=True)
            Movimiento.objects.filter(transferencia=self).delete()
            self.delete()
        return n

    @classmethod
    def desde_movimiento(cls, mov, destino, usuario=None, concepto=''):
        """Convierte un egreso ya cargado (ej. un retiro de Mercado Pago) en una entrega a otra cuenta:
        el movimiento existente queda como la pata de salida y se crea la de entrada."""
        if mov.transferencia_id:
            raise ValueError('Ese movimiento ya es parte de una transferencia.')
        if mov.importe >= 0:
            raise ValueError('Solo un egreso se puede convertir en entrega a otra cuenta.')
        if mov.cuenta_id == destino.pk:
            raise ValueError('La cuenta de destino tiene que ser otra.')
        categoria = Categoria.objects.get_or_create(nombre='Transferencia', defaults={'es_movimiento_interno': True})[0]
        gestion = Gestion.objects.get_or_create(nombre='Transferencia')[0]
        unidad = Unidad.objects.get_or_create(nombre='Transferencia')[0]
        importe = -mov.importe
        texto = concepto or mov.concepto or f'Transferencia de {mov.cuenta} a {destino}'
        with transaction.atomic():
            t = cls.objects.create(fecha=mov.fecha, origen=mov.cuenta, destino=destino, importe=importe,
                                   concepto=texto, referencia=mov.referencia, creado_por=usuario)
            mov.transferencia, mov.categoria, mov.gestion, mov.unidad = t, categoria, gestion, unidad
            mov.concepto, mov.revisar, mov.comprobante_tipo = texto, False, Comprobante.TRANSFERENCIA
            mov.save()
            Movimiento.objects.create(cuenta=destino, fecha=mov.fecha, importe=importe, categoria=categoria,
                                      gestion=gestion, unidad=unidad, concepto=texto, referencia=mov.referencia,
                                      transferencia=t, origen=Movimiento.ORIGEN_TRANSFERENCIA, creado_por=usuario,
                                      comprobante_tipo=Comprobante.TRANSFERENCIA)
        return t


class Movimiento(models.Model):
    ORIGEN_HISTORICO, ORIGEN_MANUAL, ORIGEN_IMPORTADO, ORIGEN_TRANSFERENCIA = 'historico', 'manual', 'importado', 'transferencia'
    ORIGENES = [(ORIGEN_HISTORICO, 'Planilla histórica'), (ORIGEN_MANUAL, 'Carga manual'),
                (ORIGEN_IMPORTADO, 'Importado del banco'), (ORIGEN_TRANSFERENCIA, 'Transferencia')]

    cuenta = models.ForeignKey(Cuenta, on_delete=models.PROTECT, related_name='movimientos')
    fecha = models.DateField(db_index=True)
    importe = models.DecimalField(max_digits=14, decimal_places=2, help_text='Positivo = ingreso, negativo = egreso.')
    categoria = models.ForeignKey(Categoria, null=True, blank=True, on_delete=models.PROTECT, related_name='movimientos',
                                  verbose_name='Categoría contable')
    gestion = models.ForeignKey(Gestion, null=True, blank=True, on_delete=models.PROTECT, related_name='movimientos',
                                verbose_name='Gestión')
    unidad = models.ForeignKey(Unidad, null=True, blank=True, on_delete=models.PROTECT, related_name='movimientos',
                               verbose_name='Unidad / evento')
    concepto = models.CharField(max_length=250, blank=True)
    detalle_banco = models.CharField('Detalle del banco', max_length=250, blank=True)
    referencia = models.CharField(max_length=60, blank=True, db_index=True)
    proveedor = models.ForeignKey(Proveedor, null=True, blank=True, on_delete=models.SET_NULL, related_name='movimientos')
    comprobante_tipo = models.CharField('Tipo de comprobante', max_length=2, choices=Comprobante.TIPOS, blank=True)
    comprobante_numero = models.CharField('Nº de comprobante', max_length=60, blank=True)
    comprobante_original = models.CharField(max_length=60, blank=True, help_text='Como estaba escrito en la planilla.')
    archivo = models.FileField('Foto o PDF del comprobante', upload_to='tesoreria/comprobantes/%Y/%m/', blank=True)
    archivo_appsheet = models.CharField(max_length=200, blank=True)
    observaciones = models.CharField(max_length=250, blank=True)
    marca = models.CharField('Marca de control', max_length=10, blank=True)
    transferencia = models.ForeignKey(Transferencia, null=True, blank=True, on_delete=models.CASCADE,
                                      related_name='movimientos')
    origen = models.CharField(max_length=14, choices=ORIGENES, default=ORIGEN_MANUAL)
    clave_origen = models.CharField(max_length=120, blank=True, db_index=True,
                                    help_text='Identifica el renglón de la planilla o del banco (para no duplicar).')
    id_externo = models.CharField('Nº de operación del banco / Mercado Pago', max_length=120, blank=True, db_index=True,
                                  help_text='Lo completa la importación automática: así un movimiento nunca entra dos veces.')
    revisar = models.BooleanField('A revisar', default=False,
                                  help_text='Entró solo desde el banco o Mercado Pago y falta confirmar categoría, gestión y unidad.')
    # quien mando o recibio la plata, segun el banco (22/12/2026, ver nacion.py)
    cuit = models.CharField('CUIL / CUIT del otro', max_length=11, blank=True, default='', db_index=True)
    persona = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name='movimientos', verbose_name='Persona')
    codigo = models.CharField('Código de la transferencia', max_length=40, blank=True, default='',
                              help_text='El "número de operación" que figura en el comprobante (ver comprobantes.py).')
    no_asignar = models.BooleanField(default=False, help_text='Alguien lo separó a mano: no se vuelve a unir solo.')
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha', '-id']
        indexes = [models.Index(fields=['cuenta', 'fecha'])]

    def __str__(self):
        return f'{self.fecha:%d/%m/%Y} {self.cuenta} {self.importe}'

    @property
    def ingreso(self):
        return self.importe if self.importe > 0 else None

    @property
    def egreso(self):
        return -self.importe if self.importe < 0 else None


class SincronizacionMP(models.Model):
    """Cada pedido del reporte de movimientos a Mercado Pago (se genera en segundo plano y se importa al estar listo)."""
    PEDIDO, IMPORTADO, ERROR = 'pedido', 'importado', 'error'
    desde = models.DateTimeField()
    hasta = models.DateTimeField()
    mp_id = models.CharField(max_length=40, blank=True)
    archivo = models.CharField(max_length=200, blank=True)
    estado = models.CharField(max_length=10, default=PEDIDO, choices=[(PEDIDO, 'Pedido'), (IMPORTADO, 'Importado'), (ERROR, 'Error')])
    pedido_en = models.DateTimeField(auto_now_add=True)
    importado_en = models.DateTimeField(null=True, blank=True)
    pedido_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    nuevos = models.PositiveIntegerField(default=0)
    unidos = models.PositiveIntegerField(default=0)
    saldo_mp = models.DecimalField('Saldo según Mercado Pago', max_digits=14, decimal_places=2, null=True, blank=True)
    saldo_mp_fecha = models.DateTimeField(null=True, blank=True)
    detalle = models.TextField(blank=True)

    class Meta:
        ordering = ['-pedido_en']
        verbose_name = 'Sincronización con Mercado Pago'
        verbose_name_plural = 'Sincronizaciones con Mercado Pago'

    def __str__(self):
        return f'{self.desde:%d/%m/%Y} a {self.hasta:%d/%m/%Y} · {self.get_estado_display()}'


class ExtractoBanco(models.Model):
    """Cada archivo del banco que se subio (ver nacion.py)."""
    cuenta = models.ForeignKey(Cuenta, on_delete=models.PROTECT, related_name='extractos')
    archivo = models.CharField(max_length=200, blank=True)
    desde = models.DateField()
    hasta = models.DateField()
    saldo = models.DecimalField('Saldo según el banco', max_digits=14, decimal_places=2)
    diferencia = models.DecimalField('Portal menos banco', max_digits=14, decimal_places=2, default=0)
    diferencia_inicial = models.DecimalField('Diferencia que ya había antes del primer archivo', max_digits=14, decimal_places=2,
                                             null=True, blank=True)
    nuevos = models.PositiveIntegerField(default=0)
    unidos = models.PositiveIntegerField(default=0)
    repetidos = models.PositiveIntegerField(default=0)
    asignados = models.PositiveIntegerField(default=0)
    sin_completar = models.PositiveIntegerField(default=0)
    subido_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    subido_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']
        verbose_name = 'Extracto del banco'
        verbose_name_plural = 'Extractos del banco'

    def __str__(self):
        return f'{self.cuenta} {self.desde:%d/%m/%Y} a {self.hasta:%d/%m/%Y}'


class LecturaComprobante(models.Model):
    """El texto leido de un comprobante de pago, mientras se busca su ingreso (ver comprobantes.py)."""
    inscripcion = models.OneToOneField('inscripcion.Inscripcion', null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    cuota = models.OneToOneField('socio.AsociadoPagos', null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    archivo = models.CharField(max_length=250)
    texto = models.TextField(blank=True)
    leido_en = models.DateTimeField()


class PagoAplicado(models.Model):
    """Que pago declarado cubre un ingreso (ver conciliacion.py): una inscripcion o una cuota de asociado."""
    movimiento = models.ForeignKey(Movimiento, on_delete=models.CASCADE, related_name='aplicaciones')
    inscripcion = models.ForeignKey('inscripcion.Inscripcion', null=True, blank=True, on_delete=models.CASCADE,
                                    related_name='pagos_aplicados')
    cuota = models.ForeignKey('socio.AsociadoPagos', null=True, blank=True, on_delete=models.CASCADE,
                              related_name='pagos_aplicados')
    importe = models.DecimalField(max_digits=14, decimal_places=2)
    automatico = models.BooleanField(default=False)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']
        constraints = [models.CheckConstraint(
            name='pago_aplicado_a_una_sola_cosa',
            check=(models.Q(inscripcion__isnull=False, cuota__isnull=True) | models.Q(inscripcion__isnull=True, cuota__isnull=False)))]
