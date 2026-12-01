import importlib
from datetime import date, datetime, timedelta, time
from zoneinfo import ZoneInfo

from django.apps import apps as django_apps
from django.contrib.admin.sites import site
from django.core.management import call_command
from django.test import RequestFactory, TestCase
from django.utils import timezone

from apps.inscripcion.models import Eventos, Inscripcion
from apps.usuarios.models import Persona

ZONA_AR = ZoneInfo('America/Argentina/Cordoba')


class FechaInscripcionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('datos_prueba', verbosity=0)
        cls.evento = Eventos.objects.get(nombreEvento='EVENTO DE PRUEBA')
        cls.atleta = Persona.objects.get(cuil='20123456786')

    def nueva(self, fecha_pago):
        return Inscripcion.objects.create(
            persona=self.atleta, eventoRelacionado=self.evento, formaPago='1', montoDebeAbonar=1,
            fechaPago=fecha_pago, obra_social='-')

    def test_se_pone_sola_al_crear(self):
        antes = timezone.now()
        i = self.nueva(date(2020, 1, 1))          # el atleta tipeo mal el anio
        self.assertGreaterEqual(i.creado, antes)

    def test_admin_ordena_por_inscripcion_y_no_por_pago(self):
        vieja = self.nueva(date.today())
        nueva = self.nueva(date(2020, 1, 1))      # fecha de pago mal tipeada: igual va arriba
        Inscripcion.objects.filter(pk=vieja.pk).update(creado=timezone.now() - timedelta(days=3))
        admin = site._registry[Inscripcion]
        request = RequestFactory().get('/')
        request.user = Persona.objects.filter(is_superuser=True).first() or self.atleta
        ids = list(admin.get_queryset(request).order_by(*admin.get_ordering(request)).values_list('pk', flat=True))
        self.assertLess(ids.index(nueva.pk), ids.index(vieja.pk))
        self.assertEqual(admin.inscripto_el(nueva)[:10], timezone.localtime(nueva.creado, ZONA_AR).strftime('%d/%m/%Y'))

    def test_migracion_usa_fecha_de_pago(self):
        mig = importlib.import_module('apps.inscripcion.migrations.0033_inscripcion_creado')
        a = self.nueva(date(2026, 3, 10))
        futura = self.nueva(date.today() + timedelta(days=400))   # anio mal tipeado hacia adelante
        mig.fecha_pago_como_inscripcion(django_apps, None)
        a.refresh_from_db()
        futura.refresh_from_db()
        self.assertEqual(a.creado, datetime.combine(date(2026, 3, 10), time(12), tzinfo=ZONA_AR))
        self.assertLessEqual(futura.creado, timezone.now())
