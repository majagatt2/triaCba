

from unittest.util import _MAX_LENGTH
from django.conf import settings
from django.db import models
from ckeditor.fields import RichTextField
from datetime import date, timedelta
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo
from django.utils import timezone
from django.core.validators import FileExtensionValidator
from apps.registro.validators import validate_field_size


from apps.socio.models import Asociado


from apps.usuarios.models import Persona
from apps.socio.models import Asociado

# Create your models here.


# Dias que un evento sigue apareciendo en el listado despues de su fecha.
DIAS_VISIBLE_DESPUES_DEL_EVENTO = 15


def hoy_cordoba():
    return timezone.now().astimezone(ZoneInfo('America/Argentina/Cordoba')).date()


class EventoTipo(models.Model):
    tipoEvento = models.CharField(max_length=40)

    def __str__(self):
        return f"{self.tipoEvento}"

    class Meta:
        verbose_name = "Tipo"
        verbose_name_plural = 'Tipos'


class EventoDistancia(models.Model):
    distancia = models.CharField(max_length=30)

    def __str__(self):
        return f"{self.distancia}"

    class Meta:
        verbose_name = "Distancia"
        verbose_name_plural = 'Distancias'
        ordering = ['distancia']


class EventoModalidade(models.Model):
    modalidad = models.CharField(max_length=55)

    def __str__(self):
        return f"{self.modalidad}"

    class Meta:
        verbose_name = "Modalidad"
        verbose_name_plural = 'Modalidades'
        ordering = ['modalidad']


class EventoCategoria(models.Model):
    categoria = models.CharField(max_length=55)
    sexo = models.CharField(max_length=10, choices=[('F', 'Mujer'), ('M', 'Hombre')],
                            null=True, blank=True, verbose_name='Sexo')
    edad_desde = models.IntegerField(null=True, blank=True)
    edad_hasta = models.IntegerField(null=True, blank=True)

    def __str__(self):
        return f"{self.categoria}"

    def corresponde_a(self, edad, sexo=None):
        """True si la persona (edad a la fecha de calculo del evento, y sexo) entra en esta categoria.
        Si la categoria no tiene edad_desde / edad_hasta / sexo, ese limite no se aplica."""
        if edad is not None:
            if self.edad_desde is not None and edad < self.edad_desde:
                return False
            if self.edad_hasta is not None and edad > self.edad_hasta:
                return False
        if sexo and self.sexo and self.sexo != sexo:
            return False
        return True

    class Meta:
        verbose_name = "Categoria"
        verbose_name_plural = 'Categorias'
        ordering = ['categoria']


class EventoBici(models.Model):
    bici = models.CharField(max_length=30)

    def __str__(self):
        return f"{self.bici}"

    class Meta:
        verbose_name = "Bici"
        verbose_name_plural = 'Bicis'
        ordering = ['bici']


