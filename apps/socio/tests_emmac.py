"""
Pruebas del EMMAC como registro propio (apps/socio/emmac.py): vencimiento estimado, alta desde el
carnet, historial de cambios, verificacion, prioridad sobre la fecha de emision vieja y la
migracion de datos 0027.
"""
import importlib
from datetime import date, timedelta

from django.apps import apps as django_apps
from django.test import TestCase

from apps.socio import emmac as srv
from apps.socio.models import Asociado, AsociadoTipo, Emmac, EmmacCambio, EntrenadoresKempe, EntrenamientoTurno
from apps.usuarios.models import Persona

HOY = date.today()


def persona(n, nacimiento=date(1990, 3, 15), **extra):
    return Persona.objects.create_user(
        cuil=f'2044455566{n}', username=f'em{n}', password='x', dni=f'4400000{n}', first_name=f'N{n}',
        last_name=f'A{n}', email=f'em{n}@x.com', domicilio='-', ciudad='Cba', telefono='351',
        fechaNacimiento=nacimiento, **extra)


class VencimientoSugeridoTests(TestCase):

    def test_primer_cumple_despues(self):
        nac = date(1990, 3, 15)
        self.assertEqual(srv.primer_cumple_despues(date(2026, 8, 1), nac), date(2027, 3, 15))
        self.assertEqual(srv.primer_cumple_despues(date(2026, 2, 1), nac), date(2026, 3, 15))
        self.assertEqual(srv.primer_cumple_despues(date(2026, 3, 15), nac), date(2027, 3, 15))  # el mismo dia: el siguiente

    def test_29_de_febrero(self):
        self.assertEqual(srv.primer_cumple_despues(date(2026, 7, 1), date(2000, 2, 29)), date(2027, 2, 28))

    def test_regimen_segun_emision(self):
        nac = date(1990, 3, 15)
        self.assertEqual(srv.vencimiento_sugerido(date(2026, 8, 1), nac), (date(2027, 3, 15), Emmac.FUENTE_CUMPLE))
        self.assertEqual(srv.vencimiento_sugerido(date(2026, 1, 10), nac), (date(2027, 1, 10), Emmac.FUENTE_365))
        self.assertEqual(srv.vencimiento_sugerido(date(2026, 8, 1), None), (date(2027, 8, 1), Emmac.FUENTE_365))
        self.assertEqual(srv.vencimiento_sugerido(srv.SIN_EMISION, nac), (None, None))
        self.assertEqual(srv.vencimiento_sugerido(None, nac), (None, None))


class EmmacRegistroTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.tipo = AsociadoTipo.objects.create(tipoAsociado='Activo', duracion=365)
        turno = EntrenamientoTurno.objects.create(nombre='M', cupo_turno=1, desde='07:00', hasta='08:00')
        EntrenadoresKempe.objects.create(id=12, nombre='Sin entrenador', turno=turno, habilitado=True)
        cls.staff = Persona.objects.create_user(
            cuil='20999888771', username='staff', password='x', dni='1', first_name='S', last_name='Staff',
            email='s@x.com', domicilio='-', ciudad='Cba', telefono='1', fechaNacimiento=date(1980, 1, 1), is_staff=True)

    def carnet(self, p, emision, usuario=None, **extra):
        a = Asociado(persona=p, tipoAsociado=self.tipo, obra_social='OSDE', estado=True,
                     fecha_emision_emmac=emision, inicio=HOY, **extra)
        a._usuario_emmac = usuario or p
        a.save()
        return a

    def test_alta_desde_carnet_crea_registro_estimado(self):
        p = persona(1)
        a = self.carnet(p, date(2026, 8, 1), numero_emmac='123')
        e = Emmac.objects.get(persona=p)
        self.assertEqual((e.vencimiento, e.fuente_vencimiento), (date(2027, 3, 15), Emmac.FUENTE_CUMPLE))
        self.assertEqual((e.origen, e.asociado, e.numero, e.creado_por), (Emmac.ORIGEN_ATLETA, a, '123', p))
        self.assertTrue(e.vencimiento_estimado)
        self.assertFalse(e.tiene_comprobante)          # el FALTA_EMMAC.png por defecto no cuenta
        self.assertEqual(e.cambios.get().campo, 'alta')
        self.assertEqual(a.get_vencimiento_emmac, date(2027, 3, 15))

    def test_sin_emision_no_crea(self):
        p = persona(2)
        self.carnet(p, None)
        self.carnet(p, srv.SIN_EMISION)
        self.assertFalse(Emmac.objects.filter(persona=p).exists())

    def test_renovar_con_la_misma_emision_no_duplica(self):
        p = persona(3)
        self.carnet(p, date(2026, 8, 1))
        self.carnet(p, date(2026, 8, 1))
        self.assertEqual(Emmac.objects.filter(persona=p).count(), 1)

    def test_editar_emision_del_carnet_actualiza_el_estimado(self):
        p = persona(4)
        a = self.carnet(p, date(2026, 8, 1))
        a.fecha_emision_emmac = date(2026, 9, 1)
        a._usuario_emmac = self.staff
        a.save()
        e = Emmac.objects.get(persona=p)
        self.assertEqual((e.fecha_emision, e.vencimiento), (date(2026, 9, 1), date(2027, 3, 15)))
        self.assertTrue(e.cambios.filter(campo='fecha_emision', usuario=self.staff).exists())

    def test_editar_emision_no_pisa_un_vencimiento_corregido(self):
        p = persona(5)
        a = self.carnet(p, date(2026, 8, 1))
        e = Emmac.objects.get(persona=p)
        srv.actualizar(e, usuario=self.staff, motivo='Del QR', vencimiento=date(2027, 3, 20),
                       fuente_vencimiento=Emmac.FUENTE_QR)
        a.fecha_emision_emmac = date(2026, 8, 2)
        a.save()
        e.refresh_from_db()
        self.assertEqual((e.fecha_emision, e.vencimiento, e.fuente_vencimiento),
                         (date(2026, 8, 2), date(2027, 3, 20), Emmac.FUENTE_QR))

    def test_actualizar_deja_historial_y_marca_manual(self):
        p = persona(6)
        e = srv.registrar(p, date(2027, 1, 1), usuario=self.staff, fuente=Emmac.FUENTE_365)
        cambios = srv.actualizar(e, usuario=self.staff, motivo='Formulario de Alejandro', vencimiento=date(2027, 2, 1))
        e.refresh_from_db()
        self.assertEqual((e.vencimiento, e.fuente_vencimiento, e.modificado_por),
                         (date(2027, 2, 1), Emmac.FUENTE_MANUAL, self.staff))
        self.assertEqual({c.campo for c in cambios}, {'vencimiento', 'fuente_vencimiento'})
        c = e.cambios.get(campo='vencimiento')
        self.assertEqual((c.antes, c.despues, c.motivo, c.usuario), ('01/01/2027', '01/02/2027', 'Formulario de Alejandro', self.staff))
        self.assertEqual(srv.actualizar(e, usuario=self.staff, vencimiento=date(2027, 2, 1)), [])   # sin cambios
        with self.assertRaises(ValueError):
            srv.actualizar(e, persona=p)

    def test_verificar(self):
        e = srv.registrar(persona(7), date(2027, 1, 1))
        srv.verificar(e, self.staff)
        e.refresh_from_db()
        self.assertTrue(e.verificado)
        self.assertEqual(e.verificado_por, self.staff)
        self.assertIsNotNone(e.verificado_en)

    def test_el_registro_manda_sobre_la_emision_vieja(self):
        p = persona(8)
        a = self.carnet(p, srv.SIN_EMISION)            # carnet con "EMMAC no presentado"
        self.assertTrue(a.get_emmac_no_presentado)
        self.assertFalse(a.get_sit_emmac)
        srv.registrar(p, HOY + timedelta(days=30), usuario=self.staff, origen=Emmac.ORIGEN_FORMULARIO,
                      fuente=Emmac.FUENTE_FORMULARIO, detalle_origen='Formulario Asociación 12/2026')
        a = Asociado.objects.get(pk=a.pk)
        self.assertFalse(a.get_emmac_no_presentado)
        self.assertTrue(a.get_sit_emmac)
        self.assertEqual(a.get_vencimiento_emmac, HOY + timedelta(days=30))

    def test_el_vigente_es_el_ultimo_registrado(self):
        p = persona(9)
        srv.registrar(p, HOY + timedelta(days=200))
        ultimo = srv.registrar(p, HOY - timedelta(days=1))      # el nuevo puede vencer antes (cumpleanios)
        self.assertEqual(srv.emmac_actual(p), ultimo)

    def test_prefetch_evita_consultas(self):
        for n in range(3):
            p = persona(n + 10)
            self.carnet(p, date(2026, 8, 1))
        qs = srv.con_emmac(Asociado.objects.select_related('persona'))
        with self.assertNumQueries(2):
            vencimientos = [a.get_vencimiento_emmac for a in qs]
        self.assertEqual(vencimientos, [date(2027, 3, 15)] * 3)

    def test_migracion_de_carnets(self):
        p = persona(20)
        a1 = Asociado.objects.create(persona=p, tipoAsociado=self.tipo, obra_social='-', fecha_emision_emmac=None)
        Asociado.objects.filter(pk=a1.pk).update(fecha_emision_emmac=date(2025, 5, 10), numero_emmac='77')
        a2 = Asociado.objects.create(persona=p, tipoAsociado=self.tipo, obra_social='-', fecha_emision_emmac=None)
        Asociado.objects.filter(pk=a2.pk).update(fecha_emision_emmac=date(2025, 5, 10))   # renovacion, misma emision
        a3 = Asociado.objects.create(persona=persona(21), tipoAsociado=self.tipo, obra_social='-', fecha_emision_emmac=None)
        Asociado.objects.filter(pk=a3.pk).update(fecha_emision_emmac=srv.SIN_EMISION)
        self.assertEqual(Emmac.objects.count(), 0)

        mig = importlib.import_module('apps.socio.migrations.0027_emmac_migrar_carnets')
        mig.migrar(django_apps, None)

        e = Emmac.objects.get()
        self.assertEqual((e.persona, e.asociado, e.fecha_emision, e.vencimiento, e.fuente_vencimiento, e.origen, e.numero),
                         (p, a1, date(2025, 5, 10), date(2026, 5, 10), Emmac.FUENTE_365, Emmac.ORIGEN_MIGRACION, '77'))
        self.assertEqual(EmmacCambio.objects.get().motivo, 'Migrado del carnet')
        mig.deshacer(django_apps, None)
        self.assertEqual(Emmac.objects.count(), 0)
