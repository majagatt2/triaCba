from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from . import mercadopago as mp
from .models import Movimiento, SincronizacionMP, Transferencia
from .tests import Base

CABECERA = ('DATE;SOURCE_ID;EXTERNAL_REFERENCE;RECORD_TYPE;DESCRIPTION;NET_CREDIT_AMOUNT;NET_DEBIT_AMOUNT;GROSS_AMOUNT;'
            'MP_FEE_AMOUNT;FINANCING_FEE_AMOUNT;TAXES_AMOUNT;BALANCE_AMOUNT;PAYMENT_METHOD;PAYMENT_METHOD_TYPE;'
            'TRANSACTION_DATE;PAYER_NAME;PAYER_ID_NUMBER;SALE_DETAIL;OPERATION_TAGS;PAYOUT_BANK_ACCOUNT_NUMBER')


def fila(fecha, sid, tipo, desc, credito='0', debito='0', bruto='0', comision='0', imp='0', saldo='', pagador='', cbu=''):
    return ';'.join([fecha, sid, '', tipo, desc, credito, debito, bruto, comision, '0', imp, saldo, 'account_money', '',
                     fecha, pagador, '', '', '', cbu])


CSV = '\n'.join([
    CABECERA,
    fila('2026-10-01T00:00:00.000-03:00', '', 'initial_available_balance', '', saldo='1000000.00'),
    # un cobro con comision e impuestos: se separa en tres movimientos
    fila('2026-10-03T10:00:00.000-03:00', '111', 'release', 'payment', credito='9000.00', bruto='10000.00',
         comision='-700.00', imp='-300.00', saldo='1009000.00', pagador='JUAN PEREZ'),
    # una transferencia recibida sin comision, que ya estaba cargada a mano (se une)
    fila('2026-10-05T12:00:00.000-03:00', '222', 'release', 'money_transfer', credito='5000.00', saldo='1014000.00'),
    # un retiro al banco, con el impuesto al debito
    fila('2026-10-06T09:00:00.000-03:00', '333', 'release', 'payout', debito='4024.00', bruto='-4000.00', imp='-24.00',
         saldo='1009976.00', cbu='0110001234'),
    # un pago con dinero en cuenta: Mercado Pago reserva, devuelve y despues debita (las reservas suman cero)
    fila('2026-10-13T17:28:00.000-03:00', '444', 'release', 'reserve_for_payment', debito='754500.00', bruto='-754500.00',
         saldo='255476.00'),
    fila('2026-10-13T17:28:00.000-03:00', '444', 'release', 'reserve_for_payment', credito='754500.00', bruto='754500.00',
         saldo='1009976.00'),
    fila('2026-10-13T17:28:00.000-03:00', '444', 'release', 'payment', debito='754500.00', bruto='-750000.00',
         imp='-4500.00', saldo='255476.00', pagador='ASOCIACION DE TRIATLON'),
    fila('2026-11-30T23:59:59.000-03:00', '', 'total', '', credito='255476.00', saldo='0.00'),
])


