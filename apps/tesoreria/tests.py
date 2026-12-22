import itertools
from datetime import date
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .importacion import importar, tipo_comprobante
from .models import Categoria, Comprobante, Cuenta, Gestion, Movimiento, Transferencia, Unidad
from .templatetags.tesoreria_tags import pesos
from apps.usuarios.models import Persona

N = itertools.count(10)


def usuario(username, **extra):
    n = next(N)
    return Persona.objects.create_user(
        cuil=f'2033{n:07d}', username=username, password='x', dni=f'33{n:06d}', first_name='N', last_name='A',
        email=f'{username}@x.com', domicilio='-', ciudad='Cba', telefono='351', fechaNacimiento=date(1990, 1, 1), **extra)


def planilla(filas_caja, filas_prov=()):
    from openpyxl import Workbook
    libro = Workbook()
    h = libro.active
    h.title = 'CAJA'
    h.append(['cod', 'Planilla', 'Fecha Comprob', 'INGRESOS', 'EGRESOS', 'Contabilidad', 'Gestión', 'UNIDAD',
              'Concepto', 'Caja de', 'Referencia', 'Proveedor', 'TC', 'Nº', 'Foto', 'Observac', 'C'])
    for f in filas_caja:
        h.append(f)
    p = libro.create_sheet('Proveedores')
    p.append(['id_proveedor', 'Nombre', 'contacto', 'rubro', 'Email', 'Telefono', 'Celular', 'Cuit'])
    for f in filas_prov:
        p.append(f)
    b = BytesIO()
    libro.save(b)
    b.seek(0)
    return b


