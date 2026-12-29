"""Requisitos por inscripcion, escritorio de aprobacion, reenvio, recordatorios y carga inicial (20/12/2026)."""
import shutil
import tempfile
from datetime import datetime, timedelta

from django.contrib.auth.models import Group
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.avisos.models import Aviso
from apps.inscripcion.models import EventoCosto, Eventos, Inscripcion, hoy_cordoba
from apps.inscripcion.views_acreditacion import ficha as ficha_mesa
from apps.requisitos import recordatorios
from apps.requisitos import servicio as srv
from apps.requisitos.models import Requisito
from apps.requisitos import views_carga
from apps.requisitos.views_carga import atletas, ultimos_eventos
from apps.socio import emmac as srv_emmac
from apps.socio.models import Emmac
from apps.usuarios.models import Persona

MEDIA = tempfile.mkdtemp(prefix='triacba-test-req-')


def archivo(nombre='c.png', tipo='image/png'):
    return SimpleUploadedFile(nombre, b'x' * 2000, content_type=tipo)


def dias(n):
    return hoy_cordoba() + timedelta(days=n)


@override_settings(MEDIA_ROOT=MEDIA, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   SECURE_SSL_REDIRECT=False,
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('datos_prueba', verbosity=0)
        cls.evento = Eventos.objects.get(nombreEvento='EVENTO DE PRUEBA')
        cls.evento.fechaEvento = dias(20)
        cls.evento.save()
        cls.costo = EventoCosto.objects.filter(evento=cls.evento, asociado='2').first()
        cls.atleta = Persona.objects.get(cuil='20123456786')
        cls.atleta.emmacs.all().delete()
        cls.ale = cls.persona('ale', 'Ale', is_staff=True)
        cls.ale.groups.add(Group.objects.get_or_create(name='Aprobador')[0])
        cls.guada = cls.persona('guada', 'Guada', is_staff=True)
        cls.guada.groups.add(Group.objects.get_or_create(name='Aprobador de pagos')[0])

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    n = 0

    @classmethod
    def persona(cls, usuario, nombre, nacimiento=None, **kw):
        Base.n += 1
        return Persona.objects.create_user(
            username=usuario, password='x', cuil=f'209998{Base.n:05d}', dni=f'9998{Base.n:04d}', first_name=nombre,
            last_name=nombre + 'ez', email=f'{usuario}@x.com', domicilio='-', ciudad='-', telefono='351',
            fechaNacimiento=nacimiento or dias(-40 * 365), **kw)

    def inscribir(self, persona=None, evento=None, certificado=True, **kw):
        persona, evento = persona or self.atleta, evento or self.evento
        if certificado:
            srv_emmac.subir_atleta(persona, archivo(), dias(-5), dias(200))
        i = Inscripcion.objects.create(**{**dict(
            persona=persona, eventoRelacionado=evento, modalidad='Individual', distancia='Sprint', categoria='Elite',
            formaPago=str(self.costo.id), montoDebeAbonar=self.costo.precio, montoAbonado=self.costo.precio,
            fechaPago=dias(-1), obra_social='OSDE', comprobPago='media/pagos/viejo.pdf'), **kw})
        srv.asegurar(i)
        i.refresh_from_db()
        return i

    def req(self, i, tipo):
        return i.requisitos.get(tipo=tipo)

    def estados(self, i):
        return dict(i.requisitos.values_list('tipo', 'estado'))

    def revisar(self, r, accion, seguir=False, **kw):
        ultimo = r.cambios.first()
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('requisito_revisar', args=[r.pk]),
                                    {'accion': accion, 'visto': ultimo.pk if ultimo else 0, **kw}, follow=seguir)


