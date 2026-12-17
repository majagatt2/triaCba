"""Pruebas de manage.py corregir_persona: DNI, cambio de CUIL con todas las relaciones y cuenta vacia."""
from datetime import date
from io import StringIO

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase

from apps.socio import emmac as srv
from apps.socio.models import Asociado, AsociadoPagos, AsociadoTipo, Emmac, EntrenadoresKempe, EntrenamientoTurno
from apps.usuarios.models import Persona


def persona(cuil, usuario, dni):
    return Persona.objects.create_user(
        cuil=cuil, username=usuario, password='x', dni=dni, first_name='Nahuel', last_name='Sayavedra',
        email=f'{usuario}@x.com', domicilio='-', ciudad='Cba', telefono='1', fechaNacimiento=date(2004, 6, 18))


class CorregirPersonaTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.tipo = AsociadoTipo.objects.create(tipoAsociado='Activo', duracion=365)
        turno = EntrenamientoTurno.objects.create(nombre='M', cupo_turno=1, desde='07:00', hasta='08:00')
        EntrenadoresKempe.objects.create(id=12, nombre='Sin entrenador', turno=turno, habilitado=True)

    def correr(self, *args):
        out = StringIO()
        call_command('corregir_persona', *args, stdout=out)
        return out.getvalue()

    def test_solo_dni(self):
        p = persona('20454692056', 'vitto', '46036676')
        salida = self.correr('--cuil', p.cuil, '--dni', '45469205')
        self.assertIn('PRUEBA', salida)
        p.refresh_from_db()
        self.assertEqual(p.dni, '46036676')
        self.correr('--cuil', p.cuil, '--dni', '45469205', '--aplicar')
        p.refresh_from_db()
        self.assertEqual(p.dni, '45469205')

    def test_cambia_cuil_y_borra_la_cuenta_vacia(self):
        mala = persona('20456970809', 'Nano', '45697080')
        vacia = persona('20456970800', 'Nano_', '45697080')
        a = Asociado(persona=mala, tipoAsociado=self.tipo, obra_social='-', fecha_emision_emmac=date(2026, 8, 1))
        a._usuario_emmac = mala
        a.save()
        pago = AsociadoPagos.objects.create(personaAsociada=mala, montoAbonado=1, fechaPago=date(2026, 1, 1))
        grupo = Group.objects.create(name='Atletas')
        mala.groups.add(grupo)

        with self.assertRaises(CommandError):                          # sin --borrar-vacia no avanza
            self.correr('--cuil', mala.cuil, '--cuil-nuevo', vacia.cuil, '--aplicar')
        salida = self.correr('--cuil', mala.cuil, '--cuil-nuevo', vacia.cuil, '--borrar-vacia', '--aplicar')
        self.assertIn('Listo', salida)
        connection.check_constraints()                                 # ninguna referencia quedo colgada

        self.assertFalse(Persona.objects.filter(pk='20456970809').exists())
        p = Persona.objects.get(pk='20456970800')
        self.assertEqual(p.username, 'Nano')                          # queda la cuenta que usaba
        self.assertTrue(p.check_password('x'))
        self.assertEqual(Asociado.objects.get(pk=a.pk).persona_id, '20456970800')
        self.assertEqual(Emmac.objects.get().persona_id, '20456970800')
        self.assertEqual(Emmac.objects.get().creado_por_id, '20456970800')
        self.assertEqual(list(p.groups.all()), [grupo])
        self.assertEqual(AsociadoPagos.objects.get(pk=pago.pk).personaAsociada_id, '20456970800')
        self.assertEqual(srv.emmac_actual(p).fecha_emision, date(2026, 8, 1))

    def test_no_borra_una_cuenta_con_datos(self):
        a = persona('20456970809', 'Nano', '45697080')
        b = persona('20456970800', 'Nano_', '45697080')
        Asociado.objects.create(persona=b, tipoAsociado=self.tipo, obra_social='-')
        with self.assertRaises(CommandError):
            self.correr('--cuil', a.cuil, '--cuil-nuevo', b.cuil, '--borrar-vacia', '--aplicar')
        self.assertTrue(Persona.objects.filter(pk=a.pk).exists())

    def test_cuil_invalido(self):
        p = persona('20456970809', 'Nano', '45697080')
        with self.assertRaises(CommandError):
            self.correr('--cuil', p.cuil, '--cuil-nuevo', '20456970801')
