"""
Pruebas de renovacion de la asociacion: situacion del socio, inicio del periodo nuevo, menu,
historico de pagos, recordatorio automatico y la lista "Asociados a vencer".
Correr con (PowerShell):  $env:LOCAL_SYNCDB="1"; python manage.py test apps.socio
"""
import shutil
import tempfile
from datetime import date, timedelta

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.escuela.models import EscuelaPagos
from apps.socio.models import (Asociado, AsociadoCosto, AsociadoFormasPago, AsociadoPagos, AsociadoTipo,
                               EntrenadoresKempe, EntrenamientoTurno)
from apps.socio.condicion import MESES
from apps.socio.recordatorios import candidatos, enviar_recordatorios
from apps.socio.situacion import hoy_cordoba, inicio_nuevo_periodo, situacion_de
from apps.usuarios.models import Persona

MEDIA_PRUEBA = tempfile.mkdtemp(prefix='media_renov_')
HOY = hoy_cordoba()   # la fecha de Cordoba, como el sistema (con date.today() fallaba de 21 a 24 h)
PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde'
       b'\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82')


def persona(n, **extra):
    return Persona.objects.create_user(
        cuil=f'2033344455{n}', username=f'socio{n}', password='x', dni=f'3300000{n}', first_name=f'Nombre{n}',
        last_name=f'Apellido{n}', email=f'socio{n}@x.com', domicilio='-', ciudad='Cba', telefono='351',
        fechaNacimiento=date(1990, 1, 1), **extra)