class CircuitoTests(Base):
    def test_cada_uno_por_separado_y_se_aprueba_sola(self):
        i = self.inscribir()
        self.assertEqual(self.estados(i), {'certificado': 'pendiente', 'pago': 'pendiente', 'deslinde': 'aprobado'})
        self.client.force_login(self.ale)
        r = self.client.get(reverse('aprobaciones'))
        self.assertContains(r, 'Empezar a revisar')
        self.assertContains(self.client.get(reverse('aprobaciones_ficha', args=[i.pk])), 'Avisarle por email')
        self.revisar(self.req(i, 'pago'), 'aprobar')
        i.refresh_from_db()
        self.assertTrue(i.control_pago)
        self.assertFalse(i.confirm_pago)
        self.revisar(self.req(i, 'certificado'), 'aprobar', vencimiento=dias(150).isoformat(), tipo='emmac')
        i.refresh_from_db()
        self.assertTrue(i.confirm_pago)
        e = self.atleta.emmacs.get()
        self.assertTrue(e.verificado)
        self.assertEqual(e.vencimiento, dias(150))
        self.assertTrue(Aviso.objects.filter(persona=self.atleta, tipo='inscripcion_ok').exists())
        self.assertEqual(self.client.get(reverse('avisos_contador')).json(), {'total': 0})

    def test_guada_solo_pagos(self):
        i = self.inscribir()
        self.client.force_login(self.guada)
        r = self.client.get(reverse('aprobaciones_ficha', args=[i.pk]))
        self.assertContains(r, 'Informó que pagó')
        self.assertNotContains(r, 'Certificado médico')
        self.assertEqual(self.revisar(self.req(i, 'certificado'), 'aprobar').status_code, 404)
        for url in ('emmac_a_verificar', 'aprobaciones_certificados', 'carga_inicial'):
            self.assertEqual(self.client.get(reverse(url)).status_code, 302)
        self.revisar(self.req(i, 'pago'), 'aprobar')
        self.assertEqual(self.estados(i)['pago'], 'aprobado')

    def test_staff_sin_grupo_no_entra(self):
        otro = self.persona('staff', 'Staff', is_staff=True, is_superuser=True)
        i = self.inscribir()
        self.client.force_login(otro)
        self.assertEqual(self.client.get(reverse('aprobaciones')).status_code, 302)
        self.assertEqual(self.revisar(self.req(i, 'pago'), 'aprobar').status_code, 302)
        self.assertEqual(self.estados(i)['pago'], 'pendiente')

    def test_rechazo_pago_email_link_y_reenvio(self):
        i = self.inscribir()
        self.client.force_login(self.ale)
        self.revisar(self.req(i, 'pago'), 'rechazar', motivo='  ')
        self.assertEqual(self.estados(i)['pago'], 'pendiente')
        self.revisar(self.req(i, 'pago'), 'rechazar', motivo='No se lee')
        self.assertEqual(len(mail.outbox), 1)
        html = mail.outbox[0].alternatives[0][0]
        self.assertIn('No se lee', html)
        r = self.req(i, 'pago')
        url = srv.url_reenvio(r)
        self.assertIn(url, html)
        self.assertContains(self.client.get(reverse('aprobaciones_esperando')), 'No se lee')
        self.client.logout()                         # el link anda sin entrar a la cuenta
        self.assertContains(self.client.get(url), 'No se lee')
        self.assertContains(self.client.post(url, {'monto': '1'}), 'obligatorio')
        self.client.post(url, {'archivo': archivo('nuevo.pdf', 'application/pdf'), 'monto': '30000'})
        i.refresh_from_db()
        r.refresh_from_db()
        self.assertEqual(r.estado, 'reenviado')
        self.assertIn('nuevo', i.comprobPago.name)
        self.assertEqual(i.montoAbonado, 30000)
        self.assertEqual(r.cambios.first().archivo_anterior, 'media/pagos/viejo.pdf')
        self.assertContains(self.client.get(url), 'Ya lo recibimos')
        nombre = i.comprobPago.name
        self.client.post(url, {'archivo': archivo('otro.pdf')})       # usado una vez, ya no cambia nada
        i.refresh_from_db()
        self.assertEqual(i.comprobPago.name, nombre)
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('aprobaciones') + '?reenviados=1'), 'reenviado')

    def test_rechazar_sin_avisar_y_avisar_despues(self):
        i = self.inscribir()
        self.client.force_login(self.ale)
        self.revisar(self.req(i, 'pago'), 'rechazar', motivo='No se lee', con_tilde='1')
        self.assertEqual((self.estados(i)['pago'], mail.outbox), ('rechazado', []))
        ficha = reverse('aprobaciones_ficha', args=[i.pk])
        for url in (ficha, reverse('aprobaciones_esperando')):
            self.assertContains(self.client.get(url), 'No se le avisó')
        self.revisar(self.req(i, 'pago'), 'avisar')
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotContains(self.client.get(ficha), 'No se le avisó')
        self.revisar(self.req(i, 'certificado'), 'rechazar', motivo='Borroso', con_tilde='1', avisar='1')
        self.assertEqual(len(mail.outbox), 2)

    def test_link_falso_o_evento_pasado(self):
        self.assertEqual(self.client.get(reverse('requisito_reenviar', args=['1:abc:def'])).status_code, 404)
        i = self.inscribir()
        r = self.req(i, 'pago')
        srv.rechazar(r, self.ale, 'x')
        Eventos.objects.filter(pk=self.evento.pk).update(fechaEvento=dias(-1))
        self.assertContains(self.client.get(srv.url_reenvio(r)), 'El evento ya pasó')

    def test_rechazo_certificado_un_solo_email_y_reemplazo_no_emmac(self):
        i = self.inscribir()
        self.client.force_login(self.ale)
        self.revisar(self.req(i, 'certificado'), 'rechazar', motivo='Borroso')
        self.assertEqual(len(mail.outbox), 1)
        viejo = self.atleta.emmacs.get()
        self.assertTrue(viejo.rechazado)
        url = srv.url_reenvio(self.req(i, 'certificado'))
        r = self.client.post(url, {'archivo': archivo(), 'tipo': 'otro', 'emision': dias(-360).isoformat()})
        self.assertContains(r, 'vence antes del evento')
        self.client.post(url, {'archivo': archivo(), 'tipo': 'otro', 'nombre_tipo': 'Dr. Paz', 'emision': dias(-10).isoformat()})
        r = self.req(i, 'certificado')
        self.assertEqual((r.estado, r.emmac.tipo, r.emmac.nombre_tipo), ('reenviado', 'otro', 'Dr. Paz'))
        self.assertEqual(r.emmac.vencimiento, srv_emmac.vencimiento_otro(dias(-10)))
        self.revisar(r, 'aprobar')
        self.assertEqual(self.estados(i)['certificado'], 'aprobado')
        self.assertIsNone(srv_emmac.emmac_actual(self.atleta))      # para el Kempes sigue sin EMMAC

    def test_valido_pero_no_alcanza_para_este_evento(self):
        i = self.inscribir()
        self.client.force_login(self.ale)
        r = self.req(i, 'certificado')
        resp = self.revisar(r, 'aprobar', vencimiento=dias(10).isoformat(), seguir=True)
        self.assertContains(resp, 'antes del evento')
        self.revisar(r, 'rechazar', motivo='Vence antes', solo_este_evento='1', vencimiento=dias(200).isoformat())
        self.assertEqual(self.estados(i)['certificado'], 'pendiente')      # con esa fecha si alcanzaba
        self.revisar(r, 'rechazar', motivo='Vence antes', solo_este_evento='1', vencimiento=dias(10).isoformat())
        e = self.atleta.emmacs.get()
        self.assertTrue(e.verificado and not e.rechazado)
        self.assertEqual(self.estados(i)['certificado'], 'rechazado')
        self.assertEqual(len(mail.outbox), 1)

    def test_si_cambio_mientras_lo_miraba_no_se_aplica(self):
        i = self.inscribir()
        r = self.req(i, 'pago')
        self.client.force_login(self.ale)
        self.client.post(reverse('requisito_revisar', args=[r.pk]), {'accion': 'aprobar', 'visto': '0'})
        self.assertEqual(self.estados(i)['pago'], 'pendiente')

    def test_siguiente_por_orden_de_inscripcion(self):
        a = self.inscribir()
        b = self.inscribir(self.persona('b', 'Bea'))
        c = self.inscribir(self.persona('c', 'Ceci'))
        self.client.force_login(self.guada)
        r = self.revisar(self.req(b, 'pago'), 'aprobar')
        self.assertRedirects(r, reverse('aprobaciones_ficha', args=[c.pk]), fetch_redirect_response=False)
        r = self.revisar(self.req(c, 'pago'), 'aprobar')
        self.assertRedirects(r, reverse('aprobaciones_ficha', args=[a.pk]), fetch_redirect_response=False)
        r = self.revisar(self.req(a, 'pago'), 'aprobar')
        self.assertRedirects(r, reverse('aprobaciones'), fetch_redirect_response=False)