class Eventos(models.Model):
    año = models.IntegerField()
    fechaEvento = models.DateField(
        blank=False, null=False, help_text="Para competencias")
    fecha_calculo_edad = models.DateField(blank=False, null=False, default=date.today)
    temporada = models.CharField(max_length=25)
    tipo = models.ForeignKey(EventoTipo, verbose_name=(
        "Tipo"), on_delete=models.CASCADE)
     # modalidad_disponible = models.ManyToManyField(
    #     EventoModalidade)  # , through='EventoAsignacionModalidad'
    # categoria_disponible = models.ManyToManyField(
    #     EventoCategoria)  # , through='EventoAsignacionCategoria'
    # distancia_disponible = models.ManyToManyField(
    #     EventoDistancia)  # through='EventoAsignacionDistancia'
    # bici_disponible = models.ManyToManyField(
    #     EventoBici)  # through='EventoAsignacionDistancia'
    nombreEvento = models.CharField(max_length=60)
    lugar = models.CharField(max_length=25)
    direccion = models.CharField(
        'Dirección', max_length=200, blank=True, default='',
        help_text='Opcional. Dirección del evento (ej: "Costanera, Almafuerte, Córdoba") o un link de Google Maps. '
                  'Si se completa, el lugar en la tarjeta abre el mapa.')
    cupo = models.IntegerField(blank=False, null=False)
    estado = models.BooleanField(("visible"), default=True)
    contenido = RichTextField()
    inscribirse = models.BooleanField(
        'Inscripción abierta', default=True,
        help_text='Si se destilda, la tarjeta muestra "Inscripción cerrada por ahora".')
    inscripcion_terminada = models.BooleanField(
        'Inscripción terminada', default=False,
        help_text='Cierre definitivo (por ejemplo, cupo lleno). La tarjeta muestra "Inscripción terminada" '
                  'y tiene prioridad sobre "Inscripción abierta".')
    publicar = models.BooleanField(default=False)
    seguro = models.BooleanField(default=False)
    time_control = models.BooleanField(("Andres"),default=False)
    # Requisitos que pide este evento (20/12/2026, ver apps/requisitos). Cada uno se aprueba por separado y la
    # inscripcion queda aprobada sola cuando estan todos.
    CERTIFICADO_CUALQUIERA, CERTIFICADO_EMMAC, CERTIFICADO_NO = 'cualquiera', 'emmac', 'no'
    pide_certificado = models.CharField(
        'Certificado médico', max_length=10, default=CERTIFICADO_CUALQUIERA,
        choices=[(CERTIFICADO_CUALQUIERA, 'Cualquier certificado médico vigente'), (CERTIFICADO_EMMAC, 'Solo EMMAC'),
                 (CERTIFICADO_NO, 'No se pide')],
        help_text='Tiene que estar vigente el día del evento.')
    pide_pago = models.BooleanField(
        'Pide pago', default=True, help_text='Destildar si el evento es gratuito: no se pide comprobante.')
    pide_autorizacion_menor = models.BooleanField(
        'Controlar autorización de menores', default=True,
        help_text='Solo para los atletas que son menores de 18 años el día del evento.')
    deslinde_en_papel = models.BooleanField(
        'Deslinde en papel', default=False,
        help_text='Normalmente se declara al inscribirse y queda aprobado solo. Tildar si se entrega firmado en papel.')
    # Acreditacion (22/12/2026, ver qr.py): van en el email de aprobacion y en el recordatorio con el QR
    acreditacion_cuando = models.CharField(
        'Acreditación: día y hora', max_length=200, blank=True, default='',
        help_text='Ej: "Sábado 23/01 de 17 a 20 h, o domingo 24/01 de 6 a 7 h". '
                  'Si está vacío, no sale el recordatorio con el QR.')
    acreditacion_lugar = models.CharField(
        'Acreditación: lugar', max_length=150, blank=True, default='',
        help_text='Ej: "Club Náutico, Costanera s/n". Si está vacío, se usa el lugar del evento.')
    recordatorio_dias = models.PositiveSmallIntegerField(
        'Recordatorio con el QR: días antes', default=1,
        help_text='1 = el día anterior al evento. Si se acreditan desde el día anterior, conviene 2. 0 = no enviar.')

    class Meta:
        verbose_name = 'EVENTO'
        verbose_name_plural = 'EVENTOS'
        ordering = ['-fechaEvento']

    def __str__(self):
        return f"{self.tipo} - {self.lugar} - {self.nombreEvento} - {self.fechaEvento.strftime('%d/%m/%Y')}  "

    @property
    def ya_paso(self):
        return self.fechaEvento < hoy_cordoba()

    @classmethod
    def para_listado(cls):
        """Eventos visibles para el listado: no muestra los que pasaron hace mas de N dias."""
        desde = hoy_cordoba() - timedelta(days=DIAS_VISIBLE_DESPUES_DEL_EVENTO)
        return cls.objects.filter(estado=True, fechaEvento__gte=desde).order_by('fechaEvento')

    @property
    def estado_inscripcion(self):
        """'pasado', 'terminada', 'abierta' o 'cerrada' (cerrada por ahora)."""
        if self.ya_paso:
            return 'pasado'
        if self.inscripcion_terminada:
            return 'terminada'
        return 'abierta' if self.inscribirse else 'cerrada'

    @property
    def link_mapa(self):
        d = (self.direccion or '').strip()
        if not d:
            return ''
        if d.startswith(('http://', 'https://')):
            return d
        return 'https://www.google.com/maps/search/?api=1&query=' + quote_plus(d)