@override_settings(MERCADOPAGO_ACCESS_TOKEN='TEST', TESORERIA_MP_DESDE=date(2026, 10, 1))
class ImportarMercadoPago(Base):
    def test_separa_une_y_no_duplica(self):
        manual = Movimiento.objects.create(cuenta=self.mp, fecha=date(2026, 10, 4), importe=Decimal('5000'),
                                           concepto='Inscripción cargada a mano', origen=Movimiento.ORIGEN_MANUAL)
        # cargado a mano con el impuesto incluido: se une y el impuesto no se agrega aparte
        pago = Movimiento.objects.create(cuenta=self.mp, fecha=date(2026, 10, 13), importe=Decimal('-754500'),
                                         concepto='Pago ambulancia', origen=Movimiento.ORIGEN_HISTORICO)
        r = mp.importar_csv(CSV)
        self.assertEqual((r['nuevos'], r['unidos']), (5, 2))
        self.assertEqual(r['saldo'], Decimal('255476.00'))        # el renglon "total" no pisa el saldo
        manual.refresh_from_db()
        pago.refresh_from_db()
        self.assertEqual(manual.id_externo, 'mp|222|money_transfer|neto')
        self.assertEqual(pago.id_externo, 'mp|444|payment|neto')
        importes = sorted(Movimiento.objects.filter(cuenta=self.mp).values_list('importe', flat=True))
        self.assertEqual(importes, [Decimal(x) for x in ('-754500', '-4000', '-700', '-300', '-24', '5000', '10000')])
        self.assertEqual(self.mp.saldo(), Decimal('255476') - Decimal('1000000'))   # el saldo inicial no esta en el test
        # las comisiones e impuestos ya van a gastos bancarios y no hay que revisarlas
        self.assertEqual(Movimiento.objects.filter(revisar=True).count(), 2)
        self.assertEqual(Movimiento.objects.get(importe=-700).categoria.nombre, 'Gastos bancarios')
        self.assertIn('Juan Perez', Movimiento.objects.get(importe=10000).concepto)
        self.assertIn('terminada en 001234', Movimiento.objects.get(importe=-4000).concepto)
        # importar el mismo reporte otra vez no agrega nada
        r = mp.importar_csv(CSV)
        self.assertEqual((r['nuevos'], r['unidos']), (0, 0))
        self.assertEqual(Movimiento.objects.filter(cuenta=self.mp).count(), 7)

    def test_no_une_con_septiembre(self):
        # septiembre ya esta completo en la planilla: un cobro igual del 30/9 no es el del 3/10
        sep = Movimiento.objects.create(cuenta=self.mp, fecha=date(2026, 9, 30), importe=Decimal('10000'),
                                        concepto='Cobro de septiembre', origen=Movimiento.ORIGEN_HISTORICO)
        r = mp.importar_csv(CSV)
        sep.refresh_from_db()
        self.assertEqual((sep.id_externo, r['unidos']), ('', 0))

    def test_pago_cargado_sin_impuesto(self):
        pago = Movimiento.objects.create(cuenta=self.mp, fecha=date(2026, 10, 14), importe=Decimal('-750000'),
                                         concepto='Pago ambulancia', origen=Movimiento.ORIGEN_MANUAL)
        mp.importar_csv(CSV)
        pago.refresh_from_db()
        self.assertEqual(pago.id_externo, 'mp|444|payment|bruto')
        imp = Movimiento.objects.get(importe=-4500)
        self.assertFalse(imp.revisar)
        self.assertEqual(imp.concepto, 'Impuesto a los débitos y créditos (op. 444)')
        texto = Movimiento.objects.get(importe=-4000).concepto
        self.assertIn('completar', texto)

    def test_sincronizar_pide_e_importa(self):
        respuestas = []

        def api(metodo, ruta='', **kw):
            respuestas.append((metodo, ruta))
            r = mock.Mock()
            if metodo == 'POST':
                r.status_code, r.json.return_value = 202, {'id': 77}
            elif ruta == '/list':
                r.json.return_value = [{'id': 77, 'status': 'enabled', 'file_name': 'reserve-release-1'}]
            else:
                r.content = CSV.encode('utf-8')
            return r

        with mock.patch.object(mp, '_api', side_effect=api), mock.patch.object(mp, 'asegurar_configuracion'):
            importadas, nuevo = mp.sincronizar(pedir_nuevo=True)
            self.assertEqual(importadas, [])
            self.assertEqual(nuevo.mp_id, '77')
            self.assertEqual(nuevo.desde.astimezone(mp.ARG).date(), date(2026, 10, 1))
            importadas, nuevo = mp.sincronizar()
        self.assertEqual(len(importadas), 1)
        s = SincronizacionMP.objects.get()
        self.assertEqual((s.estado, s.nuevos, s.saldo_mp), (SincronizacionMP.IMPORTADO, 8, Decimal('255476.00')))
        # el siguiente pedido arranca unos dias antes de donde termino el anterior (sin duplicar)
        with mock.patch.object(mp, '_api', side_effect=api), mock.patch.object(mp, 'asegurar_configuracion'):
            nuevo = mp.pedir()
        # unos dias antes de donde termino el anterior, desde la medianoche (Mercado Pago arma dias enteros)
        from datetime import datetime, time
        dia = (s.hasta - timedelta(days=3)).astimezone(mp.ARG).date()
        self.assertEqual(nuevo.desde, datetime.combine(dia, time(0), mp.ARG))

    def test_pedido_viejo_queda_en_error(self):
        s = SincronizacionMP.objects.create(desde=timezone.now(), hasta=timezone.now(), mp_id='5')
        SincronizacionMP.objects.filter(pk=s.pk).update(pedido_en=timezone.now() - timedelta(hours=7))
        r = mock.Mock()
        r.json.return_value = []
        with mock.patch.object(mp, '_api', return_value=r):
            mp.sincronizar()
        s.refresh_from_db()
        self.assertEqual(s.estado, SincronizacionMP.ERROR)

    def test_tablero_boton_y_revisar(self):
        mp.importar_csv(CSV)
        self.client.force_login(self.carga)
        with mock.patch.object(mp, '_api') as api:
            api.return_value.json.return_value = []
            r = self.client.get(reverse('tesoreria_tablero'))
        self.assertContains(r, 'Actualizar desde Mercado Pago')
        self.assertContains(r, 'para revisar')
        r = self.client.get(reverse('tesoreria_movimientos') + '?revisar=on&ejercicio=todos')
        self.assertEqual(len(r.context['pagina'].object_list), 4)   # cobro, transferencia, retiro y pago
        self.assertContains(r, 'A revisar')
        with mock.patch.object(mp, 'pedir') as pedir:
            self.client.post(reverse('tesoreria_mp_actualizar'))
        pedir.assert_called_once()
        # el lector no puede pedir
        self.client.force_login(self.lector)
        self.assertEqual(self.client.post(reverse('tesoreria_mp_actualizar')).status_code, 403)

    def test_guardar_marca_revisado(self):
        mp.importar_csv(CSV)
        m = Movimiento.objects.get(importe=10000)
        self.client.force_login(self.carga)
        r = self.client.post(reverse('tesoreria_movimiento_editar', args=[m.pk]), {
            'tipo': 'ingreso', 'fecha': '03/10/2026', 'monto': '10000', 'cuenta': self.mp.pk, 'categoria': self.cat.pk,
            'gestion': self.ges.pk, 'unidad': self.uni.pk, 'concepto': 'Inscripción'})
        self.assertEqual(r.status_code, 302, getattr(r, 'context', None) and r.context['form'].errors)
        m.refresh_from_db()
        self.assertFalse(m.revisar)

    def test_convertir_retiro_en_entrega_a_caja(self):
        m = Movimiento.objects.create(cuenta=self.mp, fecha=date(2026, 10, 8), importe=Decimal('-20000'),
                                      concepto='Retiro', origen=Movimiento.ORIGEN_IMPORTADO, revisar=True)
        self.client.force_login(self.carga)
        r = self.client.get(reverse('tesoreria_movimiento_editar', args=[m.pk]))
        self.assertContains(r, 'Pasar a esa caja')
        self.client.post(reverse('tesoreria_movimiento_a_caja', args=[m.pk]), {'destino': self.caja.pk})
        m.refresh_from_db()
        self.assertIsNotNone(m.transferencia_id)
        self.assertFalse(m.revisar)
        self.assertEqual(self.caja.saldo(), Decimal('20000'))
        self.assertEqual(self.mp.saldo(), Decimal('-20000'))
        self.assertEqual(Transferencia.objects.count(), 1)
        # deshacer: el retiro de Mercado Pago no se borra, vuelve a estar sin clasificar
        self.assertContains(self.client.get(reverse('tesoreria_movimientos') + '?ejercicio=todos'), 'Deshacer')
        r = self.client.post(reverse('tesoreria_transferencia_anular', args=[m.transferencia_id]), {'volver': 'ejercicio=todos'})
        self.assertRedirects(r, reverse('tesoreria_movimientos') + '?ejercicio=todos')
        m.refresh_from_db()
        self.assertEqual((m.transferencia_id, m.revisar, m.categoria, m.importe), (None, True, None, Decimal('-20000')))
        self.assertEqual((self.caja.saldo(), self.mp.saldo(), Transferencia.objects.count()), (0, Decimal('-20000'), 0))

    def test_planilla_omite_mercado_pago_desde_octubre(self):
        from .importacion import importar
        from .tests import planilla
        archivo = planilla([
            [1, 'Mercado Pago', date(2026, 9, 30), 100, None, 'Seguridad', 'Ambulancia', 'General', 'sep', '', '', '', '', '', '', '', ''],
            [2, 'Mercado Pago', date(2026, 10, 2), 200, None, 'Seguridad', 'Ambulancia', 'General', 'oct', '', '', '', '', '', '', '', ''],
        ])
        r = importar(archivo)
        self.assertEqual(r.get('omitidos_mp'), 1)
        self.assertEqual(list(Movimiento.objects.values_list('concepto', flat=True)), ['sep'])

    def test_asignar_varios(self):
        mp.importar_csv(CSV)
        ids = list(Movimiento.objects.filter(revisar=True, importe__gt=0).values_list('pk', flat=True))
        self.client.force_login(self.carga)
        r = self.client.get(reverse('tesoreria_movimientos') + '?revisar=on&ejercicio=todos')
        self.assertContains(r, 'Aplicar y marcar revisados')
        r = self.client.post(reverse('tesoreria_asignar'), {'mov': ids, 'categoria': self.cat.pk, 'unidad': self.uni.pk,
                                                           'volver': 'revisar=on&ejercicio=todos'})
        self.assertRedirects(r, reverse('tesoreria_movimientos') + '?revisar=on&ejercicio=todos', fetch_redirect_response=False)
        for m in Movimiento.objects.filter(pk__in=ids):
            self.assertEqual((m.categoria, m.unidad, m.gestion, m.revisar), (self.cat, self.uni, None, False))
        self.assertEqual(Movimiento.objects.filter(revisar=True).count(), 2)
        self.client.force_login(self.lector)
        self.assertEqual(self.client.post(reverse('tesoreria_asignar'), {'mov': ids}).status_code, 403)