class ReglasTests(Base):
    def test_certificado_ya_verificado_se_aprueba_solo(self):
        e = srv_emmac.registrar(self.atleta, dias(100))
        srv_emmac.verificar(e, self.ale)
        i = self.inscribir(certificado=False)
        self.assertEqual(self.estados(i)['certificado'], 'aprobado')
        self.assertTrue(self.req(i, 'certificado').automatico)

    def test_verificar_en_otra_pantalla_aprueba_el_requisito(self):
        i = self.inscribir()
        srv_emmac.verificar(self.atleta.emmacs.get(), self.ale)
        self.assertEqual(self.estados(i)['certificado'], 'aprobado')
        # corregir el vencimiento a una fecha anterior al evento lo reabre
        srv_emmac.actualizar(self.atleta.emmacs.get(), usuario=self.ale, vencimiento=dias(3))
        self.assertEqual(self.estados(i)['certificado'], 'pendiente')

    def test_evento_solo_emmac(self):
        Eventos.objects.filter(pk=self.evento.pk).update(pide_certificado='emmac')
        self.evento.refresh_from_db()
        e = srv_emmac.subir_atleta(self.atleta, archivo(), dias(-5), None, tipo='otro')
        srv_emmac.verificar(e, self.ale)
        i = self.inscribir(certificado=False)
        self.assertEqual(self.estados(i)['certificado'], 'pendiente')
        self.assertFalse(ficha_mesa(i)['certificado_ok'])

    def test_evento_gratuito_sin_certificado(self):
        Eventos.objects.filter(pk=self.evento.pk).update(pide_pago=False, pide_certificado='no')
        self.client.force_login(self.atleta)
        url = reverse('inscribirme', args=[self.evento.pk])
        r = self.client.get(url)
        self.assertNotContains(r, 'Comprobante de pago')
        self.assertNotContains(r, 'data-emmac-caja')
        r = self.client.post(url, {'eventoRelacionado': self.evento.id, 'modalidad': 'Individual', 'categoria': 'Elite',
                                   'distancia': 'Sprint', 'bici': 'Ruta', 'obra_social': 'OSDE'})
        self.assertEqual(r.status_code, 302)
        i = Inscripcion.objects.get(persona=self.atleta)
        self.assertEqual(self.estados(i), {'deslinde': 'aprobado'})
        self.assertTrue(i.confirm_pago)
        self.assertEqual(self.client.get(reverse('mis_inscripciones')).status_code, 200)

    def test_menor(self):
        i = self.inscribir(self.persona('nene', 'Nico', nacimiento=dias(-15 * 365)))
        self.assertEqual(self.estados(i)['menor'], 'pendiente')
        r = self.req(i, 'menor')
        srv.rechazar(r, self.ale, 'Faltan datos')
        self.client.post(srv.url_reenvio(r), {'responsable_tutor': 'Ana', 'dni_responsable': '20111222',
                                              'telefono_responsable': '351'})
        i.refresh_from_db()
        self.assertEqual((i.responsable_tutor, self.estados(i)['menor']), ('Ana', 'reenviado'))

    def test_cambia_lo_que_pide_el_evento(self):
        i = self.inscribir()
        self.evento.pide_pago = False
        self.evento.save()
        srv.evento_cambiado(self.evento)
        self.assertEqual(self.estados(i)['pago'], 'no_corresponde')
        srv_emmac.verificar(self.atleta.emmacs.get(), self.ale)
        i.refresh_from_db()
        self.assertTrue(i.confirm_pago)
        self.evento.pide_pago = True
        self.evento.save()
        srv.evento_cambiado(self.evento)          # las ya aprobadas no se tocan
        i.refresh_from_db()
        self.assertTrue(i.confirm_pago)

    def test_comando_conserva_lo_aprobado(self):
        i = self.inscribir(confirm_pago=True, control_pago=True)
        i.requisitos.all().delete()
        otra = self.inscribir(self.persona('o', 'Olga'), control_pago=True)
        otra.requisitos.all().delete()
        Inscripcion.objects.filter(pk=otra.pk).update(control_pago=True, confirm_pago=False)
        call_command('crear_requisitos', verbosity=0)
        self.assertFalse(Requisito.objects.exists())
        call_command('crear_requisitos', '--aplicar', verbosity=0)
        i.refresh_from_db()
        self.assertTrue(i.confirm_pago)
        self.assertEqual(self.estados(otra), {'certificado': 'pendiente', 'pago': 'aprobado', 'deslinde': 'aprobado'})
        self.assertEqual(len(mail.outbox), 0)

    def test_corregir_certificado_verificado(self):
        e = srv_emmac.registrar(self.atleta, dias(100))
        srv_emmac.verificar(e, self.ale)
        self.client.force_login(self.ale)
        url = reverse('aprobaciones_certificados')
        self.assertContains(self.client.get(url, {'q': self.atleta.dni}), 'Motivo del cambio')
        datos = {'certificado': e.pk, 'vencimiento': dias(90).isoformat(), 'tipo': 'emmac'}
        self.client.post(url, datos)
        e.refresh_from_db()
        self.assertEqual(e.vencimiento, dias(100))      # sin motivo no cambia
        self.client.post(url, {**datos, 'motivo': 'Mal leído'})
        e.refresh_from_db()
        self.assertEqual((e.vencimiento, e.verificado), (dias(90), True))
        self.client.force_login(self.atleta)
        self.assertContains(self.client.get(reverse('mis_emmac')), 'Modificado: el vencimiento')

    def test_admin_borra_y_no_edita_aprobado(self):
        jefe = self.persona('jefe', 'Jefe', is_staff=True, is_superuser=True)
        i = self.inscribir()
        self.client.force_login(jefe)
        self.assertEqual(self.client.get(reverse('admin:inscripcion_inscripcion_changelist')).status_code, 200)
        r = self.client.get(reverse('admin:inscripcion_inscripcion_change', args=[i.pk]))
        self.assertNotContains(r, 'name="confirm_pago"')
        self.client.post(reverse('admin:inscripcion_inscripcion_delete', args=[i.pk]), {'post': 'yes'})
        self.assertFalse(Inscripcion.objects.filter(pk=i.pk).exists())