#     def __str__(self):
#         return f"{self.id} - {self.distancia} - {self.evento}"

# class EventoAsignacionModalidad(models.Model):
#     modalidad = models.ForeignKey(EventoModalidade, blank=True, null=True, on_delete=models.CASCADE)
#     evento = models.ForeignKey(Eventos, blank=True, null=True, on_delete=models.CASCADE)
#     nota = models.CharField(max_length=100, null=True, blank=True)


#     def __str__(self):
#         return f"{self.modalidad}"


# class EventoAsignacionCategoria(models.Model):
#     categoria = models.ForeignKey(EventoCategoria, blank=True, null=True, on_delete=models.CASCADE)
#     evento = models.ForeignKey(Eventos, blank=True, null=True, on_delete=models.CASCADE)
#     nota = models.CharField(max_length=100, null=True, blank=True)

#     def __str__(self):
#         return f"{self.categoria}"
class ModalidadEventos(models.Model):
    evento = models.ForeignKey(Eventos, verbose_name=(
        "Evento"), on_delete=models.CASCADE)
    modalidad = models.ForeignKey(
        EventoModalidade, null=True, blank=True, on_delete=models.CASCADE)
    categoria_disponible = models.ManyToManyField(
        EventoCategoria)
    distancia_disponible = models.ManyToManyField(
        EventoDistancia)  # through='EventoAsignacionDistancia'
    bici_disponible = models.ManyToManyField(
        EventoBici)  # through='EventoAsignacionDistancia'

    def __str__(self):
        return f"{self.modalidad}"

    def categorias_para(self, edad, sexo=None):
        """Categorias de esta modalidad que le corresponden a la persona (puede ser ninguna).
        Las categorias sin edad ni sexo cargados le corresponden a todos."""
        return [c for c in self.categoria_disponible.all() if c.corresponde_a(edad, sexo)]

    class Meta:
        verbose_name = "Modalidad Evento"
        verbose_name_plural = 'Modalidad Eventos'


class EventoFormasPago(models.Model):
    formaPago = models.CharField(max_length=40)

    def __str__(self):
        return f"{self.formaPago}"

    class Meta:
        verbose_name = "Forma de Pago"
        verbose_name_plural = 'Formas de Pago'


class EventoCosto(models.Model):
    opciones = ()
    evento = models.ForeignKey(Eventos, verbose_name=(
        "Evento"), on_delete=models.CASCADE)
    asociado = models.CharField(
        max_length=20, choices=[('1', 'Asociado'), ('2', 'No Asociado')], default='', null=False)
    formaPago = models.ForeignKey(
        EventoFormasPago, verbose_name=("Forma"), on_delete=models.CASCADE)
    precio = models.IntegerField()
    modalidades = models.ManyToManyField(
        'ModalidadEventos', blank=True, related_name='costos', verbose_name='Modalidades',
        help_text='Modalidades del evento a las que corresponde este costo. '
                  'Si no elegís ninguna, el costo aparece para todas las modalidades del evento.')

    def __str__(self):
        return f"{self.formaPago}"

    def aplica_a(self, modalidad_id):
        """True si el costo corresponde a la modalidad (sin modalidades elegidas = corresponde a todas)."""
        ids = [m.id for m in self.modalidades.all()]
        return not ids or int(modalidad_id) in ids

    class Meta:
        verbose_name = "Costo"
        verbose_name_plural = 'Costos'