@override_settings(MERCADOPAGO_ACCESS_TOKEN='TEST', TESORERIA_MP_DESDE=date(2026, 10, 1))
class ReporteRedondeado(Base):
    """Como responde Mercado Pago de verdad: el pedido devuelve un id que no es el del listado, y el reporte
    sale por dias enteros en hora argentina (empieza antes y termina despues de lo pedido)."""

    def test_encuentra_el_reporte_aunque_cambien_id_y_fechas(self):
        from datetime import datetime, timezone as tz
        s = SincronizacionMP.objects.create(desde=datetime(2026, 11, 28, 2, 59, 59, tzinfo=tz.utc),
                                            hasta=datetime(2026, 12, 6, 16, 17, 49, tzinfo=tz.utc), mp_id='894050346')
        SincronizacionMP.objects.filter(pk=s.pk).update(pedido_en=datetime(2026, 12, 6, 16, 17, 50, tzinfo=tz.utc))
        listado = [
            # uno viejo que tambien "cubre" fechas parecidas pero se armo antes del pedido: no sirve
            {'id': 1, 'begin_date': '2026-10-01T03:00:00Z', 'end_date': '2026-12-07T02:59:59Z', 'status': 'enabled',
             'file_name': 'viejo.csv', 'date_created': '2026-11-30T22:19:44.000-04:00'},
            {'id': 69931140, 'begin_date': '2026-11-27T03:00:00Z', 'end_date': '2026-12-07T02:59:59Z',
             'status': 'enabled', 'file_name': 'nuevo.csv', 'date_created': '2026-12-06T16:18:37.000-04:00'},
        ]
        bajados = []

        def api(metodo, ruta='', **kw):
            r = mock.Mock()
            if ruta == '/list':
                r.json.return_value = listado
            else:
                bajados.append(ruta)
                r.content = CSV.encode('utf-8')
            return r

        with mock.patch.object(mp, '_api', side_effect=api):
            importadas, _ = mp.sincronizar()
        self.assertEqual(bajados, ['/nuevo.csv'])
        self.assertEqual(len(importadas), 1)
        s.refresh_from_db()
        self.assertEqual(s.estado, SincronizacionMP.IMPORTADO)

    def test_pide_desde_la_medianoche(self):
        r = mock.Mock(status_code=202, content=b'{"id": 5}')
        r.json.return_value = {'id': 5}
        with mock.patch.object(mp, '_api', return_value=r) as api, mock.patch.object(mp, 'asegurar_configuracion'):
            s = mp.pedir()
        self.assertEqual(s.desde.astimezone(mp.ARG).time().isoformat(), '00:00:00')
        self.assertIn('"begin_date": "2026-10-01T03:00:00Z"', api.call_args.kwargs['data'])