class AprobadasAntesTests(Base):
    """Las aprobadas antes del escritorio siguen aprobadas, pero su certificado se verifica igual."""

    def test_con_certificado_en_el_historial(self):
        e = srv_emmac.registrar(self.atleta, dias(200))
        i = self.inscribir(certificado=False, confirm_pago=True, control_pago=True)
        i.requisitos.all().delete()
        call_command('crear_requisitos', '--aplicar', verbosity=0)
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('emmac_a_verificar')), self.atleta.last_name.title())
        srv_emmac.verificar(e, self.ale)
        i.refresh_from_db()
        self.assertTrue(i.confirm_pago)

    def test_sin_fechas_cargadas(self):
        i = self.inscribir(certificado=False, confirm_pago=True, control_pago=True, emmac_file='media/eventos/x.png')
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('emmac_a_verificar')), 'sin fechas cargadas')
        url = reverse('carga_inicial_ficha', args=[i.pk]) + '?grupo=proximos'
        self.assertContains(self.client.get(url), 'Verificar')
        datos = {'tipo': 'emmac', 'emision': dias(-50).isoformat()}
        self.client.post(url, {**datos, 'vencimiento': dias(100).isoformat()})
        self.assertEqual(self.req(i, 'certificado').emmac, self.atleta.emmacs.get())
        i.refresh_from_db()
        self.assertTrue(i.confirm_pago)
        # si al mirarlo resulta que vence antes del evento, vuelve a revision
        self.client.post(url, {**datos, 'vencimiento': dias(5).isoformat()})
        i.refresh_from_db()
        self.assertFalse(i.confirm_pago)
        self.assertEqual(self.estados(i)['certificado'], 'pendiente')


