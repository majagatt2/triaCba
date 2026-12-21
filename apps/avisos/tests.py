"""
Pruebas del EMMAC desde el portal y de la campanita (18/12/2026):
- "Mis certificados medicos (EMMAC)" del atleta: historial y "Subir EMMAC nuevo".
- "EMMAC a verificar" del staff: verificar, corregir el vencimiento, rechazar con motivo (aviso + email).
- Inscripciones: con EMMAC vigente no se pide; si se sube, queda en el historial y a verificar.
- Acreditacion: un EMMAC rechazado no cuenta.
- Campanita: numero, abrir aviso, contador para el icono de la app y numerito del menu.
"""
import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth.models import Group
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.avisos.models import Aviso
from apps.inscripcion.models import EventoCosto, Eventos, Inscripcion, hoy_cordoba
from apps.inscripcion.views_acreditacion import ficha
from apps.socio import emmac as srv
from apps.socio.models import Emmac
from apps.usuarios.models import Persona

MEDIA = tempfile.mkdtemp(prefix='triacba-test-media-')


def foto(nombre='emmac.png', kb=50, tipo='image/png'):
    return SimpleUploadedFile(nombre, b'x' * (kb * 1024), content_type=tipo)


def dias(n):
    return hoy_cordoba() + timedelta(days=n)