class Inscripcion(models.Model):
    persona = models.ForeignKey(Persona, null=False, blank=False, on_delete=models.CASCADE)
    eventoRelacionado = models.ForeignKey(Eventos, null=True, blank=True,
                                          on_delete=models.CASCADE,help_text='')
    distancia = models.CharField(max_length=60, null=False, blank=False, default='Elegir')
    modalidad = models.CharField(max_length=60, null=False, blank=False, default='Elegir')
    categoria = models.CharField(
        max_length=60, null=False, blank=False, default='Elegir')
    bici = models.CharField(max_length=40, null=False,
                            blank=False, default='Elegir')
    nombreEquipoPosta = models.CharField(
        max_length=40, help_text="", default='', null=True, blank=True)
    formaPago = models.CharField(max_length=40, null=False, blank=False)
    montoDebeAbonar = models.IntegerField()
    montoAbonado = models.IntegerField(default=0)
    fechaPago = models.DateField()
    # comprobPago = models.ImageField(
    #     upload_to='media/pagos', null=True, default="media/pagos/sin_costo.jpg", validators=[validate_file_size])

    comprobPago = models.FileField(
        (""), upload_to='media/pagos',
        default="media/pagos/sin_costo.jpg",
        validators=[validate_field_size]
        )


    comentario = models.CharField(("Comentarios"), max_length=150, null=True, blank=True)
    grupo = models.CharField(("Grupo"), max_length=30, null=True, blank=True)

    emmac_file = models.FileField(
        upload_to='media/eventos/emmac_certif', null=False, blank=False, default="emmac_file",verbose_name='Foto Emmac o Certifidado Medico - Sólo .jpg o .png *',validators=[validate_field_size])

    obra_social = models.CharField(max_length=60, null=False, blank=False)

    responsable_tutor = models.CharField(max_length=40, null=True, blank=True, help_text="Obligatorio en caso de ser menor de 18 años")
    relacion_legal = models.CharField(
        max_length=2, choices=[('1', '------'), ('2', 'Madre'), ('3', 'Padre'), ('4', 'Otro')], default='' ,null=True, blank=True)
    relacion = models.CharField(
        ("Defina Relación"), max_length=50, default='', null=True, blank=True)
    dni_responsable = models.IntegerField( null=True, blank=True)
    mail_responsable = models.EmailField(null=True, blank=True)
    telefono_responsable = models.CharField(max_length=20 , blank=True, null=True)

    control_pago = models.BooleanField(default=False, verbose_name='CP')
    confirm_pago = models.BooleanField(default=False, verbose_name='Aprobado')
    acreditacion = models.BooleanField(default=False, verbose_name='Acreditado')
    numero = models.IntegerField(("Nº corredor"), default=0, null=True, blank=True)
    numero_chip = models.IntegerField(
        ("Nº Chip"), default=0, null=True, blank=True)
    # acreditacion en la mesa del evento (pantalla de acreditacion, ver views_acreditacion.py)
    acreditado_en = models.DateTimeField('Acreditado el', null=True, blank=True)
    acreditado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', verbose_name='Acreditado por')
    # la pone el sistema al crearse (el atleta no la ve ni la escribe). Las inscripciones anteriores
    # a este campo tienen la fecha de pago (ver migracion 0033).
    creado = models.DateTimeField('Inscripto el', default=timezone.now, editable=False, db_index=True)
    # QR (22/12/2026, ver qr.py). juego: el codigo del juego de stickers entregado (para el control de transicion)
    juego_stickers = models.CharField('Juego de stickers', max_length=4, blank=True, default='', editable=False)
    qr_pendiente = models.BooleanField('Falta enviarle el QR', default=False, editable=False)
    qr_enviado_en = models.DateTimeField('Email con el QR', null=True, blank=True, editable=False)
    recordatorio_evento_en = models.DateTimeField('Recordatorio del evento', null=True, blank=True, editable=False)


    class Meta:
        ordering = ['-fechaPago']
        verbose_name = "Inscripcion"
        verbose_name_plural = 'Inscripciones'

    def get_dif_inscripcion(self):
        dif = self.montoAbonado - self.montoDebeAbonar
        return dif



    def montoAbonar(self):
        if self.eventoRelacionado.asociado == 'SI' and self.formaPago:
            self.montoDebeAbonar = self.eventorelacionado.precio
        else:
            if self.eventoRelacionado.asociado == 'NO' and self.formaPago:
                self.montoDebeAbonar = self.eventorelacionado.precio
        return self.montoDebeAbonar

    def siAsociado(self):
        estado = False
        asociado = Asociado.objects.all()
        for a in asociado:
            if a.persona == self.persona:
                if a.estado == True:
                    estado = True
                else:
                    estado = False
        return estado


    @property
    def get_edad(self):
        today = self.eventoRelacionado.fechaEvento
        edad = today.year - self.persona.fechaNacimiento.year - ((today.month, today.day) <
                                                         (self.persona.fechaNacimiento.month, self.persona.fechaNacimiento.day))
        return edad

    @property
    def edad_31_Dic(self):

        fecha_calculo_edad = self.eventoRelacionado.fecha_calculo_edad
        edad = fecha_calculo_edad.year - self.persona.fechaNacimiento.year - ((fecha_calculo_edad.month, fecha_calculo_edad.day) <
                                                                             (self.persona.fechaNacimiento.month, self.persona.fechaNacimiento.day))

        return edad