SIN_SSL = override_settings(SECURE_SSL_REDIRECT=False,
                            STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')


@SIN_SSL
class Base(TestCase):
    def setUp(self):
        self.mp = Cuenta.objects.create(nombre='Mercado Pago', tipo=Cuenta.BILLETERA)
        self.caja = Cuenta.objects.create(nombre='Caja Alejandro', tipo=Cuenta.CAJA, responsable='Alejandro')
        self.cat = Categoria.objects.create(nombre='Seguridad')
        self.ges = Gestion.objects.create(nombre='Ambulancia')
        self.uni = Unidad.objects.create(nombre='General')
        self.admin = usuario('adm', is_staff=True)
        self.carga = usuario('guada')
        self.carga.groups.add(Group.objects.create(name='Tesorería'))
        self.lector = usuario('conta')
        self.lector.groups.add(Group.objects.create(name='Tesorería lectura'))
        self.atleta = usuario('atleta')


class TransferenciaTests(Base):
    def test_crea_las_dos_patas_y_suma_cero(self):
        t = Transferencia.registrar(fecha=date(2026, 11, 1), origen=self.mp, destino=self.caja, importe='50000')
        self.assertEqual(t.movimientos.count(), 2)
        self.assertEqual(self.mp.saldo(), Decimal('-50000'))
        self.assertEqual(self.caja.saldo(), Decimal('50000'))
        self.assertEqual(sum(m.importe for m in Movimiento.objects.filter(categoria__nombre='Transferencia')), 0)
        self.assertTrue(Categoria.objects.get(nombre='Transferencia').es_movimiento_interno)

    def test_anular_borra_ambas(self):
        t = Transferencia.registrar(fecha=date(2026, 11, 1), origen=self.mp, destino=self.caja, importe=10)
        t.anular()
        self.assertFalse(Movimiento.objects.exists())
        self.assertFalse(Transferencia.objects.exists())

    def test_rechaza_misma_cuenta_e_importe_cero(self):
        with self.assertRaises(ValueError):
            Transferencia.registrar(fecha=date.today(), origen=self.mp, destino=self.mp, importe=10)
        with self.assertRaises(ValueError):
            Transferencia.registrar(fecha=date.today(), origen=self.mp, destino=self.caja, importe=0)
        self.assertFalse(Movimiento.objects.exists())


class PermisosTests(Base):
    def test_atleta_no_entra(self):
        self.client.login(username='atleta', password='x')
        self.assertEqual(self.client.get(reverse('tesoreria_tablero')).status_code, 403)

    def test_lector_ve_pero_no_carga(self):
        self.client.login(username='conta', password='x')
        self.assertEqual(self.client.get(reverse('tesoreria_tablero')).status_code, 200)
        self.assertEqual(self.client.get(reverse('tesoreria_movimientos')).status_code, 200)
        self.assertEqual(self.client.get(reverse('tesoreria_movimiento_nuevo')).status_code, 403)

    def test_importar_solo_staff(self):
        self.client.login(username='guada', password='x')
        self.assertEqual(self.client.get(reverse('tesoreria_importar')).status_code, 403)
        self.client.login(username='adm', password='x')
        self.assertEqual(self.client.get(reverse('tesoreria_importar')).status_code, 200)

    def test_anonimo_va_al_login(self):
        self.assertEqual(self.client.get(reverse('tesoreria_tablero')).status_code, 302)


class CargaTests(Base):
    def setUp(self):
        super().setUp()
        self.client.login(username='guada', password='x')

    def datos(self, **k):
        d = dict(tipo='egreso', monto='1500.50', cuenta=self.caja.pk, fecha='2026-11-20', categoria=self.cat.pk,
                 gestion=self.ges.pk, unidad=self.uni.pk, concepto='Ambulancia', comprobante_tipo='FB')
        d.update(k)
        return d

    def test_gasto_queda_negativo(self):
        r = self.client.post(reverse('tesoreria_movimiento_nuevo'), self.datos())
        self.assertRedirects(r, reverse('tesoreria_caja', args=[self.caja.pk]))
        m = Movimiento.objects.get()
        self.assertEqual(m.importe, Decimal('-1500.50'))
        self.assertEqual(m.creado_por, self.carga)
        self.assertEqual(m.origen, Movimiento.ORIGEN_MANUAL)

    def test_ingreso_queda_positivo_y_editar_mantiene_signo(self):
        self.client.post(reverse('tesoreria_movimiento_nuevo'), self.datos(tipo='ingreso', cuenta=self.mp.pk))
        m = Movimiento.objects.get()
        self.assertEqual(m.importe, Decimal('1500.50'))
        r = self.client.get(reverse('tesoreria_movimiento_editar', args=[m.pk]))
        self.assertContains(r, 'value="ingreso" ')
        self.client.post(reverse('tesoreria_movimiento_editar', args=[m.pk]), self.datos(tipo='egreso', monto='10', cuenta=self.mp.pk))
        m.refresh_from_db()
        self.assertEqual(m.importe, Decimal('-10'))

    def test_categoria_obligatoria(self):
        r = self.client.post(reverse('tesoreria_movimiento_nuevo'), self.datos(categoria=''))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Movimiento.objects.exists())

    def test_transferencia_por_pantalla(self):
        r = self.client.post(reverse('tesoreria_transferencia_nueva'), dict(
            fecha='2026-11-20', origen=self.mp.pk, destino=self.caja.pk, importe='8000', concepto='A rendir Ale'))
        self.assertRedirects(r, reverse('tesoreria_caja', args=[self.caja.pk]))
        self.assertEqual(self.caja.saldo(), 8000)
        r = self.client.get(reverse('tesoreria_caja', args=[self.caja.pk]))
        self.assertContains(r, 'desde Mercado Pago')

    def test_movimiento_de_transferencia_no_se_edita_ni_borra(self):
        t = Transferencia.registrar(fecha=date.today(), origen=self.mp, destino=self.caja, importe=10)
        m = t.movimientos.first()
        self.client.post(reverse('tesoreria_movimiento_borrar', args=[m.pk]))
        self.assertEqual(Movimiento.objects.count(), 2)

    def test_tablero_suma_bien_con_varias_fechas(self):
        for dia, imp in ((1, 100), (2, 250), (3, -50)):
            Movimiento.objects.create(cuenta=self.mp, fecha=date(2026, 11, dia), importe=imp)
        r = self.client.get(reverse('tesoreria_tablero'))
        self.assertEqual([x['saldo'] for x in r.context['bancos'] if x['cuenta'] == self.mp], [300])

    def test_pantallas_y_filtros(self):
        Transferencia.registrar(fecha=date(2026, 11, 1), origen=self.mp, destino=self.caja, importe=100)
        self.client.post(reverse('tesoreria_movimiento_nuevo'), self.datos())
        r = self.client.get(reverse('tesoreria_movimientos'), {'tipo': 'egresos', 'texto': 'ambul'})
        self.assertEqual(r.context['totales']['n'], 1)
        r = self.client.get(reverse('tesoreria_tablero'))
        self.assertContains(r, 'Caja Alejandro')
        self.assertContains(r, 'saldo negativo')
        r = self.client.get(reverse('tesoreria_movimientos'), {'exportar': 'xlsx'})
        self.assertEqual(r['Content-Type'][:23], 'application/vnd.openxml')


