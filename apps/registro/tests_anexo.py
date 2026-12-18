"""Pruebas de Administracion > Anexo Agencia (PDF): regla, ajustes, EMMAC editable, PDF y permisos."""
from datetime import date, timedelta
from io import BytesIO

from django.test import TestCase, override_settings

from apps.socio import anexo
from apps.socio import emmac as srv
from apps.socio.models import (AnexoAjuste, Asociado, AsociadoTipo, Emmac, EmmacCambio, EntrenadoresKempe,
                               EntrenamientoTurno)
from apps.socio.situacion import hoy_cordoba
from apps.usuarios.models import Persona

HOY = hoy_cordoba()
URL = '/registro/anexo_agencia/'


def persona(n, apellido, **extra):
    return Persona.objects.create_user(
        cuil=f'2055566677{n}', username=f'ax{n}', password='x', dni=f'5500000{n}', first_name='Nombre',
        last_name=apellido, email=f'ax{n}@x.com', domicilio='-', ciudad='Cba', telefono='1',
        fechaNacimiento=date(1990, 5, 5), **extra)


@override_settings(SECURE_SSL_REDIRECT=False)
class AnexoTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.tipo = AsociadoTipo.objects.create(tipoAsociado='Activo', duracion=365)
        turno = EntrenamientoTurno.objects.create(nombre='M', cupo_turno=1, desde='07:00', hasta='08:00')
        EntrenadoresKempe.objects.create(id=12, nombre='Sin entrenador', turno=turno, habilitado=True)
        cls.ent = EntrenadoresKempe.objects.create(nombre='Mauro Aguirre', turno=turno, habilitado=True, dni=30111222)
        cls.otro = EntrenadoresKempe.objects.create(nombre='Lucas Cocha', turno=turno, habilitado=True)
        cls.staff = persona(0, 'Staff', is_staff=True)
        cls.atleta = persona(9, 'Atleta')

    def carnet(self, p, entrenador=None, inicio=None, estado=True, emmac_vence=None):
        a = Asociado.objects.create(persona=p, tipoAsociado=self.tipo, obra_social='-', estado=estado,
                                    entrenador=entrenador or self.ent, inicio=inicio or HOY - timedelta(days=30))
        if emmac_vence:
            srv.registrar(p, emmac_vence)
        return a

    def test_regla(self):
        ok = persona(1, 'Bueno')
        self.carnet(ok, emmac_vence=HOY + timedelta(days=100))
        emmac_vencido = persona(2, 'Vencido')
        self.carnet(emmac_vencido, emmac_vence=HOY - timedelta(days=1))
        sin_emmac = persona(3, 'Sinemmac')
        self.carnet(sin_emmac)
        carnet_vencido = persona(4, 'Carnetviejo')
        self.carnet(carnet_vencido, inicio=HOY - timedelta(days=400), emmac_vence=HOY + timedelta(days=10))
        muy_viejo = persona(5, 'Exsocio')
        self.carnet(muy_viejo, inicio=HOY - timedelta(days=900), emmac_vence=HOY + timedelta(days=10))
        cambio = persona(6, 'Cambio')
        self.carnet(cambio, inicio=HOY - timedelta(days=500))
        self.carnet(cambio, entrenador=self.otro, emmac_vence=HOY + timedelta(days=10))   # hoy entrena con otro

        filas = {f['persona'].last_name: f for f in anexo.filas(self.ent.pk)}
        self.assertEqual(set(filas), {'Bueno', 'Vencido', 'Sinemmac', 'Carnetviejo'})
        self.assertTrue(filas['Bueno']['incluido'])
        self.assertEqual(filas['Vencido']['faltas'], ['EMMAC vencido'])
        self.assertEqual(filas['Sinemmac']['faltas'], ['Sin EMMAC'])
        self.assertEqual(filas['Carnetviejo']['faltas'], ['Carnet vencido'])
        self.assertEqual([f['persona'].last_name for f in anexo.filas(self.otro.pk)], ['Cambio'])

    def test_ajustes(self):
        p = persona(1, 'Turno')
        self.carnet(p, emmac_vence=HOY - timedelta(days=3))
        self.assertFalse(anexo.filas(self.ent.pk)[0]['incluido'])
        self.assertEqual(anexo.filas(self.ent.pk)[0]['estado'], 'arreglar')
        anexo.ajustar(p, True, 'Turno de renovación el 4/12', self.staff)
        f = anexo.filas(self.ent.pk)[0]
        self.assertTrue(f['incluido'])
        self.assertFalse(f['cumple'])
        self.assertEqual(f['estado'], 'ajustado')
        anexo.ajustar(p, False, 'Se arrepintió', self.staff)              # el ultimo manda
        self.assertFalse(anexo.filas(self.ent.pk)[0]['incluido'])
        self.assertEqual(anexo.filas(self.ent.pk)[0]['estado'], 'excluido')
        self.assertEqual(AnexoAjuste.objects.filter(persona=p).count(), 2)  # historial
        anexo.quitar_ajuste(p)
        self.assertIsNone(anexo.filas(self.ent.pk)[0]['ajuste'])

    def test_pantalla_y_acciones(self):
        p = persona(1, 'Pantalla')
        self.carnet(p, emmac_vence=HOY + timedelta(days=5))
        self.client.force_login(self.staff)
        r = self.client.get(URL, {'entrenador': self.ent.pk})
        self.assertContains(r, 'Pantalla')
        self.assertContains(r, 'Van en el Anexo: <b>1</b>', html=False)
        self.assertContains(r, 'Anexo I - Nómina de Deportistas')

        r = self.client.post(URL, {'entrenador': self.ent.pk, 'persona': p.pk, 'accion': 'excluir', 'motivo': ''})
        self.assertFalse(AnexoAjuste.objects.exists())                     # sin motivo no se puede
        self.client.post(URL, {'entrenador': self.ent.pk, 'persona': p.pk, 'accion': 'excluir', 'motivo': 'Lesión'})
        aj = AnexoAjuste.objects.get()
        self.assertEqual((aj.incluir, aj.motivo, aj.usuario), (False, 'Lesión', self.staff))

        nueva = HOY + timedelta(days=200)
        r = self.client.post(URL, {'entrenador': self.ent.pk, 'persona': p.pk, 'accion': 'emmac',
                                   'vencimiento': nueva.isoformat(), 'motivo': 'Leído del QR'})
        self.assertEqual(r.status_code, 302)
        e = srv.emmac_actual(p)
        self.assertEqual((e.vencimiento, e.fuente_vencimiento), (nueva, Emmac.FUENTE_MANUAL))
        c = EmmacCambio.objects.get(emmac=e, campo='vencimiento')
        self.assertEqual((c.usuario, c.motivo), (self.staff, 'Leído del QR'))

    def test_emmac_nuevo_si_no_tenia(self):
        p = persona(1, 'Nuevo')
        self.carnet(p)
        self.client.force_login(self.staff)
        self.client.post(URL, {'entrenador': self.ent.pk, 'persona': p.pk, 'accion': 'emmac',
                               'vencimiento': (HOY + timedelta(days=90)).isoformat(), 'motivo': 'Trajo el certificado'})
        self.assertEqual(srv.emmac_actual(p).origen, Emmac.ORIGEN_ASOCIACION)

    def test_pdf(self):
        from pypdf import PdfReader
        for i in range(30):
            self.carnet(persona(10 + i, f'Apellido{i:02d}'), emmac_vence=HOY + timedelta(days=50))
        self.client.force_login(self.staff)
        r = self.client.get(URL, {'entrenador': self.ent.pk, 'pdf': 1, 'nota': 'Nota de prueba'})
        self.assertEqual(r['Content-Type'], 'application/pdf')
        pdf = PdfReader(BytesIO(r.content))
        self.assertEqual(len(pdf.pages), 2)                                 # 28 + 2
        texto1, texto2 = pdf.pages[0].extract_text(), pdf.pages[1].extract_text()
        self.assertIn('Hoja 1 de 2', texto1)
        self.assertIn('Mauro Aguirre', texto1)
        self.assertIn('Apellido00', texto1)
        self.assertIn('Apellido29', texto2)
        self.assertIn('Nota de prueba', texto2)
        self.assertNotIn('Nota de prueba', texto1)

    def test_permisos(self):
        r = self.client.get(URL)
        self.assertEqual(r.status_code, 302)                                # al ingreso
        self.client.force_login(self.atleta)
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.get(URL, {'entrenador': self.ent.pk, 'pdf': 1}).status_code, 403)