class SoloUnTipoTests(Base):
    def test_un_dia_solo_certificados(self):
        a, b = self.inscribir(), self.inscribir(self.persona('b', 'Bea'))
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('aprobaciones') + '?ver=certificado'), '?ver=certificado"')
        r = self.client.get(reverse('aprobaciones_ficha', args=[a.pk]) + '?ver=certificado')
        self.assertNotContains(r, 'Informó que pagó')
        r = self.revisar(self.req(a, 'certificado'), 'aprobar', ver='certificado')
        self.assertRedirects(r, reverse('aprobaciones_ficha', args=[b.pk]) + '?ver=certificado', fetch_redirect_response=False)
        self.assertEqual(self.estados(a)['pago'], 'pendiente')


class NotasYQuitarTests(Base):
    def test_nota_al_aprobar_un_pago(self):
        i = self.inscribir()
        self.client.force_login(self.ale)
        self.revisar(self.req(i, 'pago'), 'aprobar', nota='Promoción especial')
        r = self.req(i, 'pago')
        self.assertEqual((r.estado, r.nota), ('aprobado', 'Promoción especial'))
        self.assertIn('Nota: Promoción especial', r.cambios.first().detalle)
        self.assertContains(self.client.get(reverse('aprobaciones_ficha', args=[i.pk])), 'Nota: Promoción especial')
        self.revisar(r, 'rechazar', motivo='Me equivoqué')
        self.assertEqual(self.req(i, 'pago').nota, '')

    def test_nota_al_aprobar_un_certificado(self):
        i = self.inscribir()
        self.client.force_login(self.ale)
        self.revisar(self.req(i, 'certificado'), 'aprobar', nota='Lo confirmé con el médico')
        r = self.req(i, 'certificado')
        self.assertEqual((r.estado, r.nota), ('aprobado', 'Lo confirmé con el médico'))
        self.assertIn('Nota: Lo confirmé', srv_emmac.ultima_verificacion(r.emmac).motivo)

    def test_quitar_verificacion_reabre(self):
        i = self.inscribir()
        e = self.atleta.emmacs.get()
        srv_emmac.verificar(e, self.ale)
        self.assertEqual(self.estados(i)['certificado'], 'aprobado')
        e.refresh_from_db()
        self.client.force_login(self.ale)
        url = reverse('aprobaciones_certificados')
        self.client.post(url, {'certificado': e.pk, 'accion': 'quitar'})
        e.refresh_from_db()
        self.assertTrue(e.verificado)                      # sin motivo no se quita
        self.client.post(url, {'certificado': e.pk, 'accion': 'quitar', 'motivo': 'Fecha dudosa'})
        e.refresh_from_db()
        self.assertFalse(e.verificado)
        self.assertTrue(e.a_verificar)
        self.assertEqual(self.estados(i)['certificado'], 'pendiente')
        self.assertEqual(len(mail.outbox), 0)