@SIN_SSL
@override_settings(TESORERIA_MP_DESDE=date.max)   # estos tests usan filas de Mercado Pago de cualquier fecha
class ImportacionTests(TestCase):
    FILAS = [
        ['1', 'Mercado Pago', '01/10/2026', 30000, None, 'cuota asociativa', 'Socios', 'General', 'Cuota', 'detalle MP', 'op1', None, '', '', '', '', ''],
        ['2', 'Mercado Pago', '02/10/2026', 30000, None, 'Cuota asociativa', 'Socios', 'General', 'Cuota', '', 'op2', None, '', '', '', '', ''],
        ['3', 'Caja', '03/10/2026', None, 2500, 'GB', 'Bancos', 'General', 'Ticket nafta', 'Caja Alejandro', '', 'P1', 'Fc B', '12', '', '', ''],
        ['4', 'Caja', '04/10/2026', None, 100, 'Varios', 'Varios', 'General', 'sin caja', 'Ale', '', None, 'tk', '', '', '', ''],
        ['5', 'Caja', None, None, 100, 'Varios', 'Varios', 'General', 'sin fecha', 'Caja Alejandro', '', None, '', '', '', '', ''],
    ]

    def test_importa_unifica_y_es_idempotente(self):
        r = importar(planilla(self.FILAS, [['P1', 'YPF', '', 'Combustible', '', '', '', '30-1234-5']]), log=lambda *_: None)
        self.assertEqual((r['nuevos'], r['sin_fecha'], r['proveedores']), (4, 1, 1))
        self.assertEqual(Categoria.objects.filter(nombre__iexact='cuota asociativa').count(), 1)
        self.assertTrue(Categoria.objects.filter(nombre='Gastos bancarios').exists())
        self.assertEqual(Cuenta.objects.get(nombre='Mercado Pago').saldo(), 60000)
        caja = Cuenta.objects.get(nombre='Caja Alejandro')
        self.assertEqual(caja.saldo(), -2500)
        m = caja.movimientos.get()
        self.assertEqual((m.comprobante_tipo, m.proveedor.nombre), (Comprobante.FACTURA_B, 'YPF'))
        self.assertEqual(Cuenta.objects.get(nombre='Caja sin asignar').saldo(), -100)
        r = importar(planilla(self.FILAS), log=lambda *_: None)
        self.assertEqual((r['nuevos'], r['actualizados']), (0, 0))
        self.assertEqual(Movimiento.objects.count(), 4)

    def test_pantalla_importar(self):
        usuario('adm', is_staff=True)
        self.client.login(username='adm', password='x')
        archivo = SimpleUploadedFile('p.xlsx', planilla(self.FILAS).read())
        r = self.client.post(reverse('tesoreria_importar'), {'archivo': archivo})
        self.assertContains(r, 'Movimientos nuevos: <b>4</b>')


class UtilTests(TestCase):
    def test_tipo_comprobante(self):
        for texto, esperado in [('Fc B', 'FB'), ('FC  B', 'FB'), ('fac b', 'FB'), ('FC', 'F'), ('FA', 'FA'), ('fc c', 'FC'),
                                ('tk', 'TK'), ('Tck', 'TK'), ('recibo', 'RC'), ('s/c', 'SC'), ('', ''), ('cualquiera', 'OT')]:
            self.assertEqual(tipo_comprobante(texto), esperado, texto)

    def test_pesos(self):
        self.assertEqual(pesos(Decimal('1234567.8')), '$ 1.234.567,80')
        self.assertEqual(pesos(-50), '−$ 50,00')
        self.assertEqual(pesos(None), '')


class EjercicioTests(Base):
    def test_rango_y_anio(self):
        from . import ejercicio as ej
        self.assertEqual(ej.rango(2026), (date(2026, 4, 1), date(2027, 3, 31)))
        self.assertEqual((ej.anio_de(date(2026, 4, 1)), ej.anio_de(date(2027, 3, 31))), (2026, 2026))
        self.assertEqual(ej.anio_de(date(2026, 3, 31)), 2025)
        self.assertEqual(ej.nombre(2026), '2026/27')

    def test_movimientos_filtra_por_ejercicio_actual(self):
        from . import ejercicio as ej
        desde, _ = ej.rango(ej.anio_de(date.today()))
        Movimiento.objects.create(cuenta=self.mp, fecha=desde, importe=10)
        Movimiento.objects.create(cuenta=self.mp, fecha=desde.replace(year=desde.year - 1), importe=20)
        self.client.login(username='conta', password='x')
        r = self.client.get(reverse('tesoreria_movimientos'))
        self.assertEqual(r.context['totales']['n'], 1)
        self.assertEqual(self.client.get(reverse('tesoreria_movimientos'), {'ejercicio': 'todos'}).context['totales']['n'], 2)
        r = self.client.get(reverse('tesoreria_movimientos'), {'desde': desde.replace(year=desde.year - 1).isoformat()})
        self.assertEqual(r.context['totales']['n'], 2)   # fechas a mano: no se aplica el ejercicio por defecto

    def test_comprobante_de_mas_de_2mb_rechazado(self):
        self.client.login(username='guada', password='x')
        grande = SimpleUploadedFile('f.pdf', b'x' * (3 * 1024 * 1024), content_type='application/pdf')
        r = self.client.post(reverse('tesoreria_movimiento_nuevo'), dict(
            tipo='egreso', monto='10', cuenta=self.caja.pk, fecha='2026-11-20', categoria=self.cat.pk,
            gestion=self.ges.pk, unidad=self.uni.pk, archivo=grande))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Movimiento.objects.exists())