class ImpresionStickers(models.Model):
    """Una tanda de stickers con QR generada por el sistema (ver stickers.py). "juego" va en todos sus QR
    (/n/245-K7-B/). No depende de la carrera: los sobrantes sirven para otra. Al acreditar, numero + juego quedan
    en la inscripcion; la mesa rechaza un sticker ya entregado en otra carrera."""
    LETRAS = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    juego = models.CharField('Código', max_length=4, unique=True, editable=False)
    desde = models.PositiveIntegerField('Desde el Nº')
    hasta = models.PositiveIntegerField('Hasta el Nº')
    uso = models.CharField('Para qué es', max_length=60, blank=True, default='',
                           help_text='Opcional. Ej.: Niños, Sprint, Posta.')
    color_fondo = models.CharField('Color de fondo', max_length=7, default='#FFED00')
    color_letras = models.CharField('Color de las letras', max_length=7, default='#000000')
    creada_en = models.DateTimeField('Generada el', default=timezone.now, editable=False)
    creada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+', verbose_name='Generada por')
    impresa_en = models.DateTimeField('Impresa el', null=True, blank=True)
    impresa_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='+', verbose_name='Marcada como impresa por')

    class Meta:
        ordering = ['-creada_en']
        verbose_name = 'Impresión de stickers'
        verbose_name_plural = 'Impresiones de stickers'

    def __str__(self):
        return f'{self.desde} a {self.hasta} ({self.juego})' + (f' - {self.uso}' if self.uso else '')

    def save(self, *args, **kwargs):
        if not self.juego:
            import secrets
            while True:
                self.juego = ''.join(secrets.choice(self.LETRAS) for _ in range(2))
                if not ImpresionStickers.objects.filter(juego=self.juego).exists():
                    break
        super().save(*args, **kwargs)

    def entregados(self):
        """Inscripciones que ya recibieron un sticker de esta tanda (si hay, no se puede eliminar)."""
        return Inscripcion.objects.filter(juego_stickers=self.juego)


class InscripcionCambio(models.Model):
    """Lo que se corrigio en la mesa de acreditacion: que, quien y cuando (ver correcciones.py)."""
    inscripcion = models.ForeignKey(Inscripcion, on_delete=models.CASCADE, related_name='cambios')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    fecha = models.DateTimeField(auto_now_add=True)
    detalle = models.CharField(max_length=500)

    class Meta:
        ordering = ['-fecha', '-id']


# ---------------------------------------------------------------------------------------------------------
# Resultados de carrera (los tiempos que manda la empresa de cronometraje despues del evento)
# ---------------------------------------------------------------------------------------------------------

