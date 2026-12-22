"""
Pruebas de la pantalla de acreditacion (mesa del evento).
Correr con (PowerShell):  $env:LOCAL_SYNCDB="1"; python manage.py test apps.inscripcion
"""
from datetime import date, timedelta

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.inscripcion.models import Eventos, Inscripcion, hoy_cordoba
from apps.usuarios.models import Persona


@override_settings(SECURE_SSL_REDIRECT=False,
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class AcreditacionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        call_command('datos_prueba', verbosity=0)
        cls.evento = Eventos.objects.get(nombreEvento='EVENTO DE PRUEBA')
        cls.evento.fechaEvento = date.today() + timedelta(days=2)
        cls.evento.save()
        cls.atleta = Persona.objects.get(cuil='20123456786')
        cls.atleta.last_name, cls.atleta.first_name, cls.atleta.dni = 'Gomez', 'Laura', '30111222'
        cls.atleta.save()
        cls.otro = Persona.objects.create_user(
            cuil='27888777666', username='otro', password='x', dni='28999000', domicilio='-', ciudad='-',
            telefono='-', fechaNacimiento=date(1985, 5, 5), first_name='Pedro', last_name='Diaz')
        cls.insc = Inscripcion.objects.create(
            persona=cls.atleta, eventoRelacionado=cls.evento, modalidad='Individual', distancia='Sprint',
            categoria='Elite', formaPago='1', montoDebeAbonar=1000, fechaPago=date.today(),
            obra_social='OSDE', emmac_file='media/eventos/emmac_certif/ok.png',
            control_pago=True, confirm_pago=True)
        cls.insc_otro = Inscripcion.objects.create(
            persona=cls.otro, eventoRelacionado=cls.evento, modalidad='Individual', distancia='Sprint',
            categoria='Elite', formaPago='1', montoDebeAbonar=1000, fechaPago=date.today(),
            obra_social='OSDE', numero=245)
        cls.voluntario = Persona.objects.create_user(
            cuil='20999888777', username='voluntario', password='x', dni='1', domicilio='-', ciudad='-',
            telefono='-', fechaNacimiento=date(1990, 1, 1), first_name='Vale')
        cls.voluntario.groups.add(Group.objects.get_or_create(name='Acreditador')[0])

    def url(self):
        return reverse('acreditacion_evento', args=[self.evento.pk])

    def test_atleta_comun_no_puede_entrar(self):
        self.client.force_login(self.atleta)
        r = self.client.get(reverse('acreditacion'))
        self.assertEqual(r.status_code, 302)
        r = self.client.get(self.url())
        self.assertEqual(r.status_code, 302)

    def test_sin_login_no_puede_entrar(self):
        r = self.client.get(reverse('acreditacion'))
        self.assertEqual(r.status_code, 302)

    def test_voluntario_ve_el_evento_en_la_lista(self):
        self.client.force_login(self.voluntario)
        r = self.client.get(reverse('acreditacion'))
        self.assertContains(r, 'EVENTO DE PRUEBA')
        self.assertContains(r, 'Acreditación')   # link en el menu lateral

    def _evento(self, nombre, dias):
        return Eventos.objects.create(
            año=2026, fechaEvento=hoy_cordoba() + timedelta(days=dias), temporada='x', tipo=self.evento.tipo,
            nombreEvento=nombre, lugar='-', cupo=1, contenido='-')

    def test_el_evento_sale_al_dia_siguiente_y_aparece_el_proximo(self):
        self.client.force_login(self.voluntario)
        Eventos.objects.update(fechaEvento=hoy_cordoba() - timedelta(days=1))
        self._evento('LEJANO A', 70)
        self._evento('LEJANO B', 70)
        self._evento('MUY LEJANO', 120)
        r = self.client.get(reverse('acreditacion'))
        self.assertEqual([e.nombreEvento for e in r.context['eventos']], ['LEJANO A', 'LEJANO B'])
        r = self.client.get(reverse('acreditacion'), {'anteriores': '1'})      # el voluntario no ve los anteriores
        self.assertNotContains(r, 'EVENTO DE PRUEBA')
        self._evento('HOY MISMO', 0)
        r = self.client.get(reverse('acreditacion'))
        self.assertEqual([e.nombreEvento for e in r.context['eventos']], ['HOY MISMO'])
        self.client.force_login(Persona.objects.create_user(
            cuil='20999888778', username='jefe', password='x', dni='2', domicilio='-', ciudad='-', telefono='-',
            fechaNacimiento=date(1990, 1, 1), is_staff=True))
        self.assertContains(self.client.get(reverse('acreditacion'), {'anteriores': '1'}), 'EVENTO DE PRUEBA')

    def test_ficha_muestra_si_es_federado(self):
        from apps.socio.models import Asociado, AsociadoTipo
        from apps.inscripcion.views_acreditacion import federado
        self.client.force_login(self.voluntario)
        self.assertContains(self.client.get(self.url(), {'id': self.insc_otro.pk}), 'No federado')
        tipo = AsociadoTipo.objects.create(tipoAsociado='Pleno', duracion=364)
        dia = self.evento.fechaEvento
        a = Asociado.objects.create(persona=self.otro, tipoAsociado=tipo, obra_social='-', inicio=dia - timedelta(days=10))
        self.assertEqual(federado(self.otro, dia)['estado'], 'pendiente')
        Asociado.objects.filter(pk=a.pk).update(estado=True)
        r = self.client.get(self.url(), {'id': self.insc_otro.pk})
        self.assertContains(r, '<b>Federado</b>')
        self.assertContains(r, f'{dia - timedelta(days=10):%d/%m/%Y} al {dia + timedelta(days=354):%d/%m/%Y}')
        # cuenta el dia del evento, no hoy
        self.assertEqual(federado(self.otro, dia + timedelta(days=355))['estado'], 'vencido')
        self.assertEqual(federado(self.otro, dia - timedelta(days=11))['estado'], 'no')

    def test_buscar_por_dni_abre_la_ficha(self):
        self.client.force_login(self.voluntario)
        r = self.client.get(self.url(), {'q': '30111222'})
        self.assertContains(r, 'Gomez, Laura')
        self.assertContains(r, 'OK PARA ACREDITAR')

    def test_buscar_por_apellido(self):
        self.client.force_login(self.voluntario)
        r = self.client.get(self.url(), {'q': 'gome'})
        self.assertContains(r, 'Gomez, Laura')

    def test_ficha_con_observaciones(self):
        self.client.force_login(self.voluntario)
        r = self.client.get(self.url(), {'id': self.insc_otro.pk})
        self.assertContains(r, 'REVISAR')
        self.assertContains(r, 'NO aprobada')
        self.assertContains(r, 'Falta certificado')

    def test_acreditar_guarda_numero_quien_y_cuando(self):
        self.client.force_login(self.voluntario)
        r = self.client.post(self.url(), {'inscripcion': self.insc.pk, 'accion': 'acreditar',
                                          'numero': '17', 'chip': '9017'}, follow=True)
        self.assertContains(r, 'acreditado/a con el Nº 17')
        self.insc.refresh_from_db()
        self.assertTrue(self.insc.acreditacion)
        self.assertEqual((self.insc.numero, self.insc.numero_chip), (17, 9017))
        self.assertEqual(self.insc.acreditado_por, self.voluntario)
        self.assertIsNotNone(self.insc.acreditado_en)
        r = self.client.get(self.url(), {'id': self.insc.pk})
        self.assertContains(r, 'Ya acreditado')
        self.assertContains(r, 'por Vale')

    def test_numero_repetido_no_acredita(self):
        self.client.force_login(self.voluntario)
        r = self.client.post(self.url(), {'inscripcion': self.insc.pk, 'accion': 'acreditar',
                                          'numero': '245'}, follow=True)
        self.assertContains(r, 'ya lo tiene')
        self.insc.refresh_from_db()
        self.assertFalse(self.insc.acreditacion)

    def test_quitar_acreditacion(self):
        self.client.force_login(self.voluntario)
        self.client.post(self.url(), {'inscripcion': self.insc.pk, 'accion': 'acreditar', 'numero': '18'})
        self.client.post(self.url(), {'inscripcion': self.insc.pk, 'accion': 'deshacer'})
        self.insc.refresh_from_db()
        self.assertFalse(self.insc.acreditacion)
        self.assertIsNone(self.insc.acreditado_por)
        self.assertEqual(self.insc.numero, 18)   # el numero queda, por si se vuelve a acreditar

    def test_no_se_puede_acreditar_inscripcion_de_otro_evento(self):
        otro_evento = Eventos.objects.exclude(pk=self.evento.pk).first()
        if not otro_evento:
            self.skipTest('datos_prueba tiene un solo evento')
        self.client.force_login(self.voluntario)
        r = self.client.post(reverse('acreditacion_evento', args=[otro_evento.pk]),
                             {'inscripcion': self.insc.pk, 'accion': 'acreditar'})
        self.assertEqual(r.status_code, 404)

    def test_listado_para_acreditar_y_acreditados(self):
        self.client.force_login(self.voluntario)
        r = self.client.get(self.url(), {'ver': 'pendientes'})
        self.assertContains(r, 'Gomez, Laura')          # aprobada y sin acreditar
        self.assertNotContains(r, 'Diaz, Pedro')        # sin aprobar
        r = self.client.get(self.url(), {'ver': 'sinaprobar'})
        self.assertContains(r, 'Diaz, Pedro')
        self.client.post(self.url(), {'inscripcion': self.insc.pk, 'accion': 'acreditar', 'numero': '20'})
        r = self.client.get(self.url(), {'ver': 'acreditados'})
        self.assertContains(r, 'Gomez, Laura')
        self.assertContains(r, 'est-acreditado')

    def test_acreditar_desde_el_listado_vuelve_al_listado(self):
        self.client.force_login(self.voluntario)
        r = self.client.get(self.url(), {'id': self.insc.pk, 'ver': 'pendientes'})
        self.assertContains(r, 'Volver al listado')
        r = self.client.post(self.url(), {'inscripcion': self.insc.pk, 'accion': 'acreditar',
                                          'numero': '21', 'ver': 'pendientes', 'mod': ''})
        self.assertRedirects(r, self.url() + '?ver=pendientes#i%d' % self.insc.pk, fetch_redirect_response=False)

    def test_aprobar_solo_administrador(self):
        self.client.force_login(self.voluntario)
        r = self.client.get(self.url(), {'id': self.insc_otro.pk})
        self.assertNotContains(r, 'value="aprobar"')
        self.client.post(self.url(), {'inscripcion': self.insc_otro.pk, 'accion': 'aprobar'})
        self.insc_otro.refresh_from_db()
        self.assertFalse(self.insc_otro.confirm_pago)
        admin = Persona.objects.filter(is_staff=True).first() or self.voluntario
        admin.is_staff = True
        admin.save()
        self.client.force_login(admin)              # ser staff no alcanza: hace falta el grupo Aprobador
        r = self.client.get(self.url(), {'id': self.insc_otro.pk})
        self.assertNotContains(r, 'value="aprobar"')
        admin.groups.add(Group.objects.get_or_create(name='Aprobador')[0])
        r = self.client.get(self.url(), {'id': self.insc_otro.pk})
        self.assertContains(r, 'value="aprobar"')
        # sin certificado no se aprueba nada
        self.client.post(self.url(), {'inscripcion': self.insc_otro.pk, 'accion': 'aprobar'})
        self.insc_otro.refresh_from_db()
        self.assertFalse(self.insc_otro.confirm_pago or self.insc_otro.control_pago)
        from apps.socio.emmac import registrar
        registrar(self.otro, self.evento.fechaEvento + timedelta(days=30))
        self.client.post(self.url(), {'inscripcion': self.insc_otro.pk, 'accion': 'aprobar'})
        self.insc_otro.refresh_from_db()
        self.assertTrue(self.insc_otro.confirm_pago and self.insc_otro.control_pago)


@override_settings(SECURE_SSL_REDIRECT=False,
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class TemporadaEnAcreditacionTests(TestCase):
    """En la ficha de acreditación se ve qué fechas de la temporada corrió el atleta."""

    @classmethod
    def setUpTestData(cls):
        from apps.inscripcion import resultados as res
        call_command('datos_prueba', verbosity=0)
        hoy = Eventos.objects.get(nombreEvento='EVENTO DE PRUEBA')
        hoy.fechaEvento, hoy.temporada = date.today(), '2026 / 2027'
        hoy.save()
        cls.hoy = hoy

        def evento(nombre, dias, temporada='2026 / 2027'):
            e = Eventos.objects.get(pk=hoy.pk)
            e.pk, e.nombreEvento, e.fechaEvento, e.temporada = None, nombre, date.today() - timedelta(days=dias), temporada
            e.save()
            return e
        cls.cross = evento('CROSS', 50)
        cls.f1_tria, cls.f1_dua = evento('FECHA 1 TRIA', 25), evento('FECHA 1 DUA', 25)
        cls.otra_temporada = evento('VIEJO', 400, '2025 / 2026')
        cls.atleta = Persona.objects.get(cuil='20123456786')
        cls.atleta.last_name, cls.atleta.first_name = 'Gomez', 'Laura'
        cls.atleta.save()
        base = dict(persona=cls.atleta, modalidad='Sprint', distancia='Sprint', categoria='Elite', formaPago='1',
                    montoDebeAbonar=1, fechaPago=date.today(), obra_social='-', confirm_pago=True)
        cls.insc = Inscripcion.objects.create(eventoRelacionado=hoy, **base)
        Inscripcion.objects.create(eventoRelacionado=cls.cross, acreditacion=True, **base)   # sin resultados cargados
        Inscripcion.objects.create(eventoRelacionado=cls.f1_dua, acreditacion=True, **base)
        Inscripcion.objects.create(eventoRelacionado=cls.otra_temporada, acreditacion=True, **base)
        txt = ('1|F1\n;SEXO|NOMBRE|CHIP|DORSAL|MODALIDAD|CATEGORIA|TIEMPO|POSICION|POS.SEX.|POS.CAT.|RITMO\n'
               'Femenino|Gomez Laura|TC1|1|DUATLON|Mujer|00:59:01.000|3|1|1|\n')
        res.preparar(cls.f1_dua, txt, 'f1.txt')
        cls.acreditador = Persona.objects.create_superuser(
            cuil='20111111112', username='jefe', password='x', email='j@x.com', dni='9', domicilio='-', ciudad='-',
            telefono='-', fechaNacimiento=date(1970, 1, 1))

    def test_ficha_muestra_las_fechas_corridas_de_la_temporada(self):
        self.client.force_login(self.acreditador)
        r = self.client.get(reverse('acreditacion_evento', args=[self.hoy.pk]), {'id': self.insc.pk})
        t = r.context['ficha']['temporada']
        self.assertEqual(t['corridas'], 2)
        self.assertEqual([f['fecha'] for f in t['fechas']], [self.cross.fechaEvento, self.f1_tria.fechaEvento])
        self.assertEqual(t['fechas'][1]['detalle']['resultado'].tiempo_texto, '00:59:01.000')
        self.assertContains(r, 'Temporada 2026 / 2027')
        self.assertContains(r, '<b>2</b> de 2 fechas corridas', html=True)
        self.assertContains(r, '00:59:01.000')
        self.assertNotContains(r, 'VIEJO')

    def test_acreditado_que_no_figura_en_resultados_no_cuenta(self):
        from apps.inscripcion.models import Resultado
        Resultado.objects.filter(persona=self.atleta).update(persona=None, inscripcion=None)
        self.client.force_login(self.acreditador)
        r = self.client.get(reverse('acreditacion_evento', args=[self.hoy.pk]), {'id': self.insc.pk})
        t = r.context['ficha']['temporada']
        self.assertEqual(t['corridas'], 1)
        self.assertTrue(t['fechas'][1]['detalle']['sin_llegada'])
        self.assertContains(r, 'acreditado, sin llegada')


@override_settings(SECURE_SSL_REDIRECT=False,
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class AcreditacionMenuTests(TestCase):
    """El staff entra desde Administracion y sigue viendo ese menu; el voluntario ve el suyo."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import Group
        call_command('datos_prueba', verbosity=0)
        cls.staff = Persona.objects.create_user(
            cuil='20999888777', username='staffm', password='x', dni='99988877', first_name='A', last_name='S',
            email='s@x.com', domicilio='-', ciudad='Cba', telefono='351', fechaNacimiento=date(1980, 1, 1), is_staff=True)
        cls.voluntario = Persona.objects.create_user(
            cuil='20999888776', username='volm', password='x', dni='99988876', first_name='V', last_name='M',
            email='v@x.com', domicilio='-', ciudad='Cba', telefono='351', fechaNacimiento=date(1980, 1, 1))
        cls.voluntario.groups.add(Group.objects.get_or_create(name='Acreditador')[0])

    def test_staff_ve_menu_de_administracion(self):
        self.client.force_login(self.staff)
        r = self.client.get(reverse('acreditacion'))
        self.assertContains(r, 'menu-secciones')
        self.assertContains(r, 'Volver a mi cuenta')

    def test_voluntario_ve_su_menu(self):
        self.client.force_login(self.voluntario)
        r = self.client.get(reverse('acreditacion'))
        self.assertNotContains(r, 'menu-secciones')
        self.assertContains(r, 'Mis inscripciones')