@override_settings(MEDIA_ROOT=MEDIA, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   SECURE_SSL_REDIRECT=False,
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class EmmacPortalTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        call_command('datos_prueba', verbosity=0)
        cls.evento = Eventos.objects.get(nombreEvento='EVENTO DE PRUEBA')
        cls.costo = EventoCosto.objects.filter(evento=cls.evento, asociado='2').first()
        cls.atleta = Persona.objects.get(cuil='20123456786')
        cls.atleta.emmacs.all().delete()
        cls.staff = Persona.objects.create_user(
            cuil='20999888777', username='staff1', password='x', dni='99988877', first_name='Ale',
            last_name='Staff', email='staff@x.com', domicilio='-', ciudad='Cba', telefono='351',
            fechaNacimiento=dias(-40 * 365), is_staff=True)
        cls.staff.groups.add(Group.objects.get_or_create(name='Aprobador')[0])

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def subir(self, **cambios):
        datos = {'archivo': foto(), 'emision': dias(-5).isoformat(), 'vencimiento': dias(300).isoformat()}
        datos.update(cambios)
        return self.client.post(reverse('mis_emmac'), datos)

    def pendiente(self, vence=300):
        return srv.subir_atleta(self.atleta, foto(), dias(-5), dias(vence))

    # --- Mis certificados medicos -------------------------------------------------------------
    def test_atleta_sube_emmac_y_queda_a_verificar(self):
        self.client.force_login(self.atleta)
        r = self.client.get(reverse('mis_emmac'))
        self.assertContains(r, 'Todavía no tenés un certificado cargado')
        r = self.subir()
        self.assertRedirects(r, reverse('mis_emmac'), fetch_redirect_response=False)
        e = self.atleta.emmacs.get()
        self.assertTrue(e.a_verificar)
        self.assertTrue(e.pendiente)
        self.assertEqual(e.origen, Emmac.ORIGEN_ATLETA)
        self.assertEqual(e.vencimiento, dias(300))
        self.assertTrue(e.archivo.name)
        r = self.client.get(reverse('mis_emmac'))
        self.assertContains(r, 'Declarado por vos')
        self.assertContains(r, 'Subir certificado')

    def test_fechas_invalidas(self):
        self.client.force_login(self.atleta)
        r = self.subir(emision=dias(3).isoformat())
        self.assertContains(r, 'no puede ser posterior a hoy')
        r = self.subir(vencimiento=dias(-1).isoformat(), emision=dias(-300).isoformat())
        self.assertContains(r, 'ya está vencido')
        r = self.subir(vencimiento=dias(-10).isoformat())
        self.assertContains(r, 'posterior a la emisión')
        r = self.subir(vencimiento=dias(800).isoformat())
        self.assertContains(r, 'más de 2 años desde la emisión')
        r = self.subir(archivo=foto('emmac.docx', tipo='application/msword'))
        self.assertContains(r, 'Subí una foto')
        self.assertFalse(self.atleta.emmacs.exists())

    def test_vencimiento_igual_al_cumple_queda_como_estimado(self):
        nac = self.atleta.fechaNacimiento
        emision = dias(-5)
        vence, fuente = srv.vencimiento_sugerido(emision, nac)
        e = srv.subir_atleta(self.atleta, foto(), emision, vence)
        self.assertEqual(e.fuente_vencimiento, fuente)
        e2 = srv.subir_atleta(self.atleta, foto(), emision, vence + timedelta(days=3))
        self.assertEqual(e2.fuente_vencimiento, Emmac.FUENTE_ATLETA)

    # --- EMMAC a verificar (staff) ------------------------------------------------------------
    def test_solo_staff(self):
        self.client.force_login(self.atleta)
        self.assertEqual(self.client.get(reverse('emmac_a_verificar')).status_code, 302)
        e = self.pendiente()
        self.client.post(reverse('emmac_revisar', args=[e.pk]), {'accion': 'rechazar', 'motivo': 'x'})
        e.refresh_from_db()
        self.assertFalse(e.rechazado)

    def test_verificar_corrigiendo_vencimiento(self):
        e = self.pendiente()
        self.client.force_login(self.staff)
        r = self.client.get(reverse('emmac_a_verificar'))
        self.assertContains(r, self.atleta.last_name.title())
        self.client.post(reverse('emmac_revisar', args=[e.pk]), {'accion': 'verificar', 'vencimiento': dias(280).isoformat()})
        e.refresh_from_db()
        self.assertTrue(e.verificado)
        self.assertFalse(e.pendiente)
        self.assertEqual(e.vencimiento, dias(280))
        self.assertEqual(e.fuente_vencimiento, Emmac.FUENTE_MANUAL)
        self.assertEqual(e.verificado_por, self.staff)
        aviso = Aviso.objects.get(persona=self.atleta)
        self.assertIn('corrigió el vencimiento', aviso.texto)
        self.assertEqual(srv.cantidad_pendientes(), 0)

    def test_rechazar_pide_motivo_avisa_y_manda_email(self):
        anterior = srv.registrar(self.atleta, dias(100), origen=Emmac.ORIGEN_ASOCIACION)
        e = self.pendiente()
        self.assertEqual(srv.emmac_actual(self.atleta), e)
        self.client.force_login(self.staff)
        self.client.post(reverse('emmac_revisar', args=[e.pk]), {'accion': 'rechazar', 'motivo': '  '})
        e.refresh_from_db()
        self.assertFalse(e.rechazado)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('emmac_revisar', args=[e.pk]), {'accion': 'rechazar', 'motivo': 'La foto no se lee'})
        e.refresh_from_db()
        self.assertTrue(e.rechazado)
        self.assertEqual(e.motivo_rechazo, 'La foto no se lee')
        self.assertEqual(srv.emmac_actual(self.atleta), anterior)   # el rechazado no cuenta
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('La foto no se lee', mail.outbox[0].alternatives[0][0])
        self.assertEqual(mail.outbox[0].to, [self.atleta.email])
        self.assertTrue(Aviso.objects.filter(persona=self.atleta, tipo='emmac_rechazado').exists())
        # el atleta ve el motivo y el formulario abierto
        self.client.force_login(self.atleta)
        r = self.client.get(reverse('mis_emmac'))
        self.assertContains(r, 'La foto no se lee')
        self.assertContains(r, 'rechazó el EMMAC')

    def test_verificar_un_rechazado_deshace_el_rechazo(self):
        e = self.pendiente()
        srv.rechazar(e, self.staff, 'error', avisar=False)
        srv.verificar(e, self.staff, avisar=False)
        e.refresh_from_db()
        self.assertFalse(e.rechazado)
        self.assertTrue(e.verificado)
        self.assertEqual(srv.emmac_actual(self.atleta), e)

    # --- Inscripciones ------------------------------------------------------------------------
    def datos_inscripcion(self, **cambios):
        d = {
            'eventoRelacionado': self.evento.id, 'modalidad': 'Individual', 'categoria': 'Elite',
            'distancia': 'Sprint', 'bici': 'Ruta', 'obra_social': 'OSDE', 'formaPago': str(self.costo.id),
            'montoDebeAbonar': self.costo.precio, 'montoAbonado': self.costo.precio, 'fechaPago': '2026-10-20',
            'comprobPago': foto('pago.pdf', 20, 'application/pdf'),
        }
        d.update(cambios)
        return d

    def test_con_emmac_vigente_no_se_pide(self):
        e = srv.registrar(self.atleta, self.evento.fechaEvento + timedelta(days=60), archivo='media/emmac/ya.png')
        self.client.force_login(self.atleta)
        r = self.client.get(reverse('inscribirme', args=[self.evento.id]))
        self.assertContains(r, 'Tu EMMAC ya está cargado')
        r = self.client.post(reverse('inscribirme', args=[self.evento.id]), self.datos_inscripcion())
        self.assertEqual(r.status_code, 302)
        insc = Inscripcion.objects.get(persona=self.atleta, eventoRelacionado=self.evento)
        self.assertEqual(insc.emmac_file.name, 'media/emmac/ya.png')
        self.assertEqual(self.atleta.emmacs.count(), 1)
        self.assertTrue(ficha(insc)['certificado_ok'])
        self.assertEqual(ficha(insc)['emmac'], e)

    def test_sin_emmac_se_sube_y_queda_en_el_historial(self):
        self.client.force_login(self.atleta)
        r = self.client.post(reverse('inscribirme', args=[self.evento.id]), self.datos_inscripcion())
        self.assertEqual(r.status_code, 200)            # sin EMMAC vigente, el archivo es obligatorio
        self.assertFalse(Inscripcion.objects.filter(persona=self.atleta).exists())
        r = self.client.post(reverse('inscribirme', args=[self.evento.id]), self.datos_inscripcion(
            emmac_file=foto(), emmac_emision=dias(-3).isoformat(), emmac_vencimiento=dias(330).isoformat()))
        self.assertEqual(r.status_code, 302)
        insc = Inscripcion.objects.get(persona=self.atleta, eventoRelacionado=self.evento)
        e = self.atleta.emmacs.get()
        self.assertTrue(e.pendiente)
        self.assertEqual(e.archivo.name, insc.emmac_file.name)
        self.assertIn('Inscripción', e.detalle_origen)
        f = ficha(insc)
        self.assertTrue(f['certificado_ok'])
        self.assertIn('EMMAC declarado por el atleta, todavía sin verificar.', f['alertas'])

    def test_emmac_que_vence_antes_del_evento(self):
        self.client.force_login(self.atleta)
        r = self.client.post(reverse('inscribirme', args=[self.evento.id]), self.datos_inscripcion(
            emmac_file=foto(), emmac_emision=dias(-300).isoformat(),
            emmac_vencimiento=(self.evento.fechaEvento - timedelta(days=1)).isoformat()))
        self.assertContains(r, 'vence antes del evento')
        self.assertFalse(Inscripcion.objects.filter(persona=self.atleta).exists())

    def test_acreditacion_emmac_rechazado_no_cuenta(self):
        self.client.force_login(self.atleta)
        self.client.post(reverse('inscribirme', args=[self.evento.id]), self.datos_inscripcion(
            emmac_file=foto(), emmac_emision=dias(-3).isoformat(), emmac_vencimiento=dias(330).isoformat()))
        insc = Inscripcion.objects.get(persona=self.atleta, eventoRelacionado=self.evento)
        srv.rechazar(self.atleta.emmacs.get(), self.staff, 'Es de otra persona', avisar=False)
        f = ficha(insc)
        self.assertFalse(f['certificado_ok'])
        self.assertIn('EMMAC rechazado: Es de otra persona', f['alertas'])

    def test_rechazo_desde_la_mesa_vuelve_a_la_mesa(self):
        e = self.pendiente()
        self.client.force_login(self.staff)
        volver = reverse('acreditacion_evento', args=[self.evento.id]) + '?id=1'
        r = self.client.post(reverse('emmac_revisar', args=[e.pk]),
                             {'accion': 'rechazar', 'motivo': 'Vencido', 'volver': volver})
        self.assertRedirects(r, volver, fetch_redirect_response=False)
        self.assertIn('rechazado', self.client.session['acreditacion_aviso']['texto'])

    # --- Campanita ----------------------------------------------------------------------------
    def test_campanita_y_numerito_del_staff(self):
        self.pendiente()
        self.client.force_login(self.staff)
        r = self.client.get(reverse('mis_avisos'))
        self.assertContains(r, '1 certificado a verificar')
        self.assertEqual(self.client.get(reverse('avisos_contador')).json(), {'total': 1})
        r = self.client.get(reverse('emmac_a_verificar'))
        self.assertContains(r, 'class="menu-numero">1<')
        self.assertContains(r, 'id="campanita-numero">1<')

    def test_aviso_del_atleta_se_lee_al_abrirlo(self):
        a = Aviso.objects.create(persona=self.atleta, titulo='Tu EMMAC fue rechazado', enlace=reverse('mis_emmac'))
        self.client.force_login(self.atleta)
        self.assertEqual(self.client.get(reverse('avisos_contador')).json(), {'total': 1})
        r = self.client.get(reverse('mis_emmac'))
        self.assertContains(r, 'Tu EMMAC fue rechazado')
        r = self.client.get(reverse('abrir_aviso', args=[a.pk]))
        self.assertRedirects(r, reverse('mis_emmac'), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse('avisos_contador')).json(), {'total': 0})
        # el aviso de otra persona no se puede abrir
        otro = Aviso.objects.create(persona=self.staff, titulo='x')
        self.assertEqual(self.client.get(reverse('abrir_aviso', args=[otro.pk])).status_code, 404)

    def test_atleta_no_ve_tareas_del_staff(self):
        self.pendiente()
        self.client.force_login(self.atleta)
        self.assertEqual(self.client.get(reverse('avisos_contador')).json(), {'total': 0})