class ImportacionResultados(models.Model):
    """Un archivo de resultados subido para un evento. Hasta que se confirma, los atletas no lo ven.
    Si se sube otro archivo para el mismo evento y se confirma, reemplaza al anterior."""
    evento = models.ForeignKey(Eventos, on_delete=models.CASCADE, related_name='importaciones_resultados')
    proveedor = models.CharField('Empresa de cronometraje', max_length=40, default='timecontrol')
    archivo = models.CharField('Archivo', max_length=200, blank=True)
    titulo = models.CharField('Título en el archivo', max_length=200, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    confirmada = models.BooleanField('Confirmada', default=False,
                                     help_text='Solo los resultados confirmados se muestran a los atletas.')
    filas = models.PositiveIntegerField(default=0)
    vinculados = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-creado']
        verbose_name = 'Importación de resultados'
        verbose_name_plural = 'Importaciones de resultados'

    def __str__(self):
        return f'{self.evento} · {self.creado:%d/%m/%Y %H:%M}{"" if self.confirmada else " (sin confirmar)"}'


class Resultado(models.Model):
    """El resultado de un atleta en una carrera, tal como lo informa la empresa de cronometraje.
    Dorsal y chip son los del archivo (pueden diferir de los cargados en la acreditacion)."""
    VINCULOS = [('dni', 'Por DNI'), ('nombre', 'Por nombre'), ('nombre_dorsal', 'Por nombre y dorsal/chip'),
                ('dorsal', 'Solo por dorsal/chip (revisar)'), ('manual', 'A mano'), ('', 'Sin vincular')]
    importacion = models.ForeignKey(ImportacionResultados, on_delete=models.CASCADE, related_name='resultados')
    evento = models.ForeignKey(Eventos, on_delete=models.CASCADE, related_name='resultados')
    inscripcion = models.ForeignKey('Inscripcion', null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='resultados')
    persona = models.ForeignKey(Persona, null=True, blank=True, on_delete=models.SET_NULL, related_name='resultados')
    vinculo = models.CharField('Cómo se vinculó', max_length=20, choices=VINCULOS, blank=True)
    # lo que dice el archivo
    nombre = models.CharField(max_length=150)
    sexo = models.CharField(max_length=20, blank=True)
    dorsal = models.CharField(max_length=20, blank=True)
    chip = models.CharField(max_length=30, blank=True)
    modalidad = models.CharField(max_length=80, blank=True)
    categoria = models.CharField(max_length=80, blank=True)
    tiempo = models.DurationField(null=True, blank=True)
    tiempo_texto = models.CharField(max_length=20, blank=True)
    posicion = models.PositiveIntegerField('Posición general', null=True, blank=True)
    posicion_sexo = models.PositiveIntegerField('Posición por sexo', null=True, blank=True)
    posicion_categoria = models.PositiveIntegerField('Posición en la categoría', null=True, blank=True)
    ritmo = models.CharField(max_length=30, blank=True)
    # parciales en el orden de la carrera: [["Natación", "0:12:03"], ["Bici", "0:35:10"], ["Running", "0:21:40"]]
    parciales = models.JSONField(default=list, blank=True)
    ESTADOS = [('', 'Terminó'), ('dnf', 'No terminó (DNF)'), ('dsq', 'Descalificado (DSQ)'), ('dns', 'No largó (DNS)')]
    estado = models.CharField(max_length=3, choices=ESTADOS, blank=True)
    # posiciones que traía el archivo y no coincidían con los tiempos: {"posicion_sexo": 2, ...}.
    # Las posiciones guardadas arriba son las recalculadas por tiempo.
    posiciones_archivo = models.JSONField('Posiciones del archivo (corregidas)', default=dict, blank=True)

    class Meta:
        ordering = ['modalidad', 'posicion']
        verbose_name = 'Resultado'
        verbose_name_plural = 'Resultados'

    def __str__(self):
        return f'{self.nombre} · {self.modalidad} · {self.tiempo_texto}'
