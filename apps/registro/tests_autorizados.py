"""Seguro de asociados y Autorizados Kempes: solo situacion Activo, con Kempes y con entrenador.
Lista de asociados: Total Asociados y recuadros por situacion. Datos ficticios."""
from datetime import date, timedelta

from django.test import TestCase, override_settings

from apps.registro.views import autorizados_kempes
from apps.socio.models import Asociado, AsociadoTipo, EntrenadoresKempe, EntrenamientoTurno
from apps.usuarios.models import Persona


@override_settings(SECURE_SSL_REDIRECT=False)
class AutorizadosKempesTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        turno = EntrenamientoTurno.objects.create(nombre='M', cupo_turno=1, desde='07:00', hasta='08:00')
        escuela = EntrenadoresKempe.objects.create(id=1, nombre='Escuela', turno=turno)
        cls.sin = EntrenadoresKempe.objects.create(id=12, nombre='Sin Entrenador', turno=turno)
        cls.eva = EntrenadoresKempe.objects.create(nombre='Eva Ficticia', turno=turno)
        con = AsociadoTipo.objects.create(tipoAsociado='Mayores con acceso', duracion=365, acceso_kempes=True)
        sin_k = AsociadoTipo.objects.create(tipoAsociado='Mayores sin acceso', duracion=365, acceso_kempes=False)
        hoy = date.today()
        casos = [  # apellido, tipo, entrenador, dias desde el alta, dias desde la emision del EMMAC
            ('Activo', con, cls.eva, 30, 10),
            ('Emmacvencido', con, cls.eva, 30, 400),
            ('Carnetvencido', con, cls.eva, 400, 10),
            ('Sinentrenador', con, cls.sin, 30, 10),
            ('Sinkempes', sin_k, cls.eva, 30, 10),
            ('Escuelita', sin_k, escuela, 30, 10),
        ]
        for n, (ap, tipo, ent, alta, emi) in enumerate(casos):
            p = Persona.objects.create(cuil=f'2700000000{n}', username=f'p{n}', dni=f'4000000{n}', first_name='x',
                                       last_name=ap, domicilio='x', ciudad='x', telefono='1',
                                       fechaNacimiento=date(1990, 1, 1), sexo='F')
            Asociado.objects.create(persona=p, tipoAsociado=tipo, entrenador=ent, obra_social='OSDE', estado=True,
                                    fecha_emision_emmac=hoy - timedelta(days=emi))
            Asociado.objects.filter(persona=p).update(fecha=hoy - timedelta(days=alta))
        cls.admin = Persona.objects.create_user(
            cuil='20555444339', username='admin_aut', password='x', dni='9', domicilio='-', ciudad='-',
            telefono='-', fechaNacimiento=date(1980, 1, 1), is_staff=True, is_superuser=True)
        Persona.objects.filter(pk=cls.admin.pk).update(fotoPerfil='', fotoDni='')

    def setUp(self):
        self.client.force_login(self.admin)

    def test_criterio(self):
        autorizados, sin_entrenador = autorizados_kempes()
        self.assertEqual([a.persona.last_name for a in autorizados], ['Activo', 'Escuelita'])
        self.assertEqual([a.persona.last_name for a in sin_entrenador], ['Sinentrenador'])

    def test_seguro_y_aviso_al_staff(self):
        html = self.client.get('/registro/seguro_asociados/').content.decode()
        tabla = html[html.index('<tbody>'):]
        self.assertIn('Activo', tabla)
        for ap in ('Emmacvencido', 'Carnetvencido', 'Sinkempes'):
            self.assertNotIn(ap, html)
        self.assertNotIn('Sinentrenador', tabla)
        self.assertIn('Activos con Kempes sin entrenador', html)
        self.assertIn('Sinentrenador', html)

    def test_kempes(self):
        html = self.client.get('/registro/lista_kempes/').content.decode()
        self.assertIn('2 Autorizados Kempes', html)
        self.assertNotIn('Emmacvencido', html)

    def test_lista_asociados_recuadros(self):
        from django.urls import reverse
        r = self.client.get(reverse('lista_asociados'))
        self.assertContains(r, 'Total Asociados')
        self.assertContains(r, 'Activos: 4')
        self.assertContains(r, 'EMMAC vencido: 1')
        self.assertContains(r, 'Carnet vencido (renovar o desactivar): 1')
