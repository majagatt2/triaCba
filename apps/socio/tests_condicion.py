"""Cambio de condicion asociativa y controles al informar un pago (24/12/2026)."""
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Group
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.avisos.models import Aviso
from apps.socio import condicion as srv
from apps.socio import emmac as srv_emmac
from apps.socio.models import (Asociado, AsociadoCosto, AsociadoFormasPago, AsociadoPagos, AsociadoTipo, CambioCondicion, EntrenadoresKempe,
                               EntrenamientoTurno)
from apps.socio.situacion import hoy_cordoba
from apps.socio.tests_renovacion import MEDIA_PRUEBA, PNG, persona

HOY = hoy_cordoba()


def foto(extra=b''):
    return SimpleUploadedFile('c.png', PNG + extra, content_type='image/png')


@override_settings(SECURE_SSL_REDIRECT=False, MEDIA_ROOT=MEDIA_PRUEBA, SITIO_URL='https://portal.triatloncordoba.org',
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class CondicionTests(TestCase):
    def setUp(self):
        self.con = AsociadoTipo.objects.create(tipoAsociado='Mayores con acceso', acceso_kempes=True)
        self.sin = AsociadoTipo.objects.create(tipoAsociado='Mayores sin acceso')
        turno = EntrenamientoTurno.objects.create(nombre='M', cupo_turno=1, desde='07:00', hasta='08:00')
        EntrenadoresKempe.objects.create(id=12, nombre='Sin entrenador', turno=turno, habilitado=True)
        self.luis = EntrenadoresKempe.objects.create(id=20, nombre='Luis', turno=turno, habilitado=True)
        self.forma = AsociadoFormasPago.objects.create(formaPago='Contado ' + srv.MESES[HOY.month - 1])
        for t, p in ((self.con, 185625), (self.sin, 68750)):
            AsociadoCosto.objects.create(tipoSocio=t, formaPago=self.forma, precio=p)
        self.ana, self.ale, self.guada = persona(1), persona(2), persona(3, is_staff=True)
        self.ale.groups.add(Group.objects.get_or_create(name='Aprobador')[0])
        self.guada.groups.add(Group.objects.get_or_create(name='Aprobador de pagos')[0])
        self.url = reverse('cambiar_condicion')
        self.client.force_login(self.ana)

    def carnet(self, tipo=None, **k):
        return Asociado.objects.create(persona=self.ana, tipoAsociado=tipo or self.sin, obra_social='-', estado=True,
                                       inicio=HOY - timedelta(days=100), **k)

    def emmac(self, verificado=True):
        e = srv_emmac.registrar(self.ana, HOY + timedelta(days=100))
        if verificado:
            srv_emmac.verificar(e, self.ale)
        else:
            type(e).objects.filter(pk=e.pk).update(a_verificar=True, verificado=False)
        return e

    def pedido(self, **k):
        datos = {'tipo': self.con.pk, 'entrenador': 20, 'monto': '116.875', 'fecha': HOY.isoformat(), 'archivo': foto(), **k}
        return self.client.post(self.url, {n: v for n, v in datos.items() if v is not None})

    def resolver(self, c, usuario=None, **datos):
        self.client.force_login(usuario or self.ale)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('aprobaciones_condicion', args=[c.pk]), datos, follow=True)

    def test_a_una_mas_cara_paga_la_diferencia_y_cambia_el_carnet(self):
        a = self.carnet()
        self.emmac()
        vence = a.get_vencimiento
        self.assertContains(self.client.get(self.url), '116875')
        self.assertRedirects(self.pedido(), self.url)
        c = CambioCondicion.objects.get()
        self.assertEqual((c.diferencia, c.pagado, c.estado, c.pago.formaPago), (116875, 116875, 'pendiente', srv.FORMA_PAGO))
        a.refresh_from_db()
        self.assertEqual(a.tipoAsociado, self.sin)
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('aprobaciones_condiciones')), 'Informó $116.875')
        self.assertContains(self.client.get(reverse('aprobaciones')), '<span>Asociados</span> <b>1</b>')
        self.assertContains(self.client.get(reverse('aprobaciones_asociados')), 'Cambios de condición <b>1</b>')
        self.assertContains(self.client.get(reverse('hoy')), 'Cambios de condición asociativa')
        self.assertContains(self.client.get(reverse('aprobaciones_condicion', args=[c.pk])), 'Todavía no está unido')
        mail.outbox.clear()
        self.assertContains(self.resolver(c, accion='aprobar'), 'pasó a')
        a = Asociado.objects.get()
        self.assertEqual((a.tipoAsociado, a.entrenador, a.con_entrenador, a.get_vencimiento, a.estado), (self.con, self.luis, '1', vence, True))
        c.refresh_from_db()
        self.assertEqual((c.estado, c.resuelto_por, c.pago.confirm_pago), ('aprobado', self.ale, True))
        self.assertIn('Mayores con acceso', mail.outbox[0].body)
        self.assertTrue(Aviso.objects.filter(persona=self.ana, titulo__contains='Cambiamos').exists())
        self.assertContains(self.resolver(c, accion='aprobar'), 'ya no está para revisar')

    def test_a_una_mas_barata_no_hay_pago_ni_devolucion(self):
        self.carnet(self.con, entrenador=self.luis, con_entrenador='1')
        self.pedido(tipo=self.sin.pk, monto=None, fecha=None, archivo=None, entrenador=None)
        c = CambioCondicion.objects.get()
        self.assertEqual((c.diferencia, c.pago), (0, None))
        self.resolver(c, accion='aprobar')
        a = Asociado.objects.get()
        self.assertEqual((a.tipoAsociado, a.entrenador_id, a.con_entrenador), (self.sin, 12, '2'))
        self.assertFalse(AsociadoPagos.objects.exists())

    def test_kempes_exige_emmac_verificado_y_entrenador(self):
        self.carnet()
        self.assertContains(self.pedido(), 'necesitás un EMMAC vigente')
        self.assertContains(self.pedido(entrenador=None), 'Elegí tu entrenador.')
        self.assertFalse(CambioCondicion.objects.exists() or AsociadoPagos.objects.exists())
        self.emmac(verificado=False)
        self.pedido()
        c = CambioCondicion.objects.get()
        self.assertContains(self.resolver(c, accion='aprobar'), 'todavía no está verificado')
        self.assertEqual(Asociado.objects.get().tipoAsociado, self.sin)

    def test_bonificacion(self):
        self.carnet()
        self.emmac()
        self.pedido(despues='on', monto=None, fecha=None, archivo=None)
        c = CambioCondicion.objects.get()
        self.assertContains(self.resolver(c, accion='aprobar'), 'Falta pagar $116.875 (no informó')
        self.assertContains(self.resolver(c, accion='bonificar', bonificacion='50.000'), 'Escribí el motivo')
        mail.outbox.clear()
        self.assertContains(self.resolver(c, accion='bonificar', bonificacion='50.000', bonificacion_motivo='Voluntaria'), 'tiene que pagar $66.875')
        self.assertIn('$66.875', mail.outbox[0].body)
        self.client.force_login(self.ana)
        self.assertContains(self.client.get(self.url), '66875')
        self.pedido(monto='66.875')
        c.refresh_from_db()
        self.assertEqual((c.bonificacion, c.falta_pagar, c.pago.montoDebeAbonar), (50000, 0, 66875))
        # todo bonificado: se aprueba aunque pida mas que la diferencia
        self.resolver(c, accion='aprobar', bonificacion='900.000', bonificacion_motivo='Voluntaria')
        c.refresh_from_db()
        self.assertEqual((c.estado, c.bonificacion, c.a_pagar), ('aprobado', 116875, 0))
        self.client.force_login(self.ale)
        self.assertContains(self.client.get(reverse('aprobaciones_condiciones')), '116.875')

    def test_rechazar_sin_avisar_y_avisar_despues(self):
        self.carnet()
        self.emmac()
        self.pedido(monto='100')
        c = CambioCondicion.objects.get()
        mail.outbox.clear()
        for datos, salieron in (({'accion': 'rechazar', 'motivo': 'Falta plata', 'con_tilde': '1'}, 0), ({'accion': 'avisar'}, 1), ({'accion': 'avisar'}, 1)):
            self.resolver(c, **datos)
            self.assertEqual(len(mail.outbox), salieron)
            r = self.client.get(reverse('aprobaciones_condiciones'))
            (self.assertNotContains if salieron else self.assertContains)(r, 'No se le avisó')

    def test_rechazar_y_reenviar_usa_el_mismo_pedido_y_pago(self):
        self.carnet()
        self.emmac()
        self.pedido(monto='100')
        c = CambioCondicion.objects.get()
        self.assertContains(self.resolver(c, accion='rechazar', motivo=''), 'escribir el motivo')
        self.resolver(c, accion='rechazar', motivo='Falta plata')
        self.client.force_login(self.ana)
        self.assertContains(self.client.get(self.url), 'Falta plata')
        self.pedido(monto='116875', archivo=None)
        c = CambioCondicion.objects.get()
        self.assertEqual((c.estado, c.pagado, AsociadoPagos.objects.count(), bool(c.pago.comprobPago)), ('pendiente', 116875, 1, True))

    def test_cancelar_y_sin_asociacion(self):
        self.assertContains(self.client.get(self.url), 'tenés que tener la asociación vigente')
        self.carnet(self.con)
        self.pedido(tipo=self.sin.pk, monto=None, fecha=None, archivo=None)
        self.client.post(self.url, {'accion': 'cancelar'})
        self.assertEqual(CambioCondicion.objects.get().estado, 'cancelado')
        self.assertContains(self.pedido(tipo=self.con.pk), 'text-danger')            # la que ya tiene no se puede elegir

    def test_solo_el_grupo_aprobador(self):
        self.carnet(self.con)
        self.pedido(tipo=self.sin.pk, monto=None, fecha=None, archivo=None)
        c = CambioCondicion.objects.get()
        for quien in (self.ana, self.guada):
            self.resolver(c, quien, accion='aprobar')
            c.refresh_from_db()
            self.assertEqual(c.estado, 'pendiente')

    def test_informar_pago_controla_importe_y_comprobante_repetido(self):
        self.carnet()
        adeudada = AsociadoCosto.objects.create(tipoSocio=self.sin, precio=1, formaPago=AsociadoFormasPago.objects.create(formaPago='Cuota/s Adeudada/s'))
        AsociadoCosto.objects.create(tipoSocio=self.sin, precio=1, formaPago=AsociadoFormasPago.objects.create(formaPago='Cambio Condición Asociativa'))
        url = reverse('pagos')
        r = self.client.get(url)
        self.assertNotContains(r, 'Cambio Condición Asociativa')
        self.assertContains(r, self.url)

        def pagar(monto='5000', archivo=None, comentario=''):
            return self.client.post(url, {'opcionElegida': adeudada.pk, 'tipoAsociadoPago': 'x', 'formaPago': 'x', 'montoDebeAbonar': 1,
                                          'montoAbonado': monto, 'fechaPago': HOY.isoformat(), 'comprobPago': archivo or foto(), 'comentario': comentario})
        self.assertEqual([pagar('-185625').status_code, pagar('0').status_code, AsociadoPagos.objects.count()], [200, 200, 0])
        self.assertEqual(pagar().status_code, 302)
        self.assertContains(pagar(), 'ya lo cargaste')
        self.assertEqual(pagar(comentario='pagué dos cosas juntas').status_code, 302)
        self.assertEqual(pagar(archivo=foto(b'1')).status_code, 302)
