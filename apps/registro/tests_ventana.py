"""Ventana emergente, filtros de Movimientos y correccion del pago informado (23/12/2026)."""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import Group
from django.urls import reverse

from apps.inscripcion.models import InscripcionCambio
from apps.tesoreria.models import Movimiento
from apps.tesoreria.tests_nacion import NacionBase


class VentanaTest(NacionBase):
    def setUp(self):
        super().setUp()
        self.client.login(username='guada', password='x')
        self.lista = reverse('tesoreria_movimientos')
        self.insc = self.inscribir(self.ana, 195000, fecha=date(2026, 11, 1))
        self.pago = reverse('inscripcion_pago', args=[self.insc.pk])

    def cobro(self, concepto, importe):
        return Movimiento.objects.create(cuenta=self.nacion, concepto=concepto, importe=importe, fecha=date(2026, 11, 2))

    def test_al_guardar_en_la_ventana_avisa_y_deja_el_mensaje_para_la_lista(self):
        m = self.cobro('Algo', 5000)
        url = reverse('tesoreria_movimiento_borrar', args=[m.pk])
        r = self.client.post(url, {'_ventana': '1', 'volver': 'texto=al</script>go'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'V.listo()')
        self.assertNotContains(r, '</script>go')
        self.assertContains(self.client.get(self.lista), 'Movimiento borrado')

    def test_si_sigue_en_un_detalle_no_se_cierra(self):
        r = self.client.post(self.pago + '?a=aprobaciones', {'_ventana': '1', 'monto': '155.000', 'fecha': '2026-11-01'})
        self.assertContains(r, 'V.listo()')                                # sin permiso de Aprobaciones vuelve a la lista
        self.guada_aprueba()
        r = self.client.post(self.pago + '?a=aprobaciones', {'_ventana': '1', 'monto': '150.000', 'fecha': '2026-11-01'})
        self.assertRedirects(r, reverse('aprobaciones_ficha', args=[self.insc.pk]))

    def guada_aprueba(self):
        from django.contrib.auth import get_user_model
        get_user_model().objects.get(username='guada').groups.add(Group.objects.get_or_create(name='Aprobador de pagos')[0])

    def test_vuelve_con_los_filtros(self):
        m = self.cobro('Algo', 5000)
        editar = reverse('tesoreria_movimiento_editar', args=[m.pk])
        self.assertContains(self.client.get(self.lista + '?texto=alg&ejercicio=todos'), editar + '?volver=texto%3Dalg%26ejercicio%3Dtodos')
        self.assertContains(self.client.get(editar + '?volver=texto%3Dalg'), 'movimientos/?texto=alg"')
        r = self.client.post(reverse('tesoreria_movimiento_borrar', args=[m.pk]), {'volver': 'texto=alg'})
        self.assertRedirects(r, self.lista + '?texto=alg')

    def test_filtro_de_importe_y_orden(self):
        for n in (1000, -5000, 9000, -12000):
            self.cobro(f'M{n}', n)
        def ver(**k):
            return [int(m.importe) for m in self.client.get(self.lista, {'ejercicio': 'todos', 'orden': 'importe', 'texto': 'M', **k}).context['pagina']]
        self.assertEqual(ver(), [1000, -5000, 9000, -12000])
        self.assertEqual(ver(importe_min='5.000'), [-5000, 9000, -12000])
        self.assertEqual(ver(importe_max='$ 9.000'), [1000, -5000, 9000])
        self.assertEqual(ver(importe_min='5000', importe_max='9000', tipo='egresos'), [-5000])
        self.assertEqual(ver(importe_min='nada'), [1000, -5000, 9000, -12000])
        self.assertEqual(ver(orden='-importe'), [-12000, 9000, -5000, 1000])
        self.assertEqual(ver(comprobante='si'), [])

    def test_corregir_el_pago_queda_en_el_historial(self):
        self.assertContains(self.client.get(self.pago), '195.000')
        r = self.client.post(self.pago, {'monto': '155.000', 'fecha': '2026-10-30', 'motivo': 'cargó mal'})
        self.assertEqual(r.status_code, 302)
        self.insc.refresh_from_db()
        self.assertEqual((self.insc.montoAbonado, self.insc.fechaPago), (155000, date(2026, 10, 30)))
        c = InscripcionCambio.objects.get()
        self.assertEqual((c.detalle, c.usuario.username), ('Pago: $195.000 → $155.000 · Fecha de pago: 01/11/2026 → 30/10/2026 · cargó mal', 'guada'))
        self.client.post(self.pago, {'monto': '155000', 'fecha': '2026-10-30'})
        self.assertEqual(InscripcionCambio.objects.count(), 1)
        for malo in ({'monto': 'mucho', 'fecha': '2026-10-30'}, {'monto': '1', 'fecha': '2099-01-01'}, {'monto': '-5', 'fecha': '2026-10-30'}):
            self.assertEqual(self.client.post(self.pago, malo).status_code, 200)

    def test_corregir_el_pago_necesita_permiso(self):
        self.client.force_login(self.ana)
        self.assertEqual(self.client.get(self.pago).status_code, 302)
        self.client.post(self.pago, {'monto': '1', 'fecha': '2026-10-30'})
        self.insc.refresh_from_db()
        self.assertEqual(self.insc.montoAbonado, 195000)