class CatalogosTests(Base):
    """Proveedores y unidades desde la app: alta con control de repetidos y activar / desactivar."""
    def setUp(self):
        super().setUp()
        from .models import Proveedor
        self.Proveedor = Proveedor
        self.prov = Proveedor.objects.create(nombre='Gráfica Sur S.R.L.', cuit='30-71234567-8')
        self.url = reverse('tesoreria_catalogo', args=['proveedores'])
        self.client.login(username='guada', password='x')

    def test_permisos(self):
        self.assertContains(self.client.get(self.url), 'Gráfica Sur')
        for quien in ('conta', 'atleta'):
            self.client.login(username=quien, password='x')
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.post(self.url, {'nombre': 'Nuevo'}).status_code, 403)
        self.assertEqual(self.Proveedor.objects.count(), 1)

    def test_repetido_exacto_no_se_carga_ni_confirmando(self):
        r = self.client.post(self.url, {'nombre': ' grafica  SUR srl', 'igual': 'on'})
        self.assertContains(r, 'Ya existe')
        r = self.client.post(self.url, {'nombre': 'Otro nombre', 'cuit': '30712345678'})
        self.assertContains(r, 'Ese CUIT ya lo tiene')
        self.assertEqual(self.Proveedor.objects.count(), 1)

    def test_parecido_pide_confirmar(self):
        r = self.client.post(self.url, {'nombre': 'Grafica Sur Córdoba'})
        self.assertContains(r, '¿No es alguno de estos?')
        self.assertEqual(self.Proveedor.objects.count(), 1)
        self.client.post(self.url, {'nombre': 'Grafica Sur Córdoba', 'igual': 'on'})
        self.assertEqual(self.Proveedor.objects.count(), 2)

    def test_alta_rapida_json(self):
        ajax = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        r = self.client.post(self.url, {'nombre': 'Grafica Sud SRL'}, **ajax).json()
        self.assertEqual((r['ok'], r['confirmar'], r['parecidos']), (False, True, ['Gráfica Sur S.R.L.']))
        r = self.client.post(self.url, {'nombre': 'Ambulancias Norte', 'cuit': '20123456789'}, **ajax).json()
        p = self.Proveedor.objects.get(pk=r['id'])
        self.assertEqual((p.nombre, p.cuit, p.activa), ('Ambulancias Norte', '20-12345678-9', True))

    def test_desactivar_y_activar(self):
        url = reverse('tesoreria_catalogo_activar', args=['proveedores', self.prov.pk])
        self.client.post(url, {'activa': '0'}, follow=True)          # follow: que se muestre y consuma el aviso
        self.assertNotContains(self.client.get(reverse('tesoreria_movimiento_nuevo')), 'Gráfica Sur')
        self.client.post(url, {'activa': '1'})
        self.assertContains(self.client.get(reverse('tesoreria_movimiento_nuevo')), 'Gráfica Sur')
        self.client.get(url)
        self.prov.refresh_from_db()
        self.assertTrue(self.prov.activa)

    def test_unidades(self):
        url = reverse('tesoreria_catalogo', args=['unidades'])
        Unidad.objects.create(nombre='Fecha 1 2026')
        self.client.post(url, {'nombre': 'Fecha 2 2026'})                # cambia el número: no es un parecido
        self.assertTrue(Unidad.objects.filter(nombre='Fecha 2 2026').exists())
        self.assertContains(self.client.post(url, {'nombre': 'GENERAL'}), 'Ya existe')
        t = Unidad.objects.create(nombre='Transferencia')
        self.client.post(reverse('tesoreria_catalogo_activar', args=['unidades', t.pk]), {'activa': '0'})
        self.client.post(reverse('tesoreria_catalogo_editar', args=['unidades', t.pk]), {'nombre': 'Pases'})
        t.refresh_from_db()
        self.assertEqual((t.nombre, t.activa), ('Transferencia', True))

    def test_editar_sin_cambiar_el_nombre(self):
        self.Proveedor.objects.create(nombre='GRAFICA SUR SRL')           # repetido viejo de la planilla
        self.client.post(reverse('tesoreria_catalogo_editar', args=['proveedores', self.prov.pk]),
                         {'nombre': self.prov.nombre, 'cuit': self.prov.cuit, 'rubro': 'Imprenta'})
        self.prov.refresh_from_db()
        self.assertEqual(self.prov.rubro, 'Imprenta')
        self.assertEqual(self.client.get(reverse('tesoreria_catalogo', args=['otros'])).status_code, 404)
