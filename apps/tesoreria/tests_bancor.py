"""Extracto de Bancor (24/12/2026). Los datos son inventados."""
from datetime import date
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from . import conciliacion as con
from . import nacion as bna
from .models import Categoria, Cuenta, ExtractoBanco, Movimiento
from .tests_nacion import CR, NacionBase, xls

HOY = date(2026, 12, 24)
APORTE = ('23/10/2026', '0000000336848', 'Crédito Transferencia Cajero / HomeBanking', '30111111118-900-VARAE', '3000000,00')
IMPUESTO = ('26/10/2026', '0000000336848', 'Impuesto sobre operaciones de credito', '', '-18000,00')
PAGO = ('18/11/2026', '0000000585102', 'TRANSFERENCIA HOMEBANKING E', '30222222226-POLICIA DE PRUEBA-VARCONT', '-640260,60')


def csv(*movs, saldo='643.06', codec='cp1252'):
    """movs del mas viejo al mas nuevo; el archivo sale al reves y con el saldo despues de cada uno."""
    filas, s = [], D(saldo)
    for m in movs:
        s += D(m[4].replace(',', '.'))
        filas.append(';'.join(c.ljust(20) for c in m) + ';' + str(s).replace('.', ',').rjust(18) + '  ')
    cab = ['Cuenta    ;CC $ 1 000  ; ; ; ; ', 'Fecha     ;Nro.Comprobante     ;Concepto   ;Descripcion   ;Monto      ;Saldo Parcial   ']
    return SimpleUploadedFile('Saldos_Movimientos.csv', '\r\n'.join(cab + filas[::-1] + ['']).encode(codec))


class BancorTests(NacionBase):
    def setUp(self):
        super().setUp()
        self.bancor = Cuenta.objects.get_or_create(nombre='Bancor', defaults={'tipo': Cuenta.BANCO})[0]
        self.donacion = Categoria.objects.create(nombre='Donación')
        Movimiento.objects.create(cuenta=self.bancor, fecha=date(2026, 3, 11), importe=D('643.06'), categoria=self.donacion,
                                  detalle_banco='30111111118-900-VARAE', origen=Movimiento.ORIGEN_HISTORICO)

    def subir(self, *movs, **k):
        return bna.importar(csv(*movs, **k), hoy=HOY)

    def test_importa_une_con_la_planilla_y_el_saldo_coincide(self):
        viejo = Movimiento.objects.create(cuenta=self.bancor, fecha=date(2026, 11, 18), importe=D('-640260.60'), concepto='adicionales',
                                          origen=Movimiento.ORIGEN_HISTORICO)
        e = self.subir(APORTE, IMPUESTO, PAGO)
        self.assertEqual((e.cuenta, e.nuevos, e.unidos, e.saldo, e.diferencia), (self.bancor, 2, 1, D('2342382.46'), D('0')))
        viejo.refresh_from_db()
        self.assertEqual((viejo.concepto, viejo.referencia, viejo.cuit), ('adicionales', '585102', '30222222226'))
        a = self.bancor.movimientos.get(importe=3000000)
        self.assertEqual((a.categoria, a.revisar, a.cuit, a.concepto), (self.donacion, True, '30111111118', 'Transferencia de CUIT 30111111118'))
        self.assertEqual(a.detalle_banco, '30111111118-900-VARAE')
        i = self.bancor.movimientos.get(importe=-18000)
        self.assertEqual((i.categoria.nombre, i.revisar), ('Gastos bancarios', False))
        e = self.subir(APORTE, IMPUESTO, PAGO, codec='utf-8')
        self.assertEqual((e.nuevos, e.unidos, e.repetidos, e.diferencia), (0, 0, 3, D('0')))

    def test_nombre_del_que_cobra(self):
        self.subir(PAGO)
        self.assertEqual(self.bancor.movimientos.get(importe=D('-640260.60')).concepto, 'Transferencia a Policia De Prueba')

    def test_no_se_mezcla_con_el_nacion_ni_con_los_pagos_de_atletas(self):
        self.importar([(date(2026, 12, 1), 1, CR, self.ana.cuil, '195000')])
        antes = con.datos_hasta()
        self.subir(APORTE)
        self.assertEqual(con.datos_hasta(), antes)
        self.assertEqual({m.cuenta for m in con.ingresos_sin_asignar()}, {self.nacion})

    def test_cortado_o_con_dias_de_menos(self):
        with self.assertRaisesMessage(bna.ErrorExtracto, 'no cierran'):
            b = csv(APORTE, IMPUESTO, PAGO).read().split(b'\r\n')
            bna.importar(SimpleUploadedFile('x.csv', b'\r\n'.join(b[:3] + b[4:])), hoy=HOY)
        with self.assertRaisesMessage(bna.ErrorExtracto, 'cortado'):
            bna.importar(SimpleUploadedFile('x.csv', csv(APORTE).read()[:-30]), hoy=HOY)
        self.subir(APORTE)
        with self.assertRaisesMessage(bna.ErrorExtracto, 'Faltan movimientos'):
            self.subir(PAGO, saldo='5')
        self.assertEqual(ExtractoBanco.objects.count(), 1)

    def test_pantalla(self):
        self.client.login(username='guada', password='x')
        url = reverse('tesoreria_nacion')
        self.assertContains(self.client.post(url, {'archivo': csv(APORTE)}, follow=True), 'Bancor: 1 movimientos nuevos')
        r = self.client.post(url, {'archivo': xls([(date(2026, 12, 1), 1, CR, '', '5000')])}, follow=True)
        self.assertContains(r, 'Banco Nación: 1 movimientos nuevos')
        self.assertContains(r, 'El saldo coincide con el banco')

    def test_la_planilla_no_repite_lo_del_extracto(self):
        from .importacion import importar
        from .tests import planilla
        self.subir(APORTE)
        r = importar(planilla([['1', 'Bancor', date(2026, 10, 23), 3000000, None, 'Donación', 'x', 'General', 'x', '', '', '', '', '', '', '', '']]),
                     log=lambda *a: None)
        self.assertEqual((r['nuevos'], r['omitidos_nacion']), (0, 1))