@override_settings(SECURE_SSL_REDIRECT=False, MEDIA_ROOT=MEDIA_PRUEBA, SITIO_URL='https://portal.triatloncordoba.org',
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class RenovacionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.tipo = AsociadoTipo.objects.create(tipoAsociado='Activo', duracion=365)
        cls.escuela = AsociadoTipo.objects.create(tipoAsociado='Escuela', duracion=365)
        turno = EntrenamientoTurno.objects.create(nombre='M', cupo_turno=1, desde='07:00', hasta='08:00')
        cls.sin_entrenador = EntrenadoresKempe.objects.create(id=12, nombre='Sin entrenador', turno=turno, habilitado=True)
        forma = AsociadoFormasPago.objects.create(formaPago=f'Contado {MESES[hoy_cordoba().month - 1]}')
        cls.costo = AsociadoCosto.objects.create(tipoSocio=cls.tipo, formaPago=forma, precio=50000)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_PRUEBA, ignore_errors=True)

    def carnet(self, p, inicio, tipo=None, **extra):
        datos = dict(persona=p, tipoAsociado=tipo or self.tipo, obra_social='OSDE', estado=True,
                     fecha_emision_emmac=HOY - timedelta(days=10), inicio=inicio)
        datos.update(extra)
        return Asociado.objects.create(**datos)

    # ---------------------------------------------------------------- situacion e inicio del periodo

    def test_situaciones(self):
        p = persona(1)
        self.assertEqual(situacion_de(p).estado, 'nunca')
        a = self.carnet(p, HOY - timedelta(days=100))
        self.assertEqual(situacion_de(p).estado, 'vigente')
        a.inicio = HOY - timedelta(days=355)               # vence en 10 dias
        a.save()
        s = situacion_de(p)
        self.assertEqual((s.estado, s.dias), ('por_vencer', 10))
        self.assertTrue(s.mostrar_renovar)
        a.inicio = HOY - timedelta(days=400)
        a.save()
        self.assertEqual(situacion_de(p).estado, 'vencido')

    def test_renovar_antes_empieza_al_dia_siguiente_del_vencimiento(self):
        p = persona(2)
        a = self.carnet(p, HOY - timedelta(days=355))      # vence en 10 dias
        self.assertEqual(inicio_nuevo_periodo(p, HOY), a.get_vencimiento + timedelta(days=1))
        nuevo = self.carnet(p, inicio_nuevo_periodo(p, HOY), estado=False)
        s = situacion_de(p)
        self.assertEqual(s.actual, a)                       # hasta que empiece el nuevo, vale el anterior
        self.assertEqual(s.renovacion, nuevo)
        self.assertFalse(s.mostrar_renovar)

    def test_renovar_despues_de_vencido_empieza_el_dia_del_pago(self):
        p = persona(3)
        self.carnet(p, HOY - timedelta(days=380))           # vencio hace 15 dias
        self.assertEqual(inicio_nuevo_periodo(p, HOY), HOY)
        self.assertEqual(inicio_nuevo_periodo(persona(4), HOY), HOY)   # socio nuevo

    def test_formulario_renovacion_precargado_y_guarda_inicio(self):
        p = persona(5)
        a = self.carnet(p, HOY - timedelta(days=360), obra_social='APROSS', numero_emmac='777',
                        emmac_file='media/emmac/viejo.png')
        self.client.force_login(p)
        r = self.client.get(reverse('asociarse'))
        self.assertContains(r, 'Renovación de asociado/a')
        self.assertContains(r, 'value="APROSS"')
        self.assertContains(r, 'value="777"')
        r = self.client.post(reverse('asociarse'), {
            'con_entrenador': '2', 'entrenador': '12', 'obra_social': 'APROSS', 'numero_emmac': '777',
            'fecha_emision_emmac': (HOY - timedelta(days=10)).isoformat(),
            'opcionElegida': self.costo.pk, 'tipoAsociadoPago': 'Activo', 'formaPago': 'Contado',
            'montoDebeAbonar': 50000, 'montoAbonado': 50000, 'fechaPago': HOY.isoformat(),
            'comprobPago': SimpleUploadedFile('pago.png', PNG, content_type='image/png')})
        self.assertEqual(r.status_code, 302)
        nuevo = Asociado.objects.filter(persona=p).order_by('id').last()
        self.assertNotEqual(nuevo, a)
        self.assertEqual(nuevo.inicio, a.get_vencimiento + timedelta(days=1))
        self.assertEqual(nuevo.emmac_file.name, 'media/emmac/viejo.png')   # no subio otro: queda el anterior

    # ---------------------------------------------------------------- menu

    def test_menu_asociarme_renovar_y_escuela(self):
        p = persona(6)
        self.client.force_login(p)
        r = self.client.get(reverse('historico_pagos'))
        self.assertContains(r, 'Todavía no sos socio/a')
        self.assertContains(r, '<span>Asociarme</span>', html=False)
        self.assertNotContains(r, 'Pagar cuota mensual')
        self.carnet(p, HOY - timedelta(days=360), tipo=self.escuela, asiste=True)   # vence en 5 dias
        r = self.client.get(reverse('historico_pagos'))
        self.assertContains(r, 'Vence en 5 días')
        self.assertContains(r, 'Renovar mi asociación')
        self.assertContains(r, 'Pagar cuota mensual')
        self.assertContains(r, 'Informar pago de Escuela')

    def test_menu_socio_al_dia_sin_boton(self):
        p = persona(7)
        a = self.carnet(p, HOY - timedelta(days=30))
        self.client.force_login(p)
        r = self.client.get(reverse('ayuda'))
        self.assertContains(r, 'Socio/a activo/a')
        self.assertNotContains(r, 'menu-saludo-boton')
        self.assertNotContains(r, reverse('pagos_escuela'))   # no es alumno de la Escuela: sin seccion Escuela

    # ---------------------------------------------------------------- historico de pagos

    def test_historico_solo_pagos_propios_y_escuela(self):
        p, otro = persona(8), persona(9)
        a = self.carnet(p, HOY - timedelta(days=30), tipo=self.escuela, asiste=True)
        AsociadoPagos.objects.create(personaAsociada=p, fechaPago=HOY - timedelta(days=30), montoAbonado=50000,
                                     montoDebeAbonar=50000, formaPago='Contado', confirm_pago=True,
                                     comprobPago='media/pagos/mio.png')
        EscuelaPagos.objects.create(asociado=a, fechaPago=HOY, montoAbonado=8000, montoDebeAbonar=10000,
                                    formaPago='Marzo', comprobPago='media/pagos/escuela.png')
        AsociadoPagos.objects.create(personaAsociada=otro, fechaPago=HOY, montoAbonado=1, montoDebeAbonar=1,
                                     comprobPago='media/pagos/ajeno.png')
        self.client.force_login(p)
        r = self.client.get(reverse('historico_pagos'))
        html = r.content.decode()
        self.assertIn('Cuota asociativa', html)
        self.assertIn('Escuela', html)
        self.assertLess(html.index('escuela.png'), html.index('mio.png'))   # el mas reciente arriba
        self.assertNotIn('ajeno.png', html)
        self.assertIn('Faltan $2', html)
        self.assertRedirects(self.client.get(reverse('lista_pagos_socio')), reverse('historico_pagos'))
        self.assertRedirects(self.client.get(reverse('lista_pagos_escuela')), reverse('historico_pagos'))

    # ---------------------------------------------------------------- recordatorio automatico

    def test_recordatorio_una_vez_y_no_a_quien_renovo(self):
        p1, p2, p3 = persona(10), persona(11), persona(12)
        a1 = self.carnet(p1, HOY - timedelta(days=355))                     # vence en 10 dias: recibe
        self.carnet(p2, HOY - timedelta(days=355))
        self.carnet(p2, HOY + timedelta(days=11), estado=False)            # ya renovo: no recibe
        self.carnet(p3, HOY - timedelta(days=200))                          # falta mucho: no recibe
        self.assertEqual([a.persona for a in candidatos()], [p1])
        self.assertEqual(enviar_recordatorios(), 1)
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, [p1.email])
        self.assertIn(a1.get_vencimiento.strftime('%d/%m/%Y'), m.subject)
        html = m.alternatives[0][0]
        self.assertIn('https://portal.triatloncordoba.org/asociado/asociarse/', html)
        self.assertIn('Renovar mi asociación', html)
        self.assertEqual(enviar_recordatorios(), 0)                         # una sola vez por periodo

    def test_recordatorio_sale_aunque_los_newsletters_esten_pausados(self):
        p = persona(14)
        self.carnet(p, HOY - timedelta(days=355))
        import apps.emails.envios as envios
        limite_original = envios.LIMITE_DIARIO
        envios.LIMITE_DIARIO = 0                                            # EMAILS_LIMITE_DIARIO=0
        try:
            with self.settings(RECORDATORIOS_LIMITE_DIARIO=40):
                self.assertEqual(enviar_recordatorios(), 1)
            p2 = persona(15)
            self.carnet(p2, HOY - timedelta(days=355))
            with self.settings(RECORDATORIOS_LIMITE_DIARIO=1):            # su propio cupo: ya se uso
                self.assertEqual(enviar_recordatorios(), 0)
        finally:
            envios.LIMITE_DIARIO = limite_original

    def test_pantalla_recordatorio_guarda_y_prueba(self):
        admin = persona(13, is_staff=True)
        self.carnet(admin, HOY - timedelta(days=100))
        self.client.force_login(admin)
        r = self.client.post(reverse('recordatorio_renovacion'), {
            'activo': 'on', 'asunto': 'Hola {nombre}, vence el {vence}', 'texto': '<p>Texto de Ale para {nombre}</p>',
            'accion': 'prueba', 'prueba_a': 'ale@x.com'}, follow=True)
        self.assertContains(r, 'mandamos una prueba a ale@x.com')
        self.assertEqual(mail.outbox[0].to, ['ale@x.com'])
        self.assertIn('Texto de Ale para Nombre13', mail.outbox[0].alternatives[0][0])
        self.client.force_login(persona(14))
        self.assertEqual(self.client.get(reverse('recordatorio_renovacion')).status_code, 403)

    # ---------------------------------------------------------------- asociados a vencer

    def test_asociados_a_vencer_del_mes(self):
        admin = persona(15, is_staff=True)
        p1, p2 = persona(16), persona(17)
        a1 = self.carnet(p1, HOY - timedelta(days=360))
        self.carnet(p2, a1.inicio)
        self.carnet(p2, a1.get_vencimiento + timedelta(days=1), estado=False)   # p2 ya renovo
        self.client.force_login(admin)
        mes = a1.get_vencimiento.strftime('%Y-%m')
        r = self.client.get(reverse('asociados_a_vencer'), {'mes': mes})
        self.assertEqual((r.context['total'], r.context['renovaron'], r.context['pendientes']), (2, 1, 1))
        r = self.client.get(reverse('asociados_a_vencer'), {'mes': mes, 'ver': 'pendientes'})
        self.assertContains(r, 'Apellido16')
        self.assertNotContains(r, 'Apellido17')
        r = self.client.get(reverse('asociados_a_vencer'), {'mes': mes, 'exportar': 'xlsx'})
        self.assertIn('spreadsheetml', r['Content-Type'])
        self.client.force_login(p1)
        self.assertEqual(self.client.get(reverse('asociados_a_vencer')).status_code, 403)
