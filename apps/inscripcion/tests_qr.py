"""QR del atleta, emails, recordatorio, lectura en la mesa y correccion de datos (22/12/2026)."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth.models import Group
from django.core import mail
from django.test import override_settings
from django.urls import reverse

from apps.inscripcion import qr
from apps.inscripcion.models import (ImpresionStickers, EventoBici, EventoCategoria, EventoCosto, EventoDistancia, EventoFormasPago,
                                     EventoModalidade, Eventos, Inscripcion, ModalidadEventos)
from apps.requisitos import servicio as srv
from apps.requisitos.tests import Base, dias

ZONA = ZoneInfo('America/Argentina/Cordoba')


def a_las(dia, hora):
    return datetime(dia.year, dia.month, dia.day, hora, 10, tzinfo=ZONA)


class QrBase(Base):
    def setUp(self):
        self.i = self.inscribir()
        srv.asegurar(self.i)
        self.url = reverse('acreditacion_evento', args=[self.evento.pk])

    def aprobar(self, i=None):
        i = i or self.i
        with self.captureOnCommitCallbacks(execute=True):
            srv.aprobar_todo(i, self.ale)
        i.refresh_from_db()

    def impresion(self, juego='K7'):
        return ImpresionStickers.objects.create(juego=juego, desde=1, hasta=500)

    def voluntario(self):
        v = self.persona('mesa', 'Vale')
        v.groups.add(Group.objects.get_or_create(name='Acreditador')[0])
        return v


class QrEmailTests(QrBase):
    def test_firma(self):
        t = qr.token(self.i)
        self.assertEqual(qr.inscripcion_del_qr(qr.url_atleta(self.i)), self.i)
        for malo in ('', 'hola', f'/qr/{t[:-1]}x/', f'/qr/zz-{t.split("-", 1)[1]}/', '/n/245-K7-B/'):
            self.assertIsNone(qr.inscripcion_del_qr(malo), malo)
        self.assertEqual(qr.leer_sticker('https://portal.triatloncordoba.org/n/245-K7-B/'), {'numero': 245, 'juego': 'K7', 'pieza': 'B'})
        self.assertIsNone(qr.leer_sticker('30111222'))

    def test_al_aprobar_sale_un_solo_email_con_el_qr_adentro(self):
        self.aprobar()
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertIn('Inscripción aprobada', m.subject)
        self.assertIn('cid:qr', m.alternatives[0][0])
        self.assertEqual(m.attachments[0]['Content-ID'], '<qr>')
        self.assertIn('multipart/related', m.message().as_string())
        # se reabre y se vuelve a aprobar: no se repite
        pago = self.i.requisitos.get(tipo='pago')
        with self.captureOnCommitCallbacks(execute=True):
            srv.rechazar(pago, self.ale, 'No se lee')
            mail.outbox.clear()
            pago.refresh_from_db()
            srv.aprobar(pago, self.ale)
        self.i.refresh_from_db()
        self.assertTrue(self.i.confirm_pago)
        self.assertFalse([m for m in mail.outbox if 'QR' in m.subject])

    def test_si_gmail_falla_se_aprueba_igual_y_lo_reintenta_la_tarea(self):
        with override_settings(EMAIL_BACKEND='no.existe'):
            with self.assertLogs('apps.registro.correo', 'ERROR'):
                self.aprobar()
        self.assertTrue(self.i.confirm_pago and self.i.qr_pendiente)
        self.assertEqual(qr.enviar_pendientes(a_las(dias(0), 3)), 0)           # de noche no
        self.assertEqual(qr.enviar_pendientes(a_las(dias(0), 10)), 1)
        self.assertEqual(qr.enviar_pendientes(a_las(dias(0), 11)), 0)

    def test_recordatorio_el_dia_anterior_con_hora_y_lugar(self):
        self.aprobar()
        Inscripcion.objects.update(qr_enviado_en=a_las(dias(-5), 10))
        mail.outbox.clear()
        vispera = self.evento.fechaEvento - timedelta(days=1)
        self.assertEqual(qr.enviar_pendientes(a_las(vispera, 10)), 0)          # sin hora de acreditacion no sale
        Eventos.objects.update(acreditacion_cuando='Domingo de 6 a 7 h', acreditacion_lugar='Club Náutico')
        self.assertEqual(qr.enviar_pendientes(a_las(vispera - timedelta(days=1), 10)), 0)
        with self.settings():
            hoy = qr.hoy_cordoba
            qr.hoy_cordoba = lambda: vispera
            try:
                self.assertEqual(qr.enviar_pendientes(a_las(vispera, 10)), 1)
                self.assertEqual(qr.enviar_pendientes(a_las(vispera, 11)), 0)
            finally:
                qr.hoy_cordoba = hoy
        cuerpo = mail.outbox[0].alternatives[0][0]
        self.assertIn('Mañana', mail.outbox[0].subject)
        self.assertIn('Domingo de 6 a 7 h', cuerpo)
        self.assertIn('Club Náutico', cuerpo)

    def test_cupo_compartido_con_los_masivos(self):
        from apps.emails.envios import cupo_disponible
        antes = cupo_disponible()
        self.aprobar()
        self.assertEqual(cupo_disponible(), antes - 1)

    def test_mis_inscripciones(self):
        url = reverse('mis_inscripciones')
        self.client.force_login(self.atleta)
        self.assertNotContains(self.client.get(url), 'Tu QR para acreditarte')
        self.aprobar()
        self.assertContains(self.client.get(url), 'Tu QR para acreditarte')
        Inscripcion.objects.update(acreditacion=True)
        self.assertNotContains(self.client.get(url), 'Tu QR para acreditarte')
        Inscripcion.objects.update(acreditacion=False)
        Eventos.objects.update(fechaEvento=dias(-1))
        self.assertNotContains(self.client.get(url), 'Tu QR para acreditarte')

    def test_abierto_con_la_camara_comun(self):
        url = reverse('qr_abierto', args=[qr.token(self.i)])
        r = self.client.get(url)
        self.assertContains(r, 'mesa de acreditación')
        self.assertNotContains(r, self.atleta.last_name)
        self.assertEqual(self.client.get(url[:-2] + '_/').status_code, 404)
        self.assertContains(self.client.get('/n/245-K7-B/'), 'Corredor Nº 245')
        self.client.force_login(self.voluntario())
        self.assertRedirects(self.client.get(url), f'{self.url}?id={self.i.pk}', fetch_redirect_response=False)


class MesaTests(QrBase):
    def leer(self, texto):
        return self.client.post(reverse('acreditacion_leer_qr', args=[self.evento.pk]), {'texto': texto})

    def test_leer_qr(self):
        self.client.force_login(self.atleta)
        self.assertNotEqual(self.leer(qr.url_atleta(self.i)).status_code, 200)
        self.client.force_login(self.voluntario())
        self.assertEqual(self.leer(qr.url_atleta(self.i)).json(), {'ir': f'{self.url}?id={self.i.pk}'})
        self.assertIn('no es de una inscripción', self.leer('https://otra.cosa/').json()['error'])
        self.assertIn('ninguna tanda', self.leer('/n/245-K7-K/').json()['error'])
        self.impresion()
        self.assertIn('sin entregar', self.leer('/n/245-K7-K/').json()['error'])
        self.assertIn('no corresponde', self.leer('/n/999-K7-K/').json()['error'])
        otro = Eventos.objects.create(año=2026, fechaEvento=dias(20), temporada='x', tipo=self.evento.tipo,
                                      nombreEvento='OTRA CARRERA', lugar='-', cupo=1, contenido='-')
        j = Inscripcion.objects.create(persona=self.atleta, eventoRelacionado=otro, formaPago='1', montoDebeAbonar=0,
                                       fechaPago=dias(0), obra_social='-')
        self.assertIn('OTRA CARRERA', self.leer(qr.url_atleta(j)).json()['error'])

    def test_sin_aprobar_no_se_acredita(self):
        self.client.force_login(self.voluntario())
        r = self.client.get(self.url, {'id': self.i.pk})
        self.assertNotContains(r, 'value="acreditar"')
        self.assertContains(r, 'No se puede acreditar todavía')
        r = self.client.post(self.url, {'inscripcion': self.i.pk, 'accion': 'acreditar', 'numero': '5'}, follow=True)
        self.assertContains(r, 'no está aprobada')
        self.i.refresh_from_db()
        self.assertFalse(self.i.acreditacion)
        self.aprobar()
        self.assertContains(self.client.get(self.url, {'id': self.i.pk}), 'value="acreditar"')

    def test_acreditar_con_el_sticker(self):
        self.aprobar()
        self.client.force_login(self.voluntario())
        datos = {'inscripcion': self.i.pk, 'accion': 'acreditar', 'numero': '245', 'sticker': 'https://x/n/245-K7-K/'}
        self.assertContains(self.client.post(self.url, datos, follow=True), 'ninguna tanda')
        self.i.refresh_from_db()
        self.assertFalse(self.i.acreditacion)
        self.impresion()
        self.client.post(self.url, datos)
        self.i.refresh_from_db()
        self.assertEqual((self.i.numero, self.i.juego_stickers), (245, 'K7'))
        self.assertEqual(self.leer('/n/245-K7-B/').json(), {'ir': f'{self.url}?id={self.i.pk}'})
        self.client.post(self.url, {**datos, 'numero': '246'})                  # tipeo otro: el sticker no vale
        self.i.refresh_from_db()
        self.assertEqual((self.i.numero, self.i.juego_stickers), (246, ''))
        otro = Eventos.objects.create(año=2026, fechaEvento=dias(-90), temporada='x', tipo=self.evento.tipo,
                                      nombreEvento='CARRERA VIEJA', lugar='-', cupo=1, contenido='-')
        Inscripcion.objects.create(persona=self.atleta, eventoRelacionado=otro, formaPago='1', montoDebeAbonar=0,
                                   fechaPago=dias(-95), obra_social='-', numero=300, juego_stickers='K7')
        r = self.client.post(self.url, {**datos, 'numero': '300', 'sticker': '/n/300-K7-K/'}, follow=True)
        self.assertContains(r, 'CARRERA VIEJA')                                # ya entregado en otra carrera
        self.i.refresh_from_db()
        self.assertEqual(self.i.numero, 246)
        self.impresion('M3')                                                    # tanda nueva que repite el 245
        self.client.post(self.url, {**datos, 'sticker': '/n/245-M3-K/'})
        self.assertIn('otra tanda', self.leer('/n/245-K7-B/').json()['error'])
        self.assertEqual(self.leer('/n/245-M3-B/').json(), {'ir': f'{self.url}?id={self.i.pk}'})


class CorregirTests(QrBase):
    def setUp(self):
        super().setUp()
        super_sprint = ModalidadEventos.objects.create(
            evento=self.evento, modalidad=EventoModalidade.objects.create(modalidad='SuperSprint'))
        super_sprint.distancia_disponible.add(EventoDistancia.objects.create(distancia='Super'))
        super_sprint.bici_disponible.add(EventoBici.objects.get(bici='Ruta'))
        super_sprint.categoria_disponible.add(
            EventoCategoria.objects.create(categoria='Mayores', edad_desde=18),
            EventoCategoria.objects.create(categoria='Menores', edad_hasta=17))
        forma = EventoFormasPago.objects.first()
        c = EventoCosto.objects.create(evento=self.evento, asociado='2', formaPago=forma, precio=15000)
        c.modalidades.add(super_sprint)
        individual = ModalidadEventos.objects.get(evento=self.evento, modalidad__modalidad='Individual')
        self.costo.modalidades.add(individual)
        Inscripcion.objects.filter(pk=self.i.pk).update(formaPago=str(self.costo.pk), bici='MTB', montoAbonado=25000)
        self.aprobar()

    def corregir(self, quien, **datos):
        self.client.force_login(quien)
        r = self.client.post(self.url, {'inscripcion': self.i.pk, 'accion': 'corregir', **datos}, follow=True)
        self.i.refresh_from_db()
        return r

    def test_bici(self):
        r = self.corregir(self.voluntario(), bici='Ruta')
        self.assertContains(r, 'Bici: MTB → Ruta')
        self.assertEqual(self.i.bici, 'Ruta')
        self.assertEqual(self.i.cambios.get().usuario.username, 'mesa')
        self.assertContains(self.corregir(self.ale, bici='Inventada'), 'no corresponde')
        self.assertContains(self.corregir(self.ale, bici='Ruta'), 'No había nada para cambiar')
        self.assertEqual(self.i.cambios.count(), 1)

    def test_modalidad_con_categoria_y_aviso_de_pago(self):
        r = self.corregir(self.voluntario(), modalidad='SuperSprint', distancia='Super', categoria='Menores', bici='Ruta')
        self.assertContains(r, 'no corresponde a SuperSprint')
        self.assertEqual(self.i.modalidad, 'Individual')
        r = self.corregir(self.ale, modalidad='SuperSprint', distancia='Super', categoria='Mayores', bici='Ruta')
        self.assertContains(r, 'abonó $25.000 y esta modalidad cuesta $15.000')
        self.assertEqual((self.i.modalidad, self.i.distancia, self.i.categoria), ('SuperSprint', 'Super', 'Mayores'))
        self.assertTrue(self.i.confirm_pago)

    def test_nacimiento_solo_staff(self):
        antes = self.atleta.fechaNacimiento
        self.corregir(self.voluntario(), fechaNacimiento='2001-02-03')
        self.atleta.refresh_from_db()
        self.assertEqual(self.atleta.fechaNacimiento, antes)
        self.corregir(self.ale, fechaNacimiento='2001-02-03')
        self.atleta.refresh_from_db()
        self.assertEqual(self.atleta.fechaNacimiento, date(2001, 2, 3))
        self.assertTrue(self.i.confirm_pago)
        self.assertContains(self.corregir(self.ale, fechaNacimiento='2031-02-03'), 'Revisá la fecha')

    def test_si_resulta_menor_vuelve_a_revision(self):
        r = self.corregir(self.ale, fechaNacimiento=dias(-15 * 365).isoformat())
        self.assertContains(r, 'es menor')
        self.assertFalse(self.i.confirm_pago)
        self.assertNotContains(r, 'value="acreditar"')
