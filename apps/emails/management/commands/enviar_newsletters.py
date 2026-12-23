"""
Envia la proxima tanda de emails masivos pendientes y los recordatorios de vencimiento de la asociacion.

Una tanda:            python manage.py enviar_newsletters
Siempre encendido:    python manage.py enviar_newsletters --cada-minutos 60
  (para una "Always-on task" de PythonAnywhere: el plan actual no tiene tareas programadas por hora;
   asi el mismo proceso manda una tanda, espera una hora y repite. Si se cae, PythonAnywhere lo reinicia.)
"""
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.emails.envios import enviar_tanda
from apps.socio.recordatorios import enviar_recordatorios


class Command(BaseCommand):
    help = 'Envia la proxima tanda de emails masivos pendientes (respetando el limite diario).'

    def add_arguments(self, parser):
        parser.add_argument('--cantidad', type=int, default=None, help='Maximo de mails en esta tanda.')
        parser.add_argument('--cada-minutos', type=int, default=0,
                            help='Repetir para siempre: una tanda, esperar estos minutos, otra tanda...')

    def tanda(self, cantidad):
        close_old_connections()   # en un proceso que dura dias, la conexion a la base se renueva cada vez
        try:
            recordatorios = enviar_recordatorios()
            if recordatorios:
                self.stdout.write(f"{time.strftime('%d/%m %H:%M')} Recordatorios de vencimiento enviados: {recordatorios}")
        except Exception as e:
            self.stderr.write(f'Error en los recordatorios: {e}')
        try:
            from apps.requisitos.recordatorios import enviar_recordatorios as recordar_requisitos
            n = recordar_requisitos()
            if n:
                self.stdout.write(f"{time.strftime('%d/%m %H:%M')} Recordatorios de inscripciones a corregir: {n}")
        except Exception as e:
            self.stderr.write(f'Error en los recordatorios de inscripciones: {e}')
        try:
            from apps.inscripcion.qr import enviar_pendientes
            n = enviar_pendientes()
            if n:
                self.stdout.write(f"{time.strftime('%d/%m %H:%M')} Emails con el QR de acreditacion: {n}")
        except Exception as e:
            self.stderr.write(f'Error en los emails con el QR: {e}')
        try:
            r = enviar_tanda(limite=cantidad)
        except Exception as e:     # un error (base caida, etc.) no termina el proceso siempre encendido
            self.stderr.write(f'Error en la tanda: {e}')
            return
        if r['enviados'] or r['errores'] or r['frenado_por_gmail'] or not self.repetir:
            self.stdout.write(
                f"{time.strftime('%d/%m %H:%M')} Enviados: {r['enviados']} · errores: {r['errores']}"
                f" · quedan pendientes: {r['pendientes']} · cupo de esta tanda: {r['cupo']}"
                + (' · GMAIL LIMITO LOS ENVIOS' if r['frenado_por_gmail'] else ''))
            self.stdout.flush()

    def tesoreria(self):
        """Aprovecha la tarea de cada hora para traer los movimientos de Mercado Pago (una vez por dia)."""
        try:
            from apps.tesoreria.mercadopago import sincronizacion_diaria
            sincronizacion_diaria(log=lambda t: self.stdout.write(f"{time.strftime('%d/%m %H:%M')} Mercado Pago: {t}"))
        except Exception as e:   # nunca frena el envio de mails
            self.stdout.write(f'Mercado Pago: no se pudo sincronizar ({e.__class__.__name__}: {e})')

    def comprobantes(self):
        """Al final, porque puede tardar un par de minutos: busca los ingresos en los comprobantes que subieron los atletas."""
        try:
            from apps.tesoreria.comprobantes import pasada
            pasada(log=lambda t: self.stdout.write(f"{time.strftime('%d/%m %H:%M')} Comprobantes: {t}"))
        except Exception as e:
            self.stdout.write(f'Comprobantes: {e.__class__.__name__}: {e}')

    def limpieza(self):
        """El registro de emails automaticos se guarda un año."""
        from datetime import timedelta
        from django.utils import timezone
        from apps.avisos.models import EmailEnviado
        EmailEnviado.objects.filter(creado__lt=timezone.now() - timedelta(days=365)).delete()

    def handle(self, *args, **opciones):
        self.repetir = opciones['cada_minutos'] > 0
        self.tesoreria()
        self.tanda(opciones['cantidad'])
        self.comprobantes()
        self.limpieza()
        while self.repetir:
            time.sleep(opciones['cada_minutos'] * 60)
            self.tanda(opciones['cantidad'])
