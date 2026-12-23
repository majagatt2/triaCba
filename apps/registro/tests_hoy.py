"""Hoy, ficha de la persona y registro de emails automaticos (22/12/2026)."""
from datetime import date, timedelta
from unittest import mock

from django.contrib.auth.models import Group
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.avisos.models import EmailEnviado, NotaPersona
from apps.inscripcion.models import Eventos, EventoTipo, Inscripcion, hoy_cordoba
from apps.registro.correo import enviar_html
from apps.requisitos import servicio as req
from apps.requisitos.models import Requisito
from apps.socio import emmac
from apps.tesoreria.tests import usuario


@override_settings(SECURE_SSL_REDIRECT=False, STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class HoyTests(TestCase):
    def setUp(self):
        self.ale = usuario('ale', is_staff=True)
        self.guada, self.ana = usuario('guada', is_staff=True), usuario('ana')      # como en produccion
        type(self.ana).objects.filter(pk=self.ana.pk).update(first_name='ana maría', last_name='gómez')
        self.ana.refresh_from_db()
        self.ale.groups.add(Group.objects.get_or_create(name='Aprobador')[0], Group.objects.get_or_create(name='Admin')[0])
        self.guada.groups.add(Group.objects.get_or_create(name='Aprobador de pagos')[0], Group.objects.get_or_create(name='Tesorería')[0])
        self.evento = Eventos.objects.create(
            año=2027, fechaEvento=hoy_cordoba() + timedelta(days=20), temporada='x', nombreEvento='STANDARD', lugar='Embalse', cupo=1, contenido='-',
            tipo=EventoTipo.objects.create(tipoEvento='Triatlón'))
        self.i = Inscripcion.objects.create(persona=self.ana, eventoRelacionado=self.evento, formaPago='1', montoDebeAbonar=1000, montoAbonado=1000,
                                            fechaPago=date(2026, 12, 14), obra_social='-')
        req.asegurar(self.i)
        self.cert = emmac.registrar(self.ana, hoy_cordoba() + timedelta(days=90))
        self.url = reverse('persona_ficha', args=[self.ana.pk])

    def entrar(self, quien):
        self.client.login(username=quien, password='x')

    def test_hoy_segun_permisos(self):
        self.entrar('ale')
        r = self.client.get(reverse('hoy'))
        for t in ('Inscripciones para revisar', 'Próximos eventos', 'STANDARD', 'Falta cargar cuándo y dónde se acredita'):
            self.assertContains(r, t)
        self.assertContains(self.client.get(reverse('index2')), 'Inscripciones para revisar')
        self.entrar('guada')
        r = self.client.get(reverse('hoy'))
        self.assertContains(r, 'Inscripciones para revisar')
        self.assertNotContains(r, 'ertificados a verificar')
        self.entrar('ana')
        self.assertNotContains(self.client.get(reverse('hoy')), 'STANDARD')

    def test_ficha_panel_y_salud(self):
        self.entrar('ale')
        r = self.client.get(self.url)
        self.assertContains(r, 'Gómez, Ana María')
        self.assertContains(r, 'Certificados médicos')
        self.assertContains(r, reverse('aprobaciones_ficha', args=[self.i.pk]))
        panel = self.client.get(self.url + '?panel=1').content.decode()
        self.assertNotIn('<html', panel)
        self.entrar('guada')
        r = self.client.get(self.url)
        self.assertContains(r, 'STANDARD')
        self.assertNotContains(r, 'Certificados médicos')
        self.assertNotContains(r, 'Certificado médico:')
        self.entrar('ana')
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.client.get(reverse('persona_buscar'), {'q': 'gomez'}).status_code, 302)

    def test_buscar(self):
        self.entrar('guada')
        self.assertRedirects(self.client.get(reverse('persona_buscar'), {'q': 'ana gómez'}), self.url)
        self.assertRedirects(self.client.get(reverse('persona_buscar'), {'q': self.ana.dni}), self.url)
        self.assertContains(self.client.get(reverse('persona_buscar'), {'q': 'zzz'}), 'Nadie coincide')
        self.assertContains(self.client.get(reverse('persona_buscar'), {'q': '@x.com'}), 'data-ficha')

    def test_notas(self):
        usuario('teso').groups.add(Group.objects.get(name='Tesorería'))            # sin ser staff
        self.entrar('teso')
        r = self.client.post(reverse('persona_nota', args=[self.ana.pk]), {'texto': 'Paga la madre', 'panel': '1'}, follow=True)
        self.assertContains(r, 'Paga la madre')
        n = NotaPersona.objects.get()
        otra = NotaPersona.objects.create(persona=self.ana, texto='de ale', autor=self.ale)
        self.client.post(reverse('persona_nota_borrar', args=[otra.pk]))
        self.client.post(reverse('persona_nota_borrar', args=[n.pk]))
        self.assertEqual(list(NotaPersona.objects.all()), [otra])

    def test_el_rechazo_queda_en_la_ficha_sin_el_link(self):
        with self.captureOnCommitCallbacks(execute=True):
            req.rechazar(self.i.requisitos.get(tipo=Requisito.PAGO), self.ale, 'El comprobante no se lee')
        e = EmailEnviado.objects.get(persona=self.ana)
        self.assertTrue(e.ok and 'El comprobante no se lee' in e.texto and 'http' not in e.texto)
        self.entrar('ale')
        self.assertContains(self.client.get(self.url), e.asunto)
        self.assertContains(self.client.get(reverse('emails_automaticos')), e.asunto)
        self.entrar('guada')
        self.assertContains(self.client.get(self.url), e.asunto)
        self.assertNotContains(self.client.get(self.url), 'pf-email')
        self.assertEqual(self.client.get(reverse('emails_automaticos')).status_code, 302)

    def test_claves_avisos_internos_y_fallas(self):
        datos = {'persona': self.ana, 'password': 'SECRETO', 'eventoRelacionado': self.evento, 'username': 'ana'}
        self.assertTrue(enviar_html('Gracias', 'email/bienvenida_inscripto.html', datos, ['ana@x.com']))
        self.assertTrue(enviar_html('ALERTA', 'email/alerta_admin_nuevoinscripto.html', datos, ['a@x.com']))
        self.assertEqual([(e.asunto, e.texto) for e in EmailEnviado.objects.all()], [('Gracias', '')])
        with mock.patch('django.core.mail.EmailMultiAlternatives.send', side_effect=OSError('sin red')), self.assertLogs('apps.registro.correo', 'ERROR'):
            self.assertFalse(enviar_html('No sale', 'email/bienvenida_inscripto.html', datos, ['ana@x.com']))
        self.assertEqual(EmailEnviado.objects.filter(ok=False).get().error, 'OSError: sin red')
        self.entrar('ale')
        self.assertContains(self.client.get(reverse('hoy')), 'Emails automáticos que no salieron')
        self.assertEqual(len(mail.outbox), 2)
