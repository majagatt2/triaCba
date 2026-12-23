"""Extracto del Banco Nación y conciliacion con los pagos declarados (22/12/2026)."""
from datetime import date, timedelta
from decimal import Decimal as D
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.inscripcion.models import Eventos, EventoTipo, Inscripcion

from . import comprobantes as comp
from . import conciliacion as con
from . import mercadopago as mp
from . import nacion as bna
from .models import Categoria, Cuenta, ExtractoBanco, Gestion, LecturaComprobante, Movimiento, PagoAplicado, Unidad
from .tests import Base, usuario

HOY = date(2026, 12, 22)
CR, TX, DB, PD = 'CR TRANSF RECIBIDA D.TIT', 'GRAVAMEN LEY 25413/CRED', 'DB TRANSFERENCIA ENVIADA', 'DEBITO PAGO DIRECTO'


def pesos(n):
    return '$ ' + f'{D(n):,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def xls(movs, saldo='1000'):
    """movs del mas viejo al mas nuevo: (fecha, comprobante, concepto, cuit, importe). Como lo arma el banco."""
    import xlwt
    libro = xlwt.Workbook()
    h = libro.add_sheet('Hoja1')
    h.write(0, 0, 'Banco Nación')
    for c, t in enumerate(['Fecha', 'Comprobante', 'Concepto', 'Monto', 'Saldo']):
        h.write(5, c, t)
    antes, filas = D(saldo), []
    for f, comp, concepto, cuit, importe in movs:
        filas.append([f'{f:%d/%m/%Y}', str(comp), concepto + (f' - CUIT/CUIL: {cuit}' if cuit else ''), pesos(importe), pesos(antes)])
        antes += D(importe)
    for r, fila in enumerate(reversed(filas), 6):
        for c, v in enumerate(fila):
            h.write(r, c, v)
    b = BytesIO()
    libro.save(b)
    return SimpleUploadedFile('Ultimos movimientos.xls', b.getvalue())


class NacionBase(Base):
    def setUp(self):
        super().setUp()
        self.nacion = Cuenta.objects.get_or_create(nombre='Banco Nación', defaults={'tipo': Cuenta.BANCO})[0]
        self.recaudacion = Categoria.objects.get_or_create(nombre='Recaudación')[0]
        self.inscripciones = Gestion.objects.get_or_create(nombre='Inscripciones')[0]
        self.evento = Eventos.objects.create(
            año=2027, fechaEvento=date(2030, 1, 24), temporada='x', nombreEvento='STANDARD', lugar='-', cupo=1, contenido='-',
            tipo=EventoTipo.objects.create(tipoEvento='Triatlón'))
        self.unidad = Unidad.objects.create(nombre='STANDARD 2027')
        self.unidad.eventos.add(self.evento)
        self.ana = usuario('ana')
        type(self.ana).objects.filter(pk=self.ana.pk).update(first_name='Ana María', last_name='Gómez')
        self.ana.refresh_from_db()

    def inscribir(self, persona, importe=195000, fecha=date(2026, 12, 14), evento=None):
        return Inscripcion.objects.create(persona=persona, eventoRelacionado=evento or self.evento, formaPago='1', montoDebeAbonar=importe,
                                          montoAbonado=importe, fechaPago=fecha, obra_social='-')

    def importar(self, movs, saldo='1000', hoy=HOY):
        return bna.importar(xls(movs, saldo), nombre='x.xls', hoy=hoy)