class RecordatorioTests(Base):
    def en(self, dia, hora=12):
        d = dias(dia)
        return datetime(d.year, d.month, d.day, hora, tzinfo=recordatorios.ZONA)

    def correr(self, dia, hora=12):
        real = srv.hoy_cordoba
        srv.hoy_cordoba = lambda: dias(dia)
        try:
            return recordatorios.enviar_recordatorios(self.en(dia, hora))
        finally:
            srv.hoy_cordoba = real

    def test_a_los_3_dias_y_todos_los_dias_al_final(self):
        i = self.inscribir()
        srv.rechazar(self.req(i, 'pago'), self.ale, 'No se lee')
        Requisito.objects.filter(tipo='pago').update(revisado_en=self.en(0))
        esperado = {3: 1, 17: 1, 18: 1, 19: 1}         # el evento es el dia 20
        self.assertEqual({d: n for d in range(0, 22) if (n := self.correr(d))}, esperado)
        self.assertIn('Recordatorio', mail.outbox[-1].subject)

    def test_horario_cupo_y_reenviado(self):
        i = self.inscribir()
        r = self.req(i, 'pago')
        srv.rechazar(r, self.ale, 'No se lee')
        Requisito.objects.filter(pk=r.pk).update(revisado_en=self.en(-4))
        self.assertEqual(self.correr(0, hora=3), 0)
        with self.settings(REQUISITOS_LIMITE_DIARIO=0):
            self.assertEqual(self.correr(0), 0)
        Requisito.objects.filter(pk=r.pk).update(estado='reenviado')
        self.assertEqual(self.correr(0), 0)


