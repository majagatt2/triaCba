"""Alta y renovacion de asociado con requisitos: pedido, aprobacion, rechazo, reenvio, recordatorio y permisos (29/12/2026)."""
import io
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Group
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.avisos.models import Aviso
from apps.requisitos import asociados as srv
from apps.requisitos import recordatorios
from apps.requisitos.models import Requisito
from apps.requisitos.servicio import certificados_sueltos, url_reenvio
from apps.socio import emmac as srv_emmac
from apps.socio.models import (Asociado, AsociadoCosto, AsociadoFormasPago, AsociadoPagos, AsociadoTipo, EntrenadoresKempe,
                               EntrenamientoTurno)
from apps.socio.condicion import MESES
from apps.socio.situacion import hoy_cordoba, situacion_de
from apps.socio.tests_renovacion import MEDIA_PRUEBA, PNG, persona

HOY = hoy_cordoba()


def dias(n):
    return HOY + timedelta(days=n)


def foto(extra=b''):
    return SimpleUploadedFile('c.png', PNG + extra, content_type='image/png')


@override_settings(SECURE_SSL_REDIRECT=False, MEDIA_ROOT=MEDIA_PRUEBA, SITIO_URL='https://portal.triatloncordoba.org',
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class AsociadosTests(TestCase):
    def setUp(self):
        self.con = AsociadoTipo.objects.create(tipoAsociado='Mayores con acceso', acceso_kempes=True)
        self.sin = AsociadoTipo.objects.create(tipoAsociado='Mayores sin acceso')
        turno = EntrenamientoTurno.objects.create(nombre='M', cupo_turno=1, desde='07:00', hasta='08:00')
        EntrenadoresKempe.objects.create(id=12, nombre='Sin entrenador', turno=turno, habilitado=True)
        self.luis = EntrenadoresKempe.objects.create(id=20, nombre='Luis', turno=turno, habilitado=True)
        self.eva = EntrenadoresKempe.objects.create(id=22, nombre='Eva', turno=turno, habilitado=True)
        forma = AsociadoFormasPago.objects.create(formaPago=f'Contado {MESES[hoy_cordoba().month - 1]}')
        self.costo = {t.pk: AsociadoCosto.objects.create(tipoSocio=t, formaPago=forma, precio=p) for t, p in ((self.con, 185625), (self.sin, 68750))}
        self.ana, self.ale, self.guada = persona(1), persona(2, is_staff=True), persona(3, is_staff=True)
        self.ale.groups.add(Group.objects.get_or_create(name='Aprobador')[0])
        self.guada.groups.add(Group.objects.get_or_create(name='Aprobador de pagos')[0])

    def pedir(self, tipo=None, quien=None, **k):
        costo = self.costo[(tipo or self.con).pk]
        datos = {'con_entrenador': '2', 'entrenador': '20', 'obra_social': 'OSDE', 'numero_emmac': '77', 'relacion_legal': '1',
                 'fecha_emision_emmac': dias(-10).isoformat(), 'emmac_file': foto(), 'opcionElegida': costo.pk, 'tipoAsociadoPago': 'x',
                 'formaPago': 'Contado', 'montoDebeAbonar': costo.precio, 'montoAbonado': costo.precio, 'fechaPago': HOY.isoformat(),
                 'comprobPago': foto(b'1'), **k}
        self.client.force_login(quien or self.ana)
        return self.client.post(reverse('asociarse'), {n: v for n, v in datos.items() if v is not None})

    def alta(self, *a, **k):
        r = self.pedir(*a, **k)
        self.assertEqual(r.status_code, 302, r.status_code != 302 and (r.context['form'].errors, r.context['form2'].errors))
        return Asociado.objects.order_by('-pk').first()

    def estados(self, a):
        return dict(a.requisitos.values_list('tipo', 'estado'))

    def revisar(self, a, que, accion='aprobar', quien=None, **k):
        r = a.requisitos.get(tipo=que)
        self.client.force_login(quien or self.ale)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(reverse('aprobaciones_asociado', args=[a.pk]),
                                    {'requisito': r.pk, 'accion': accion, 'visto': r.cambios.first().pk, **k}, follow=True)
        a.refresh_from_db()
        return resp

    def carnet_anterior(self, vence_en=10, tipo=None, **k):
        return Asociado.objects.create(persona=self.ana, tipoAsociado=tipo or self.con, obra_social='-', estado=True, entrenador=self.luis,
                                       inicio=dias(vence_en - 365), **k)

    # ------------------------------------------------------------------------------------------ circuito

    def test_con_acceso_se_activa_sola_con_todo_aprobado_y_avisa(self):
        a = self.alta()
        self.assertEqual(self.estados(a), {'certificado': 'pendiente', 'entrenador': 'pendiente', 'pago': 'pendiente'})
        self.assertEqual((a.estado, a.con_entrenador), (False, '1'))
        self.assertEqual(certificados_sueltos().count(), 0)                 # se revisa en el alta, no suelto
        self.assertContains(self.client.get(reverse('carnet')), 'Tu asociación está en revisión')
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('aprobaciones')), '<span>Asociados</span> <b>1</b>')
        self.assertContains(self.client.get(reverse('hoy')), 'Altas y renovaciones de asociados para aprobar')
        self.assertContains(self.client.get(reverse('aprobaciones_asociados')), 'Alta · Mayores con acceso')
        self.assertContains(self.client.get(reverse('aprobaciones_asociado', args=[a.pk])), 'Avisarle por email')
        self.assertContains(self.client.get(reverse('persona_ficha', args=[self.ana.pk])), 'Revisar su alta')
        mail.outbox.clear()
        self.revisar(a, 'pago')
        self.revisar(a, 'entrenador', entrenador=22)
        self.assertEqual((a.estado, a.entrenador), (False, self.eva))
        self.assertTrue(AsociadoPagos.objects.get().confirm_pago)
        self.assertEqual(mail.outbox, [])
        self.assertContains(self.revisar(a, 'certificado', vencimiento=dias(200).isoformat(), tipo='emmac'), 'asociación activada')
        self.assertTrue(a.estado)
        self.assertTrue(self.ana.emmacs.get().verificado)
        self.assertEqual([m.subject for m in mail.outbox], ['Tu asociación está aprobada'])
        self.assertTrue(Aviso.objects.filter(persona=self.ana, titulo='Tu asociación está aprobada').exists())
        self.client.force_login(self.ana)
        r = self.client.get(reverse('carnet'))
        self.assertContains(r, '<strong>Activo</strong>', html=False)
        self.assertNotContains(r, 'está en revisión')

    def test_sin_acceso_solo_el_pago(self):
        a = self.alta(self.sin, entrenador='12', emmac_file=None, fecha_emision_emmac=None)
        self.assertEqual(self.estados(a), {'pago': 'pendiente'})
        self.revisar(a, 'pago', quien=self.guada)
        self.assertTrue(a.estado)

    def test_no_se_puede_pedir_con_acceso_sin_emmac_ni_entrenador(self):
        r = self.pedir(entrenador='12', emmac_file=None, fecha_emision_emmac=None)
        self.assertContains(r, 'elegí tu entrenador')
        self.assertContains(r, 'necesitás un EMMAC vigente')
        self.assertFalse(Asociado.objects.exists())

    def test_con_emmac_verificado_no_se_pide_otro(self):
        srv_emmac.verificar(srv_emmac.registrar(self.ana, dias(100)), self.ale)
        self.client.force_login(self.ana)
        self.assertContains(self.client.get(reverse('asociarse')), 'Ya tenés un EMMAC vigente')
        a = self.alta(emmac_file=None, fecha_emision_emmac=None)
        self.assertEqual(self.estados(a), {'certificado': 'aprobado', 'entrenador': 'pendiente', 'pago': 'pendiente'})
        self.assertTrue(a.requisitos.get(tipo='certificado').automatico)

    def test_menor_pide_los_datos_del_adulto(self):
        type(self.ana).objects.filter(pk=self.ana.pk).update(fechaNacimiento=dias(-15 * 365))
        self.assertContains(self.pedir(self.sin), 'Sos menor de 18')
        a = self.alta(self.sin, responsable_tutor='Marta', dni_responsable='20111222', telefono_responsable='351')
        self.assertEqual(self.estados(a), {'pago': 'pendiente', 'menor': 'pendiente'})
        Asociado.objects.filter(pk=a.pk).update(responsable_tutor='')
        self.assertContains(self.revisar(a, 'menor'), 'Faltan el nombre o el DNI')

    def test_pago_sin_opcion_no_rompe(self):
        self.assertContains(self.pedir(opcionElegida=None), 'Elegí el tipo de asociado')

    # ------------------------------------------------------------------------------------------ renovacion

    def test_renovar_antes_deja_valer_el_carnet_anterior(self):
        viejo = self.carnet_anterior()
        a = self.alta()
        self.assertEqual(a.inicio, viejo.get_vencimiento + timedelta(days=1))
        self.assertEqual(srv.fecha_necesaria(a), a.inicio)
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('aprobaciones_asociados')), 'Renovación · Mayores con acceso')
        self.client.force_login(self.ana)
        self.assertContains(self.client.get(reverse('carnet')), 'Tu renovación está en revisión')
        mail.outbox.clear()
        for tipo, extra in (('pago', {}), ('entrenador', {}), ('certificado', {'vencimiento': dias(200).isoformat()})):
            self.revisar(a, tipo, **extra)
        viejo.refresh_from_db()
        sit = situacion_de(self.ana)
        self.assertEqual((sit.actual, sit.renovacion, viejo.estado, a.estado), (viejo, a, True, True))
        self.assertIn('sigue valiendo tu carnet actual', mail.outbox[-1].body)

    def test_el_emmac_tiene_que_llegar_al_periodo_nuevo(self):
        self.carnet_anterior()
        a = self.alta()
        self.assertContains(self.revisar(a, 'certificado', vencimiento=dias(5).isoformat()), 'no se puede aprobar')
        self.revisar(a, 'certificado', 'rechazar', motivo='Vence antes', vencimiento=dias(5).isoformat(), solo_no_alcanza='1')
        e = self.ana.emmacs.get()
        self.assertEqual((e.verificado, e.rechazado, self.estados(a)['certificado']), (True, False, 'rechazado'))

    def test_con_un_pedido_en_revision_no_se_carga_otro(self):
        self.alta()
        self.assertRedirects(self.pedir(), reverse('carnet'))
        self.assertRedirects(self.client.get(reverse('asociarse')), reverse('carnet'))
        self.assertEqual((Asociado.objects.count(), AsociadoPagos.objects.count()), (1, 1))
        self.assertContains(self.client.get(reverse('cambiar_condicion')), 'Para cambiar la condición primero')

    # ------------------------------------------------------------------------------------------ rechazo y reenvio

    def link(self, a, tipo):
        self.client.logout()
        return url_reenvio(a.requisitos.get(tipo=tipo))

    def test_rechazo_con_motivo_email_y_reenvio_del_pago(self):
        a = self.alta()
        mail.outbox.clear()
        self.assertContains(self.revisar(a, 'pago', 'rechazar'), 'escribir el motivo')
        self.revisar(a, 'pago', 'rechazar', motivo='No se lee')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Motivo: No se lee', mail.outbox[0].body)
        url = self.link(a, 'pago')
        self.assertIn(url, mail.outbox[0].alternatives[0][0])
        self.client.force_login(self.ana)
        self.assertContains(self.client.get(reverse('carnet')), 'Hay que corregirlo: No se lee')
        self.client.logout()
        self.assertContains(self.client.get(url), 'Mayores con acceso')
        self.assertRedirects(self.client.post(url, {'archivo': foto(b'2'), 'monto': 185000, 'fecha': dias(-3).isoformat()}), url)
        a.refresh_from_db()
        c = AsociadoPagos.objects.get()
        self.assertEqual((self.estados(a)['pago'], c.montoAbonado, c.fechaPago, a.inicio), ('reenviado', 185000, dias(-3), dias(-3)))
        self.assertTrue(a.requisitos.get(tipo='pago').cambios.first().archivo_anterior)
        self.assertContains(self.client.get(url), 'Ya lo recibimos')

    def test_rechazo_y_reenvio_del_emmac_y_del_entrenador(self):
        a = self.alta()
        mail.outbox.clear()
        self.revisar(a, 'certificado', 'rechazar', motivo='No dice APTO')
        self.assertEqual(len(mail.outbox), 1)                              # uno solo, no tambien el generico del EMMAC
        self.assertTrue(self.ana.emmacs.get().rechazado)
        url = self.link(a, 'certificado')
        datos = {'archivo': foto(), 'tipo': 'otro', 'emision': dias(-5).isoformat(), 'vencimiento': dias(300).isoformat()}
        self.assertContains(self.client.post(url, datos), 'hace falta el EMMAC')
        self.client.post(url, {**datos, 'archivo': foto(), 'tipo': 'emmac'})
        self.assertEqual(self.estados(a)['certificado'], 'reenviado')
        self.revisar(a, 'entrenador', 'rechazar', motivo='No te confirmó')
        self.client.post(self.link(a, 'entrenador'), {'entrenador': 22})
        a.refresh_from_db()
        self.assertEqual((self.estados(a)['entrenador'], a.entrenador), ('reenviado', self.eva))

    def test_verificar_el_emmac_desde_certificados_aprueba_el_requisito(self):
        a = self.alta()
        srv_emmac.verificar(self.ana.emmacs.get(), self.ale, vencimiento=dias(200))
        self.assertEqual(self.estados(a)['certificado'], 'aprobado')
        srv_emmac.quitar_verificacion(self.ana.emmacs.get(), self.ale, 'me equivoqué')
        self.assertEqual(self.estados(a)['certificado'], 'pendiente')

    def test_deshacer_desactiva_pero_un_emmac_rechazado_en_otra_pantalla_no(self):
        a = self.alta()
        for tipo, extra in (('pago', {}), ('entrenador', {}), ('certificado', {'vencimiento': dias(200).isoformat()})):
            self.revisar(a, tipo, **extra)
        srv_emmac.rechazar(self.ana.emmacs.get(), self.ale, 'otro motivo')
        a.refresh_from_db()
        self.assertTrue(a.estado)
        self.revisar(a, 'pago', 'rechazar', motivo='Era de otro')
        self.assertEqual((a.estado, AsociadoPagos.objects.get().confirm_pago), (False, False))

    def test_recordatorio_a_los_tres_dias_una_vez(self):
        a = self.alta()
        self.revisar(a, 'pago', 'rechazar', motivo='No se lee')
        mediodia = timezone.now().replace(hour=15, minute=0)
        self.assertEqual(recordatorios.enviar_recordatorios(mediodia), 0)
        Requisito.objects.filter(asociado=a, tipo='pago').update(revisado_en=mediodia - timedelta(days=3))
        mail.outbox.clear()
        self.assertEqual(recordatorios.enviar_recordatorios(mediodia), 1)
        self.assertIn('Recordatorio', mail.outbox[0].subject)
        self.assertEqual(recordatorios.enviar_recordatorios(mediodia + timedelta(days=4)), 0)

    # ------------------------------------------------------------------------------------------ permisos y Admin

    def test_guada_solo_ve_y_aprueba_el_pago(self):
        a = self.alta()
        self.client.force_login(self.guada)
        r = self.client.get(reverse('aprobaciones_asociado', args=[a.pk]))
        self.assertContains(r, 'Informó que pagó')
        self.assertNotContains(r, 'Emisión declarada')
        self.assertEqual(self.revisar(a, 'certificado', quien=self.guada).status_code, 404)
        self.revisar(a, 'pago', quien=self.guada)
        self.assertEqual(self.estados(a), {'certificado': 'pendiente', 'entrenador': 'pendiente', 'pago': 'aprobado'})
        self.client.force_login(self.ana)
        self.assertEqual(self.client.get(reverse('aprobaciones_asociados')).status_code, 302)

    def test_primero_la_parte_y_debajo_sus_pestanias(self):
        a = self.alta()
        self.client.force_login(self.ale)

        def partes(nombre, *args):
            r = self.client.get(reverse(nombre, args=args))
            self.assertEqual(r.status_code, 200)
            return {x['titulo']: x['n'] for x in r.context['areas']}, r.context['area'], [x['titulo'] for x in r.context['pestanias']]
        areas, area, tabs = partes('aprobaciones')
        self.assertEqual((areas['Inscripciones'], areas['Asociados'], area, tabs), (0, 1, 'Inscripciones', ['Para revisar', 'Esperando al atleta']))
        de_asociados = ['Para revisar', 'Esperando al asociado', 'Últimos aprobados', 'Cambios de condición']
        for nombre, args in (('aprobaciones_asociados', ()), ('aprobaciones_asociados_esperando', ()), ('aprobaciones_asociados_aprobados', ()),
                             ('aprobaciones_condiciones', ()), ('aprobaciones_asociado', (a.pk,))):
            self.assertEqual(partes(nombre, *args)[1:], ('Asociados', de_asociados))
        for nombre in ('emmac_a_verificar', 'aprobaciones_certificados', 'carga_inicial'):
            self.assertEqual(partes(nombre)[1:], ('Certificados', ['A verificar', 'Corregir', 'Carga inicial']))
        self.client.force_login(self.guada)
        areas, _, tabs = partes('aprobaciones_asociados')
        self.assertEqual((list(areas), tabs), (['Inscripciones', 'Asociados'], de_asociados[:3]))

    @mock.patch('django.db.transaction.on_commit', lambda f, **k: f())          # como en el portal: el email sale antes de responder
    def test_queda_asentado_el_email_del_rechazo(self):
        a = self.alta()
        self.assertContains(self.revisar(a, 'pago', 'rechazar', motivo='No se lee'), f'por email a {self.ana.email}')
        url = reverse('aprobaciones_asociado', args=[a.pk])
        r = self.client.get(url)
        self.assertContains(r, 'Emails al asociado')
        self.assertContains(r, 'Motivo: No se lee')
        self.assertContains(self.client.get(reverse('aprobaciones_asociados_esperando')), 'Email enviado el')
        with mock.patch('apps.registro.correo.EmailMultiAlternatives.send', side_effect=OSError('sin red')):
            self.assertContains(self.revisar(a, 'entrenador', 'rechazar', motivo='No te confirmó'), 'el email no salió')
        self.assertContains(self.client.get(url), 'OSError: sin red')
        self.assertContains(self.client.get(reverse('aprobaciones_asociados_esperando')), 'El email no salió')
        self.client.force_login(self.guada)                    # el email puede nombrar el motivo de otro requisito
        r = self.client.get(url)
        self.assertContains(r, 'Emails al asociado')
        self.assertNotContains(r, 'No te confirmó')

    @mock.patch('django.db.transaction.on_commit', lambda f, **k: f())          # como en el portal: el email sale antes de responder
    def test_sin_email_cargado_tambien_queda_a_la_vista(self):
        a = self.alta()
        type(self.ana).objects.filter(pk=self.ana.pk).update(email='')
        self.assertContains(self.revisar(a, 'pago', 'rechazar', motivo='No se lee'), 'el email no salió')
        self.assertContains(self.client.get(reverse('aprobaciones_asociado', args=[a.pk])), 'No tiene un email cargado')

    def test_rechazar_sin_avisar_y_avisar_despues(self):
        a = self.alta()
        mail.outbox.clear()
        self.assertContains(self.revisar(a, 'pago', 'rechazar', motivo='No se lee', con_tilde='1'), 'Rechazado sin avisarle')
        r = a.requisitos.get(tipo='pago')
        self.assertEqual((r.estado, r.sin_avisar, mail.outbox, Aviso.objects.filter(persona=self.ana).count()), ('rechazado', True, [], 0))
        url = reverse('aprobaciones_asociado', args=[a.pk])
        self.assertContains(self.client.get(url), 'No se le avisó')
        self.assertContains(self.client.get(reverse('aprobaciones_asociados_esperando')), 'No se le avisó')
        mediodia = timezone.now().replace(hour=15, minute=0)
        self.assertEqual(recordatorios.enviar_recordatorios(mediodia + timedelta(days=5)), 0)
        Requisito.objects.filter(pk=r.pk).update(revisado_en=mediodia - timedelta(days=5))
        self.revisar(a, 'pago', 'avisar')
        self.assertEqual((len(mail.outbox), Aviso.objects.filter(persona=self.ana).count()), (1, 1))
        self.assertIn('Motivo: No se lee', mail.outbox[0].body)
        self.revisar(a, 'pago', 'avisar')                       # una sola vez
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotContains(self.client.get(url), 'No se le avisó')
        self.assertEqual(recordatorios.enviar_recordatorios(mediodia), 0)          # los dias cuentan desde el aviso
        self.assertEqual(recordatorios.enviar_recordatorios(mediodia + timedelta(days=3)), 1)

    def test_emmac_rechazado_sin_avisar(self):
        a = self.alta()
        mail.outbox.clear()
        self.revisar(a, 'certificado', 'rechazar', motivo='No dice APTO', con_tilde='1')
        e = self.ana.emmacs.get()
        self.assertEqual((e.rechazado, e.sin_avisar, mail.outbox), (True, True, []))
        self.assertContains(self.client.get(reverse('emmac_a_verificar')), 'No se le avisó')
        with self.captureOnCommitCallbacks(execute=True):        # desde Certificados sale el email del alta, uno solo
            self.client.post(reverse('emmac_revisar', args=[e.pk]), {'accion': 'avisar'})
        self.assertEqual([m.subject for m in mail.outbox], [srv.ASUNTO_RECHAZO])
        e.refresh_from_db()
        self.assertFalse(e.sin_avisar or a.requisitos.get(tipo='certificado').sin_avisar)
        suelto = srv_emmac.registrar(self.guada, dias(50))
        mail.outbox.clear()
        for datos in ({'accion': 'rechazar', 'motivo': 'x', 'con_tilde': '1'}, {'accion': 'avisar'}, {'accion': 'avisar'}):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse('emmac_revisar', args=[suelto.pk]), datos)
            self.assertEqual(len(mail.outbox), 0 if 'motivo' in datos else 1)

    def test_dos_personas_a_la_vez(self):
        a = self.alta()
        self.assertContains(self.revisar(a, 'pago', visto='0'), 'cambió mientras lo mirabas')
        self.assertEqual(self.estados(a)['pago'], 'pendiente')

    def test_en_el_admin_no_se_activa(self):
        a = self.alta()
        jefe = persona(4, is_staff=True, is_superuser=True)
        self.client.force_login(jefe)
        self.assertNotContains(self.client.get(reverse('admin:socio_asociado_change', args=[a.pk])), 'name="estado"')
        self.assertNotContains(self.client.get(reverse('admin:socio_asociado_changelist')), 'name="form-0-estado"')
        self.assertNotContains(self.client.get(reverse('admin:socio_asociadopagos_change', args=[AsociadoPagos.objects.get().pk])), 'name="confirm_pago"')
        self.assertEqual(self.client.get(reverse('admin:requisitos_requisito_changelist')).status_code, 200)
        viejo = Asociado.objects.create(persona=self.ale, tipoAsociado=self.sin, obra_social='-')
        self.assertContains(self.client.get(reverse('admin:socio_asociado_change', args=[viejo.pk])), 'name="estado"')

    def test_la_lista_no_suma_consultas_por_fila(self):
        self.alta()
        self.client.force_login(self.ale)
        url = reverse('aprobaciones_asociados')
        self.client.get(url)
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as uno:
            self.client.get(url)
        for n in (5, 6, 7):
            self.alta(quien=persona(n))
        self.client.force_login(self.ale)
        self.client.get(url)
        with CaptureQueriesContext(connection) as cuatro:
            self.client.get(url)
        self.assertEqual(len(uno), len(cuatro))

    # ------------------------------------------------------------------------------------------ los que ya estaban

    def test_comando_para_los_pendientes_viejos(self):
        a = Asociado.objects.create(persona=self.ana, tipoAsociado=self.sin, obra_social='-', inicio=HOY)
        AsociadoPagos.objects.create(personaAsociada=self.ana, opcionElegida=self.costo[self.sin.pk], fechaPago=HOY, montoAbonado=68750)
        listo = Asociado.objects.create(persona=self.guada, tipoAsociado=self.sin, obra_social='-', inicio=HOY)
        AsociadoPagos.objects.create(personaAsociada=self.guada, opcionElegida=self.costo[self.sin.pk], fechaPago=HOY, montoAbonado=1, confirm_pago=True)
        Asociado.objects.create(persona=self.ale, tipoAsociado=self.sin, obra_social='-', inicio=dias(-400))      # vencido: no se toca
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('hoy')), 'Pedidos viejos de asociados sin activar')
        salida = io.StringIO()
        call_command('crear_requisitos_asociados', stdout=salida)
        self.assertIn('Pedidos sin activar: 2 · se activan solos porque ya tienen todo: 1', salida.getvalue())
        self.assertFalse(Requisito.objects.exists())
        call_command('crear_requisitos_asociados', '--aplicar', '--menos', str(listo.pk), stdout=salida)
        self.assertEqual(self.estados(a), {'pago': 'pendiente'})
        self.assertTrue(a.requisitos.get().cuota)
        self.assertFalse(listo.requisitos.exists())
        self.assertEqual(mail.outbox, [])

    def test_une_el_pago_aunque_haya_elegido_otra_condicion(self):
        a = Asociado.objects.create(persona=self.ana, tipoAsociado=self.con, obra_social='-', inicio=HOY)
        srv.asegurar(a)
        pago = AsociadoPagos.objects.create(personaAsociada=self.ana, opcionElegida=self.costo[self.sin.pk], fechaPago=dias(-28),
                                            montoAbonado=68750, comprobPago=foto())
        call_command('crear_requisitos_asociados', stdout=io.StringIO())
        r = a.requisitos.get(tipo='pago')
        self.assertIsNone(r.cuota)
        call_command('crear_requisitos_asociados', '--aplicar', stdout=io.StringIO())
        r.refresh_from_db()
        self.assertEqual((r.cuota, r.estado), (pago, 'pendiente'))
        self.client.force_login(self.ale)
        ficha = self.client.get(reverse('aprobaciones_asociado', args=[a.pk]))
        self.assertContains(ficha, 'que no es la condición que tiene el carnet')
        self.assertContains(ficha, 'Informó $116.875 menos que la cuota de Mayores con acceso')

    # ------------------------------------------------------------------------------------------ comprobante de pago (29/12/2026)

    def errores(self, resp):
        return {**resp.context['form'].errors, **resp.context['form2'].errors}

    def test_no_acepta_un_comprobante_ya_cargado(self):
        AsociadoPagos.objects.create(personaAsociada=self.ana, fechaPago=dias(-400), montoAbonado=150000, comprobPago=foto(b'1'))
        r = self.pedir(comprobPago=foto(b'1'))
        self.assertIn('Ese comprobante ya lo cargaste', str(self.errores(r)['comprobPago']))
        self.assertFalse(Asociado.objects.exists())

    def test_pide_el_importe_y_una_opcion_del_mes(self):
        self.assertIn('importe', str(self.errores(self.pedir(montoAbonado=None))['montoAbonado']))
        vieja = AsociadoCosto.objects.create(tipoSocio=self.con, formaPago=AsociadoFormasPago.objects.create(formaPago='Contado Viejo'),
                                             precio=1000)
        self.assertIn('ya no está vigente', str(self.errores(self.pedir(opcionElegida=vieja.pk, montoAbonado=1000))['opcionElegida']))
        self.assertNotContains(self.client.get(reverse('asociarse')), 'Contado Viejo')

    def test_el_servidor_completa_la_opcion_y_lee_el_comprobante(self):
        with mock.patch('apps.socio.lector_comprobante.leer', return_value={'monto': 185000, 'fecha': None}):
            a = self.alta(montoDebeAbonar=1, tipoAsociadoPago='otra cosa')
        c = AsociadoPagos.objects.get()
        self.assertEqual((c.montoDebeAbonar, c.tipoAsociadoPago, c.monto_leido), (185625, 'Mayores con acceso', 185000))
        self.client.force_login(self.ale)
        ficha = self.client.get(reverse('aprobaciones_asociado', args=[a.pk]))
        self.assertContains(ficha, 'En el comprobante se lee $185.000 y declaró $185.625.')
        self.assertNotContains(ficha, 'El comprobante es el mismo archivo')

    def test_diferencia_de_hasta_100_no_avisa(self):
        with mock.patch('apps.socio.lector_comprobante.leer', return_value={'monto': 185525, 'fecha': None}):
            a = self.alta()
        self.client.force_login(self.ale)
        self.assertNotContains(self.client.get(reverse('aprobaciones_asociado', args=[a.pk])), 'En el comprobante se lee')

    def test_no_ofrece_opciones_sin_precio(self):
        escuela = AsociadoTipo.objects.create(tipoAsociado='Escuela')
        gratis = AsociadoCosto.objects.create(tipoSocio=escuela, formaPago=self.costo[self.sin.pk].formaPago, precio=0)
        self.assertIn('ya no está vigente', str(self.errores(self.pedir(opcionElegida=gratis.pk))['opcionElegida']))
        self.assertNotContains(self.client.get(reverse('asociarse')), 'Escuela')

    def test_la_ficha_avisa_si_la_opcion_no_tiene_precio(self):
        AsociadoCosto.objects.filter(pk=self.costo[self.con.pk].pk).update(precio=0)
        a = Asociado.objects.create(persona=self.ana, tipoAsociado=self.con, obra_social='-', inicio=HOY)
        srv.asegurar(a, cuota=AsociadoPagos.objects.create(personaAsociada=self.ana, opcionElegida=self.costo[self.con.pk],
                                                          fechaPago=HOY, montoAbonado=1000, comprobPago=foto(b'5')))
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('aprobaciones_asociado', args=[a.pk])), 'no tiene precio cargado')

    def test_la_ficha_avisa_si_el_comprobante_es_uno_anterior(self):
        AsociadoPagos.objects.create(personaAsociada=self.ana, fechaPago=dias(-400), montoAbonado=150000, comprobPago=foto(b'9'))
        a = Asociado.objects.create(persona=self.ana, tipoAsociado=self.con, obra_social='-', inicio=HOY)
        srv.asegurar(a, cuota=AsociadoPagos.objects.create(personaAsociada=self.ana, opcionElegida=self.costo[self.con.pk],
                                                          fechaPago=HOY, montoAbonado=185625, comprobPago=foto(b'9')))
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('aprobaciones_asociado', args=[a.pk])),
                            f'El comprobante es el mismo archivo que el del pago de $150.000 del {dias(-400):%d/%m/%Y}.')

    def test_el_reenvio_del_pago_pide_importe_y_otro_comprobante(self):
        AsociadoPagos.objects.create(personaAsociada=self.ana, fechaPago=dias(-400), montoAbonado=150000, comprobPago=foto(b'7'))
        a = self.alta()
        self.revisar(a, 'pago', 'rechazar', motivo='No se lee')
        url = self.link(a, 'pago')
        r = self.client.post(url, {'archivo': foto(b'7'), 'fecha': HOY.isoformat()})
        self.assertIn('ya lo cargaste antes', str(r.context['form'].errors['archivo']))
        self.assertIn('importe', str(r.context['form'].errors['monto']))
        with mock.patch('apps.socio.lector_comprobante.leer', return_value={'monto': 185625, 'fecha': None}):
            self.assertRedirects(self.client.post(url, {'archivo': foto(b'1'), 'monto': 185625}), url)  # el mismo que se corrige, si
        self.assertEqual(AsociadoPagos.objects.get(pk=a.requisitos.get(tipo='pago').cuota_id).monto_leido, 185625)

    def test_al_elegir_el_comprobante_completa_importe_y_fecha(self):
        leido = {'monto': 103125, 'fecha': dias(-2)}
        with mock.patch('apps.socio.lector_comprobante.leer', return_value=leido):
            self.client.force_login(self.ana)
            r = self.client.post(reverse('leer_comprobante'), {'archivo': foto()})
            self.assertEqual(r.json(), {'monto': 103125, 'fecha': dias(-2).isoformat()})
            a = self.alta()
            self.revisar(a, 'pago', 'rechazar', motivo='No se lee')
            url = self.link(a, 'pago')
            self.assertEqual(self.client.post(url + '?leer=1', {'archivo': foto()}).json()['monto'], 103125)
            self.assertContains(self.client.get(url), "En el comprobante leímos")
        self.assertEqual(self.client.post(reverse('leer_comprobante'), {'archivo': foto()}).status_code, 302)   # sin sesion