class ImportarTests(NacionBase):
    M = [(date(2026, 12, 14), 21110, CR, '27111111114', '195000'), (date(2026, 12, 14), 0, TX, '', '-1170'),
         (date(2026, 12, 15), 77, PD, '', '-8766')]

    def test_importa_clasifica_y_no_repite(self):
        e = self.importar(self.M)
        self.assertEqual((e.nuevos, e.repetidos, e.saldo), (3, 0, D('186064.00')))
        self.assertEqual((e.diferencia, e.diferencia_inicial), (D('-1000'), D('-1000')))      # el portal arrancaba en 0
        m = self.nacion.movimientos.get(importe=195000)
        self.assertEqual((m.cuit, m.persona, m.revisar, m.concepto), ('27111111114', None, True, 'Transferencia de CUIL 27111111114'))
        tx = self.nacion.movimientos.get(importe=-1170)
        self.assertEqual((tx.revisar, tx.categoria.nombre), (False, 'Gastos bancarios'))
        e = self.importar(self.M + [(date(2026, 12, 16), 78, CR, '20222222223', '5000')])
        self.assertEqual((e.nuevos, e.repetidos), (1, 3))

    def test_los_de_hoy_y_los_incompletos_esperan(self):
        hoy = [(HOY, 0, CR, '', '150000')]
        e = self.importar(self.M + hoy)
        self.assertEqual((e.nuevos, e.sin_completar, e.hasta), (3, 1, date(2026, 12, 15)))
        # lo suben al dia siguiente, pero es el archivo bajado ayer: sigue incompleto y no entra
        self.assertEqual(self.importar(self.M + hoy, hoy=HOY + timedelta(days=1)).nuevos, 0)
        e = self.importar(self.M + [(HOY, 21130, CR, '27111111114', '150000')], hoy=HOY + timedelta(days=1))
        self.assertEqual((e.nuevos, self.nacion.movimientos.get(importe=150000).cuit), (1, '27111111114'))

    def test_faltan_dias(self):
        self.importar(self.M)
        with self.assertRaisesMessage(bna.ErrorExtracto, 'Faltan movimientos'):
            self.importar([(date(2026, 12, 18), 90, CR, '', '10')], saldo='999')
        self.assertEqual(self.importar([(date(2026, 12, 18), 90, CR, '', '10')], saldo='186064').nuevos, 1)     # empalma justo

    def test_archivo_equivocado_o_cortado(self):
        for malo in (SimpleUploadedFile('x.pdf', b'%PDF'), SimpleUploadedFile('x.xls', b'hola')):
            with self.assertRaises(bna.ErrorExtracto):
                bna.importar(malo, hoy=HOY)
        libro = xls(self.M).read()
        movs = bna.leer(BytesIO(libro))
        self.assertEqual([m['importe'] for m in movs], [D('195000'), D('-1170'), D('-8766')])
        import xlrd, xlwt
        h, nuevo = xlrd.open_workbook(file_contents=libro).sheet_by_index(0), xlwt.Workbook()
        s = nuevo.add_sheet('a')
        for n, r in enumerate(r for r in range(h.nrows) if r != 7):              # se borro un renglon del medio
            for c in range(5):
                s.write(n, c, h.cell_value(r, c))
        b = BytesIO()
        nuevo.save(b)
        b.seek(0)
        with self.assertRaisesMessage(bna.ErrorExtracto, 'no cierran'):
            bna.leer(b)
        self.assertFalse(ExtractoBanco.objects.exists())

    def test_une_con_lo_de_la_planilla_el_mismo_dia(self):
        viejo = Movimiento.objects.create(cuenta=self.nacion, fecha=date(2026, 12, 15), importe=-8766, concepto='Seguridad',
                                          origen=Movimiento.ORIGEN_HISTORICO)
        otro = Movimiento.objects.create(cuenta=self.nacion, fecha=date(2026, 12, 13), importe=195000, origen=Movimiento.ORIGEN_HISTORICO)
        e = self.importar(self.M)
        self.assertEqual((e.nuevos, e.unidos), (2, 1))
        viejo.refresh_from_db(), otro.refresh_from_db()
        self.assertTrue(viejo.id_externo and not otro.id_externo)
        self.assertEqual(viejo.concepto, 'Seguridad')

    def test_egreso_como_la_vez_anterior(self):
        self.importar([(date(2026, 11, 3), 5, DB, '20222222223', '-200')])
        Movimiento.objects.update(categoria=self.recaudacion, gestion=self.inscripciones, unidad=self.unidad, revisar=False)
        self.importar([(date(2026, 11, 3), 5, DB, '20222222223', '-200'), (date(2026, 12, 9), 9, DB, '20222222223', '-250')])
        m = Movimiento.objects.get(importe=-250)
        self.assertEqual((m.unidad, m.revisar), (self.unidad, True))