class CargaInicialTests(Base):
    def setUp(self):
        self.pasados = []
        for n in range(4):
            e = Eventos.objects.get(pk=self.evento.pk)
            e.pk, e.nombreEvento, e.fechaEvento = None, f'PASADO {n}', dias(-10 * (n + 1))
            if n == 3:                                   # antes del comienzo de la carga inicial: no cuenta
                e.fechaEvento = views_carga.DESDE - timedelta(days=1)
            e.save()
            self.pasados.append(e)
        self.bea = self.persona('bea', 'Bea')
        for k, e in enumerate(self.pasados):
            self.vieja(self.atleta, e, f'media/eventos/a{k}.png')
        self.de_bea = self.vieja(self.bea, self.pasados[1], 'media/eventos/b.pdf')
        self.client.force_login(self.ale)

    def vieja(self, persona, evento, nombre):
        return Inscripcion.objects.create(
            persona=persona, eventoRelacionado=evento, formaPago='1', montoDebeAbonar=1, fechaPago=evento.fechaEvento,
            obra_social='-', emmac_file=nombre, creado=timezone.now() - timedelta(days=30))

    def test_eventos_desde_el_17_10_sin_repetir(self):
        self.assertEqual(ultimos_eventos(), self.pasados[:3])
        filas = atletas(ultimos_eventos())
        self.assertEqual({f['p'].pk: len(f['archivos']) for f in filas}, {self.atleta.pk: 3, self.bea.pk: 1})
        self.assertContains(self.client.get(reverse('carga_inicial')), '<b>0</b> de 2 listos')

    def test_verificar_y_seguir(self):
        filas = atletas(ultimos_eventos())
        uno = filas[0]['p']
        url = reverse('carga_inicial_ficha', args=[filas[0]['id']])
        self.assertContains(self.client.get(url), 'Verificar y seguir')
        self.assertContains(self.client.post(url, {'tipo': 'emmac'}), 'Cargá la fecha de emisión')
        r = self.client.post(url, {'tipo': 'otro', 'emision': dias(-100).isoformat()})
        self.assertRedirects(r, reverse('carga_inicial_ficha', args=[filas[1]['id']]), fetch_redirect_response=False)
        e = uno.emmacs.get()
        self.assertTrue(e.verificado)
        self.assertEqual((e.fecha_emision, e.vencimiento, e.tipo), (dias(-100), srv_emmac.vencimiento_otro(dias(-100)), 'otro'))
        self.assertEqual(e.verificado_por, self.ale)
        # repetir sobre el mismo archivo corrige, no duplica; un certificado ya vencido tambien se carga
        self.client.post(url, {'tipo': 'emmac', 'emision': dias(-300).isoformat(), 'vencimiento': dias(-2).isoformat()})
        e = uno.emmacs.get()
        self.assertEqual((e.tipo, e.vencimiento), ('emmac', dias(-2)))
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(Aviso.objects.exists())

    def test_emmac_con_vigencia_de_mas_de_un_anio(self):
        """La Provincia da vigencias de mas de un año (14 meses): vale la fecha impresa."""
        emision = dias(-69)
        self.client.post(reverse('carga_inicial_ficha', args=[self.de_bea.pk]),
                         {'tipo': 'emmac', 'emision': emision.isoformat(),
                          'vencimiento': (emision + timedelta(days=426)).isoformat()})
        self.assertEqual(self.bea.emmacs.get().vencimiento, emision + timedelta(days=426))

    def test_verificado_se_corrige_o_se_quita(self):
        filas = atletas(ultimos_eventos())
        url = reverse('carga_inicial_ficha', args=[filas[0]['id']])
        datos = {'tipo': 'emmac', 'emision': dias(-100).isoformat(), 'vencimiento': dias(200).isoformat()}
        self.client.post(url, {**datos, 'nota': 'Revisado con la foto grande'})
        r = self.client.get(url)
        self.assertContains(r, 'Guardar corrección')
        self.assertContains(r, 'Revisado con la foto grande')
        self.assertNotContains(r, 'Verificar y seguir')
        self.assertRedirects(self.client.post(url, {**datos, 'vencimiento': dias(210).isoformat()}), url,
                             fetch_redirect_response=False)
        e = filas[0]['p'].emmacs.get()
        self.assertEqual((e.vencimiento, e.verificado), (dias(210), True))
        self.client.post(url, {'accion': 'quitar', 'motivo': 'No era'})
        e.refresh_from_db()
        self.assertFalse(e.verificado)
        self.assertContains(self.client.get(url), 'Verificar y seguir')

    def test_no_pisa_un_emmac_cargado_despues(self):
        nuevo = srv_emmac.registrar(self.bea, dias(300))
        self.client.post(reverse('carga_inicial_ficha', args=[self.de_bea.pk]),
                         {'tipo': 'emmac', 'emision': dias(-300).isoformat(), 'vencimiento': dias(20).isoformat()})
        self.assertEqual(srv_emmac.emmac_actual(self.bea), nuevo)
        self.assertEqual(self.bea.emmacs.count(), 2)