class ConciliarTests(NacionBase):
    def pagar(self, cuit, importe='195000', fecha=date(2026, 12, 14)):
        return self.importar([(fecha, 21110, CR, cuit, importe)])

    def test_mismo_cuil_e_importe_se_asigna_solo(self):
        i = self.inscribir(self.ana)
        self.assertEqual(self.pagar(self.ana.cuil).asignados, 1)
        m = Movimiento.objects.get()
        self.assertEqual((m.revisar, m.categoria, m.gestion, m.unidad), (False, self.recaudacion, self.inscripciones, self.unidad))
        self.assertEqual(i.pagos_aplicados.get().importe, 195000)
        self.assertEqual(con.asignar_automaticamente(), 0)

    def test_sin_unidad_queda_a_revisar_hasta_vincularla(self):
        self.unidad.eventos.clear()
        self.inscribir(self.ana)
        self.pagar(self.ana.cuil)
        self.assertTrue(Movimiento.objects.get().revisar)
        duatlon = Eventos.objects.create(año=2027, fechaEvento=date(2030, 1, 24), temporada='x', nombreEvento='DUATLON', lugar='-', cupo=1,
                                         contenido='-', tipo=self.evento.tipo)
        self.client.login(username='guada', password='x')
        url = reverse('tesoreria_catalogo_editar', args=['unidades', self.unidad.pk])
        self.assertContains(self.client.get(url), '24/01/2030 · DUATLON')
        r = self.client.post(url, {'nombre': 'STANDARD 2027', 'eventos': [self.evento.pk, duatlon.pk]}, follow=True)
        self.assertContains(r, '1 ingreso de sus inscripciones')
        m = Movimiento.objects.get()
        self.assertEqual((m.revisar, m.unidad, self.unidad.eventos.count()), (False, self.unidad, 2))
        otra = Unidad.objects.create(nombre='Otra cosa')                          # un evento no va en dos unidades
        r = self.client.post(reverse('tesoreria_catalogo_editar', args=['unidades', otra.pk]), {'nombre': 'Otra cosa', 'eventos': [duatlon.pk]})
        self.assertContains(r, 'ya está en otra unidad')

    def test_con_dudas_no_se_asigna(self):
        self.inscribir(self.ana)
        self.assertEqual(self.pagar('27999999990').asignados, 0)                  # pago otro
        Movimiento.objects.all().delete(), ExtractoBanco.objects.all().delete()
        self.assertEqual(self.pagar(self.ana.cuil, '190000').asignados, 0)        # otro importe
        Movimiento.objects.all().delete(), ExtractoBanco.objects.all().delete()
        self.inscribir(self.ana, evento=self.evento)                              # dos iguales el mismo dia
        self.assertEqual(self.pagar(self.ana.cuil).asignados, 0)

    def test_una_transferencia_por_la_familia(self):
        beto = usuario('beto')
        a, b = self.inscribir(self.ana, 100000), self.inscribir(beto, 95000)
        self.pagar(self.ana.cuil, '195000')
        m = Movimiento.objects.get()
        sug = con.sugerencias(con.ingresos_sin_asignar()[0], con.pagos_declarados())
        self.assertEqual(sug[0][1].persona_id, self.ana.pk)
        self.client.login(username='guada', password='x')
        r = self.client.get(reverse('tesoreria_conciliar'))
        self.assertContains(r, 'mismo CUIL')
        self.client.post(reverse('tesoreria_unir', args=[m.pk]), {'pago': [f'i{a.pk}', f'i{b.pk}']})
        m.refresh_from_db()
        self.assertEqual((m.aplicaciones.count(), m.revisar), (2, False))
        ap = PagoAplicado.objects.get(inscripcion=a)
        self.client.post(reverse('tesoreria_separar', args=[ap.pk]))
        m.refresh_from_db()
        self.assertTrue(m.revisar)
        self.assertEqual(con.ingresos_sin_asignar()[0].resta, 100000)

    def test_mercado_pago_por_nombre(self):
        self.inscribir(self.ana)
        c = Cuenta.objects.get_or_create(nombre='Mercado Pago', defaults={'tipo': Cuenta.BILLETERA})[0]
        base = dict(cuenta=c, fecha=date(2026, 12, 15), importe=195000, origen=Movimiento.ORIGEN_IMPORTADO, revisar=True)
        otra = Movimiento.objects.create(concepto='Transferencia recibida de Ana Gomez Lopez Diaz', **{**base, 'importe': 100})
        m = Movimiento.objects.create(concepto='Transferencia recibida de Ana Maria Gomez', **base)
        self.assertEqual(con.asignar_automaticamente(), 1)
        self.assertTrue(m.aplicaciones.exists() and not otra.aplicaciones.exists())

    def cobro(self, concepto, importe=195000, fecha=date(2026, 12, 14), **k):
        c = Cuenta.objects.get_or_create(nombre='Mercado Pago', defaults={'tipo': Cuenta.BILLETERA})[0]
        return Movimiento.objects.create(cuenta=c, concepto=concepto, importe=importe, fecha=fecha, revisar=True, origen=Movimiento.ORIGEN_IMPORTADO, **k)

    def llamar(self, nombre, apellido):
        type(self.ana).objects.filter(pk=self.ana.pk).update(first_name=nombre, last_name=apellido)
        self.ana.refresh_from_db()

    def test_nombres_como_los_manda_mercado_pago(self):
        p = lambda n, a, texto: (self.llamar(n, a), con.Pago('i', self.inscribir(self.ana)).nombre_en(con._texto(texto)))[1]
        for n, a, texto, esperado in [
                ('Martin Nicolas', 'Sparano', 'Cobro de Mart N Nicol S Sparano', 'nombre'),
                ('Martín', 'Núñez', 'Cobro de Mart N N Ez', ''), ('Ana', 'Núñez', 'Cobro de Ana Nu Ez', 'nombre'),
                ('José', 'Álvarez', 'Cobro de Jos  Lvarez', 'nombre'),
                ('Carlos Nicolas', 'Moroni', 'Cobro de Nico Moroni', 'parecido'),
                ('Juan Sebastian', 'Cuello', 'Cobro de Sebastián Cuello', 'parecido'),
                ('Nicolás Agustin', 'Romero Saez', 'Cobro de Nicolas Romero', 'parecido'),
                ('Martina', 'Sparano', 'Cobro de Martin Sparano', ''), ('Mariano', 'Goris', 'Cobro de Maria Goris', ''),
                ('Juana', 'Paz', 'Cobro de Juan Paz', ''), ('Ana', 'Gómez', 'Cobro de Ana Lopez', '')]:
            self.assertEqual(p(n, a, texto), esperado, (n, a, texto))

    def test_acentos_rotos_sobrenombre_y_pesos_de_diferencia_se_asignan(self):
        self.llamar('Martin Nicolas', 'Sparano')
        i = self.inscribir(self.ana, 194996)
        m = self.cobro('Cobro de Mart N Nicol S Sparano')
        self.assertEqual(con.asignar_automaticamente(), 1)
        m.refresh_from_db()
        self.assertEqual((m.revisar, m.aplicaciones.get().inscripcion), (False, i))
        self.assertEqual((con.pagos_declarados(), con.ingresos_libres()), ([], []))
        PagoAplicado.objects.all().delete()
        Movimiento.objects.update(concepto='Cobro de Nico Sparano', revisar=True, fecha=date(2026, 12, 18))
        self.assertEqual(con.asignar_automaticamente(), 0)                        # parecido, pero a 4 dias: lo confirma alguien
        self.assertEqual(con.sugerencias(con.ingresos_sin_asignar()[0], con.pagos_declarados())[0][2][0], 'nombre parecido')

    def test_unir_desde_los_que_no_aparecen_y_desde_movimientos(self):
        i = self.inscribir(self.ana, fecha=date(2026, 12, 1))
        self.pagar('27999999990', '10', fecha=date(2026, 12, 14))
        self.cobro('Otra cosa', 5, date(2026, 12, 20))
        m = self.cobro('Cobro de Pedro Suegro', fecha=date(2026, 12, 1), importe=195000)
        self.client.login(username='guada', password='x')
        r = self.client.get(reverse('tesoreria_conciliar') + '?ver=faltan')
        self.assertContains(r, 'Pedro Suegro')
        self.assertContains(r, reverse('tesoreria_unir', args=[m.pk]))
        buscar = reverse('tesoreria_buscar_ingreso', args=[f'i{i.pk}'])
        self.assertContains(self.client.get(buscar, {'q': 'suegro'}), 'Pedro Suegro')
        self.assertContains(self.client.get(buscar, {'q': '195.000'}), 'Pedro Suegro')
        self.assertContains(self.client.get(buscar, {'q': 'nadie'}), 'No hay nada sin unir')
        self.assertContains(self.client.get(reverse('tesoreria_movimientos') + '?ejercicio=todos'), reverse('tesoreria_buscar_pago', args=[m.pk]))
        desde = reverse('tesoreria_buscar_pago', args=[m.pk])
        self.assertContains(self.client.get(desde, {'q': 'gomez', 'volver': 'texto=suegro'}), 'Gómez')
        r = self.client.post(reverse('tesoreria_unir', args=[m.pk]), {'pago': f'i{i.pk}', 'a': 'movimientos', 'volver': 'texto=suegro&ejercicio=todos'})
        self.assertRedirects(r, reverse('tesoreria_movimientos') + '?texto=suegro&ejercicio=todos')
        self.assertContains(self.client.get(r.url), 'Gómez')
        self.assertContains(self.client.get(desde), 'Unido con')
        self.assertRedirects(self.client.get(buscar), reverse('tesoreria_conciliar'))
        self.client.login(username='conta', password='x')
        self.assertEqual(self.client.get(desde).status_code, 403)

    def leer(self, pago, texto):
        from django.utils import timezone
        LecturaComprobante.objects.create(**{'inscripcion': pago}, archivo='x', texto=comp.limpio(texto), leido_en=timezone.now())

    def test_unir_desde_aprobaciones(self):
        from django.contrib.auth.models import Group
        from apps.requisitos import servicio as req
        i = self.inscribir(self.ana)
        req.asegurar(i)
        m = self.cobro('Cobro de Pedro Suegro', fecha=date(2026, 12, 14))
        lejos = self.cobro('Cobro de Otra Persona', fecha=date(2026, 12, 28))
        guada = type(self.ana).objects.get(username='guada')
        guada.groups.add(Group.objects.get_or_create(name='Aprobador de pagos')[0])
        self.client.login(username='guada', password='x')
        ficha = reverse('aprobaciones_ficha', args=[i.pk])
        r = self.client.get(ficha + '?ver=pago')
        self.assertContains(r, reverse('tesoreria_unir', args=[m.pk]))
        self.assertContains(r, reverse('tesoreria_unir', args=[lejos.pk]))              # del mismo importe, aunque sea de otra fecha
        buscar = reverse('tesoreria_buscar_ingreso', args=[f'i{i.pk}'])
        self.assertContains(self.client.get(buscar + '?a=aprobaciones&volver=ver%3Dpago'), 'name="inscripcion"')
        r = self.client.post(reverse('tesoreria_unir', args=[m.pk]), {'pago': f'i{i.pk}', 'a': 'aprobaciones', 'inscripcion': i.pk, 'volver': 'ver=pago'})
        self.assertRedirects(r, ficha + '?ver=pago')
        r = self.client.get(ficha)
        self.assertContains(r, 'El pago está en la cuenta')
        self.assertNotContains(r, 'Unir con un ingreso')
        guada.groups.remove(Group.objects.get(name='Tesorería'))                       # sin permiso de Tesorería no se ofrece
        PagoAplicado.objects.all().delete()
        self.assertNotContains(self.client.get(ficha), 'Unir con un ingreso')

    def test_desde_movimientos_todos_los_del_importe(self):
        self.inscribir(self.ana, 155000, fecha=date(2026, 11, 1))
        m = self.cobro('Transferencia recibida · Bank Transfer', 155000)
        gasto = self.cobro('Retiro', -80000)
        caja = Cuenta.objects.get_or_create(nombre='Caja Alejandro', defaults={'tipo': Cuenta.CAJA})[0]
        self.client.login(username='guada', password='x')
        lista = reverse('tesoreria_movimientos')
        for t in ('155000', '155.000', '$ 155.000,00'):
            r = self.client.get(lista, {'texto': t, 'ejercicio': 'todos'})
            self.assertEqual([x.pk for x in r.context['pagina']], [m.pk])
        self.assertContains(r, reverse('tesoreria_buscar_pago', args=[m.pk]))
        r = self.client.get(reverse('tesoreria_buscar_pago', args=[m.pk]))
        self.assertContains(r, 'Pagos sin unir de')
        self.assertContains(r, 'Gómez')
        self.assertContains(self.client.get(reverse('tesoreria_movimiento_editar', args=[m.pk])), 'Ver pagos pendientes de')
        self.assertNotContains(self.client.get(lista, {'ejercicio': 'todos'}), 'a-caja')    # va adentro de la edicion
        self.assertContains(self.client.get(reverse('tesoreria_movimiento_editar', args=[gasto.pk])), 'Pasar a esa caja')
        self.client.post(reverse('tesoreria_movimiento_a_caja', args=[gasto.pk]), {'destino': caja.pk})
        self.assertEqual(caja.saldo(), 80000)

    def test_por_el_codigo_del_comprobante(self):
        beto, codigo = usuario('beto'), 'XJ8G7V957L1DWLPWNEMPYR'
        i, otro = self.inscribir(self.ana, 135000), self.inscribir(beto, 135000)
        m = self.cobro('Transferencia recibida · Bank Transfer', 135000, codigo=codigo, id_externo='mp|131350250702|payment|bruto', referencia='131350250702')
        self.assertEqual(con.asignar_automaticamente(), 0)
        self.leer(otro, 'Número de operación AAAA7V957L1DWLPWNEMZZZ')
        self.leer(i, 'Monto $ 135.000 Número de operación XJ8G7V957LIDWLPVNEMPYR')          # el lector confundio dos letras
        self.assertIn('código', con.sugerencias(con.ingresos_sin_asignar()[0], con.pagos_declarados())[0][2][0])
        self.assertEqual(con.asignar_automaticamente(), 1)
        self.assertEqual(m.aplicaciones.get().inscripcion, i)
        comp.limpiar()
        self.assertEqual([x.texto != '' for x in LecturaComprobante.objects.order_by('inscripcion_id')], [False, True])
        con.separar(m.aplicaciones.get())                                         # si alguien lo separa, no se vuelve a unir solo
        LecturaComprobante.objects.filter(inscripcion=i).update(texto=codigo)
        self.assertEqual(con.asignar_automaticamente(), 0)

    def test_comprobante_repetido_o_de_otro_importe_no_se_une_solo(self):
        i, j = self.inscribir(self.ana, 135000), self.inscribir(usuario('beto'), 135000)
        m = self.cobro('Transferencia recibida · Bank Transfer', 135000, id_externo='mp|131350250702|payment|bruto', referencia='131350250702')
        self.leer(i, 'operacion 131350250702'), self.leer(j, 'operacion 131350250702')
        self.assertEqual(con.asignar_automaticamente(), 0)
        LecturaComprobante.objects.filter(inscripcion=j).delete()
        Movimiento.objects.filter(pk=m.pk).update(importe=270000)
        self.assertEqual(con.asignar_automaticamente(), 0)
        self.assertEqual(con.sugerencias(con.ingresos_sin_asignar()[0], con.pagos_declarados())[0][1].obj, i)

    def test_cuil_de_un_familiar_en_el_comprobante(self):
        i = self.inscribir(self.ana)
        self.leer(i, 'De: MADRE CUIT/CUIL 27416821734 Para: 30-70807931-2 Asociacion')
        self.assertEqual(self.pagar('27416821734').asignados, 1)

    def test_lee_pdf_foto_y_pide_los_codigos(self):
        from io import StringIO
        from unittest import mock
        from django.core.management import call_command
        from PIL import Image, ImageDraw, ImageFont
        from reportlab.pdfgen import canvas
        if not comp.disponible():
            self.skipTest('sin tesseract')
        pdf, png = BytesIO(), BytesIO()
        c = canvas.Canvas(pdf)
        for k, t in enumerate(['Transferencia Inmediata', 'Monto $ 195.000,00', 'Apellido y Nombre MADRE DE ANA', 'Operacion XJ8G7V957L1DWLPWNEMPYR']):
            c.drawString(80, 700 - 30 * k, t)
        c.save()
        foto = Image.new('RGB', (900, 300), 'white')
        ImageDraw.Draw(foto).text((30, 100), 'Operacion 131350250799', fill='black', font=ImageFont.truetype('DejaVuSans.ttf', 44))
        foto.save(png, 'PNG')
        a, b = self.inscribir(self.ana), self.inscribir(usuario('beto'))
        a.comprobPago.save('a.pdf', SimpleUploadedFile('a.pdf', pdf.getvalue()))
        b.comprobPago.save('b.png', SimpleUploadedFile('b.png', png.getvalue()))
        ma = self.cobro('Transferencia recibida · Bank Transfer', id_externo='mp|131350250702|payment|bruto', referencia='131350250702')
        mb = self.cobro('Transferencia recibida · Bank Transfer', id_externo='mp|131350250799|payment|bruto', referencia='131350250799')
        r = mock.Mock(status_code=200, ok=True, json=lambda: {'point_of_interaction': {'transaction_data': {'e2e_id': 'XJ8G7V957L1DWLPWNEMPYR'}}})
        nada = mock.Mock(status_code=404, ok=False)
        with self.settings(MERCADOPAGO_ACCESS_TOKEN='x'), mock.patch('requests.get', side_effect=lambda u, **k: r if u.endswith('702') else nada):
            salida = StringIO()
            call_command('leer_comprobantes', stdout=salida)
        self.assertIn('1 códigos · 2 comprobantes leídos · 2 ingresos unidos', salida.getvalue())
        self.assertEqual((ma.aplicaciones.get().inscripcion, mb.aplicaciones.get().inscripcion), (a, b))
        self.assertEqual(Movimiento.objects.get(pk=mb.pk).codigo, '-')
        self.assertEqual(comp.leer_pendientes(), 0)
        self.inscribir(usuario('cata'))
        self.assertEqual(comp.leer_pendientes(por_dia=2), 0)                      # tope del dia
        a.comprobPago.delete(), b.comprobPago.delete()

    def test_ficha_de_aprobaciones_y_no_encontrados(self):
        from django.contrib.auth.models import Group
        from apps.requisitos.servicio import asegurar
        i = self.inscribir(self.ana, fecha=date(2026, 12, 1))
        asegurar(i)
        guada = type(self.ana).objects.get(username='guada')
        guada.is_staff = True
        guada.save()
        guada.groups.add(Group.objects.get_or_create(name='Aprobador de pagos')[0])
        self.client.login(username='guada', password='x')
        self.pagar('27999999990', '10', fecha=date(2026, 12, 14))
        url = reverse('aprobaciones_ficha', args=[i.pk])
        self.assertContains(self.client.get(url), 'Todavía no se unió con ningún ingreso')
        self.assertEqual([p.obj for p in con.no_encontrados()], [i])
        self.assertContains(self.client.get(reverse('tesoreria_conciliar') + '?ver=faltan'), 'Gómez')
        con.unir(Movimiento.objects.get(), con.pagos_declarados()[0])
        r = self.client.get(url)
        self.assertContains(r, 'El pago está en la cuenta')
        self.assertContains(r, 'Faltan encontrar')

    def test_pantalla_y_permisos(self):
        url = reverse('tesoreria_nacion')
        self.client.login(username='conta', password='x')
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(reverse('tesoreria_conciliar')).status_code, 403)
        self.client.login(username='guada', password='x')
        r = self.client.post(url, {'archivo': xls([(date(2026, 12, 1), 1, CR, self.ana.cuil, '195000')])}, follow=True)
        self.assertContains(r, '1 movimientos nuevos')
        self.assertContains(r, 'Es anterior al 01/12/2026')
        r = self.client.post(url, {'archivo': SimpleUploadedFile('a.xls', b'x')}, follow=True)
        self.assertContains(r, 'No es un archivo de Excel')

    def test_la_planilla_no_repite_lo_del_extracto(self):
        from .importacion import importar
        from .tests import planilla
        self.pagar(self.ana.cuil)
        r = importar(planilla([['1', 'Nacion', date(2026, 12, 15), 195000, None, 'Recaudación', 'Inscripciones', 'General', 'x', '', '', '', '', '', '', '', '']]),
                     log=lambda *a: None)
        self.assertEqual((r['nuevos'], r['omitidos_nacion']), (0, 1))


class DocumentoMpTests(NacionBase):
    def test_documento_del_pagador(self):
        from .tests_mp import CABECERA
        fila = ['2026-12-14T10:00:00.000-03:00', '999', '', 'release', 'money_transfer', '195000', '0', '195000', '0', '0', '0', '', '', '',
                '2026-12-14T10:00:00.000-03:00', 'SIN NOMBRE', self.ana.dni, '', '', '']
        self.inscribir(self.ana)
        mp.importar_csv(CABECERA + '\n' + ';'.join(fila))
        m = Movimiento.objects.get()
        self.assertEqual((m.persona, m.aplicaciones.count()), (self.ana, 1))
