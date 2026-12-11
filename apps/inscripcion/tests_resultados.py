"""
Cronometraje: Excel para Time Control, importación del TXT de resultados y "Mis carreras".
Correr con:  LOCAL_SYNCDB=1 python manage.py test apps.inscripcion.tests_resultados
"""
from datetime import date, timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.inscripcion import resultados as res
from apps.inscripcion.cronometraje import leer_racecheck
from apps.inscripcion.models import Eventos, ImportacionResultados, Inscripcion, Resultado
from apps.usuarios.models import Persona

TXT = """1|Triatlon Prueba 14 Nov
;1|TRIATLON SPRINT
;SEXO|NOMBRE|CHIP|DORSAL|MODALIDAD|CATEGORIA|TIEMPO|POSICION|POS.SEX.|POS.CAT.|RITMO
Masculino|Clementi Juan Igancio|TC00290|825|TRIATLON SPRINT|Varon 45/49|01:14:59.027|1|1|1|02:58 min/Km
Femenino|Gomez Laura|TC00099|999|TRIATLON SPRINT|Mujer 30/34|01:20:00.000|2|1|1|03:10 min/Km
Masculino|Desconocido Fulano|TC00500|500|TRIATLON SPRINT|Varon 30/34|01:30:00.000|3|2|1|03:30 min/Km

;2|POSTA DE 2 O 3 PERSONAS
;SEXO|NOMBRE|CHIP|DORSAL|MODALIDAD|CATEGORIA|TIEMPO|POSICION|POS.SEX.|POS.CAT.|RITMO
Femenino|Vargas Sol / Diaz Pedro|TC01008|26|POSTA DE 2 O 3 PERSONAS|Posta de 2 integrantes|01:21:14.597|1|1|1|03:13 min/Km
"""


@override_settings(SECURE_SSL_REDIRECT=False, TIME_CONTROL_CLAVE='secreta',
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class CronometrajeTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        call_command('datos_prueba', verbosity=0)
        cls.evento = Eventos.objects.get(nombreEvento='EVENTO DE PRUEBA')
        cls.evento.fechaEvento = date.today() - timedelta(days=3)
        cls.evento.save()
        n = [0]

        def persona(ape, nom, sexo='M'):
            n[0] += 1
            return Persona.objects.create_user(
                cuil=f'2077766{n[0]:04d}', username=f'u{n[0]}', password='x', dni=f'3000{n[0]:04d}', domicilio='-',
                ciudad='CORDOBA', telefono='-', fechaNacimiento=date(1980, 1, n[0]), first_name=nom, last_name=ape,
                sexo=sexo)

        def insc(p, **kw):
            datos = dict(persona=p, eventoRelacionado=cls.evento, modalidad='TRIATLON SPRINT', distancia='Sprint',
                         categoria='Varon 45/49', formaPago='1', montoDebeAbonar=1, fechaPago=date.today(),
                         obra_social='-', confirm_pago=True, acreditacion=True)
            datos.update(kw)
            return Inscripcion.objects.create(**datos)

        cls.juan = persona('CLEMENTI', 'JUAN IGNACIO')
        cls.laura = persona('Gómez', 'Laura', 'F')
        cls.sol = persona('Vargas', 'Sol', 'F')
        cls.pedro = persona('Diaz', 'Pedro')
        cls.nocorrio = persona('Perez', 'Ana', 'F')
        cls.i_juan = insc(cls.juan, numero=825, numero_chip=290, grupo='2627-TLT')
        cls.i_laura = insc(cls.laura, numero=11, numero_chip=11, categoria='Mujer 30/34')   # cambió de dorsal
        posta = dict(modalidad='POSTA DE 2 O 3 PERSONAS', categoria='Posta de 2 integrantes', numero=26,
                     numero_chip=1008, nombreEquipoPosta='Sol y Pedro')
        cls.i_sol = insc(cls.sol, **posta)
        cls.i_pedro = insc(cls.pedro, **posta)
        cls.i_nocorrio = insc(cls.nocorrio, numero=40, numero_chip=40, acreditacion=False)
        cls.staff = Persona.objects.create_superuser(
            cuil='20111111112', username='jefe', password='x', email='j@x.com', dni='9', domicilio='-', ciudad='-',
            telefono='-', fechaNacimiento=date(1970, 1, 1))

    # ------------------------------------------------------------- exportación
    def _excel(self, **params):
        return self.client.get(reverse('exportar_timecontrol', args=[self.evento.pk]), params)

    def test_excel_solo_acreditados_con_formato_de_time_control(self):
        from openpyxl import load_workbook
        r = self._excel(clave='secreta')
        self.assertEqual(r.status_code, 200)
        hoja = load_workbook(BytesIO(r.content)).active
        filas = list(hoja.iter_rows(values_only=True))
        self.assertEqual(filas[0][:6], ('dorsal', 'chip', 'nombre', 'sexo', 'modalidad', 'categoria'))
        nombres = [f[2] for f in filas[1:]]
        self.assertNotIn('Perez Ana', nombres)                       # no está acreditada
        self.assertIn('Vargas Sol / Diaz Pedro', nombres)            # la posta en una sola fila
        juan = next(f for f in filas if f[2] == 'Clementi Juan Ignacio')
        self.assertEqual(juan[:4], (825, 'TC00290', 'Clementi Juan Ignacio', 'Masculino'))
        self.assertEqual(juan[8], '2627-TLT')
        posta = next(f for f in filas if f[2] == 'Vargas Sol / Diaz Pedro')
        self.assertEqual((posta[0], posta[8]), (26, 'Sol y Pedro'))

    def test_excel_y_lista_de_andres_piden_clave(self):
        self.assertEqual(self._excel().status_code, 404)
        self.assertEqual(self._excel(clave='otra').status_code, 404)
        self.assertEqual(self.client.get(reverse('lista_inscriptos_publico')).status_code, 404)
        self.assertEqual(self.client.get(reverse('lista_inscriptos_publico'), {'clave': 'secreta'}).status_code, 200)
        self.client.force_login(self.staff)
        self.assertEqual(self._excel().status_code, 200)

    @override_settings(TIME_CONTROL_CLAVE='')
    def test_sin_clave_configurada_solo_staff(self):
        self.assertEqual(self._excel(clave='').status_code, 404)

    # ------------------------------------------------------------- importación
    def test_lee_el_txt(self):
        titulo, filas = leer_racecheck(TXT)
        self.assertEqual((titulo, len(filas)), ('Triatlon Prueba 14 Nov', 4))
        self.assertEqual(filas[0]['tiempo'], timedelta(hours=1, minutes=14, seconds=59, microseconds=27000))
        self.assertEqual((filas[0]['posicion'], filas[0]['posicion_categoria']), (1, 1))

    def test_vincula_por_nombre_y_guarda_lo_que_informa_time_control(self):
        imp = res.preparar(self.evento, TXT, 'prueba.racecheck', self.staff)
        r_juan = Resultado.objects.get(importacion=imp, persona=self.juan)       # "Igancio": error de tipeo
        self.assertEqual(r_juan.vinculo, 'nombre_dorsal')
        r_laura = Resultado.objects.get(importacion=imp, persona=self.laura)     # el nombre manda aunque cambió el dorsal
        self.assertEqual((r_laura.vinculo, r_laura.dorsal, r_laura.chip), ('nombre', '999', 'TC00099'))
        posta = Resultado.objects.filter(importacion=imp, modalidad__startswith='POSTA')
        self.assertEqual({r.persona for r in posta}, {self.sol, self.pedro})    # un resultado por integrante
        self.assertTrue(Resultado.objects.filter(importacion=imp, nombre='Desconocido Fulano', persona=None).exists())
        imp.refresh_from_db()
        self.assertEqual((imp.filas, imp.vinculados, imp.confirmada), (4, 4, False))
        rev = res.revision(imp)
        self.assertEqual(len(rev['sin_vincular']), 1)
        self.assertEqual([i for _, i in rev['cambios']], [self.i_laura])
        self.assertEqual(list(rev['no_corrieron']), [self.i_nocorrio])

    def test_pantallas_de_staff_y_mis_carreras(self):
        self.client.force_login(self.staff)
        r = self.client.post(reverse('resultados_evento', args=[self.evento.pk]),
                             {'archivo': SimpleUploadedFile('almafuerte.racecheck', TXT.encode('utf-8'))})
        imp = ImportacionResultados.objects.get()
        self.assertRedirects(r, reverse('resultados_revisar', args=[imp.pk]), fetch_redirect_response=False)
        r = self.client.get(reverse('resultados_revisar', args=[imp.pk]))
        self.assertContains(r, 'Desconocido Fulano')
        # antes de confirmar, el atleta no ve nada
        self.client.force_login(self.juan)
        self.assertNotContains(self.client.get(reverse('mis_carreras')), '01:14:59')
        self.client.force_login(self.staff)
        self.client.post(reverse('resultados_revisar', args=[imp.pk]), {'confirmar': '1'})
        self.client.force_login(self.juan)
        r = self.client.get(reverse('mis_carreras'))
        self.assertContains(r, '01:14:59.027')
        self.assertContains(r, 'de 3')                         # 1° de 3 en la modalidad
        # una segunda importación confirmada reemplaza a la primera
        self.client.force_login(self.staff)
        self.client.post(reverse('resultados_evento', args=[self.evento.pk]),
                         {'archivo': SimpleUploadedFile('v2.txt', TXT.encode('utf-8'))})
        nueva = ImportacionResultados.objects.get(confirmada=False)
        self.client.post(reverse('resultados_revisar', args=[nueva.pk]), {'confirmar': '1'})
        self.assertEqual(ImportacionResultados.objects.count(), 1)

    def test_atleta_no_entra_a_las_pantallas_de_staff(self):
        self.client.force_login(self.juan)
        self.assertEqual(self.client.get(reverse('resultados_evento', args=[self.evento.pk])).status_code, 404)

    def test_carreras_del_staff_y_vista_previa_del_atleta(self):
        imp = res.preparar(self.evento, TXT, 'prueba.racecheck', self.staff)
        self.client.force_login(self.staff)
        r = self.client.get(reverse('carreras'))
        self.assertContains(r, 'Clementi Juan Igancio')
        self.assertContains(r, 'sin confirmar')
        self.assertContains(r, f'?persona={self.juan.pk}')
        self.assertContains(self.client.get(reverse('carreras'), {'evento': self.evento.pk, 'q': '999'}), 'Gomez Laura')
        # vista previa: el staff ve la pantalla del atleta aunque no esté confirmada
        r = self.client.get(reverse('mis_carreras'), {'persona': self.juan.pk})
        self.assertContains(r, 'Vista previa')
        self.assertContains(r, '01:14:59.027')
        # un atleta no puede espiar a otro con ?persona
        self.client.force_login(self.laura)
        self.assertNotContains(self.client.get(reverse('mis_carreras'), {'persona': self.juan.pk}), 'Vista previa')
        self.assertEqual(self.client.get(reverse('carreras')).status_code, 404)

    def test_un_txt_para_dos_eventos_del_mismo_dia(self):
        # la posta está inscripta en otro evento de la misma fecha: el mismo TXT la vincula igual
        otro = Eventos.objects.get(pk=self.evento.pk)
        otro.pk, otro.nombreEvento = None, 'MTB Y POSTAS'
        otro.save()
        Inscripcion.objects.filter(pk__in=[self.i_sol.pk, self.i_pedro.pk]).update(eventoRelacionado=otro)
        imp = res.preparar(self.evento, TXT, 'unico.racecheck', self.staff)
        posta = Resultado.objects.filter(importacion=imp, modalidad__startswith='POSTA')
        self.assertEqual({(r.persona, r.evento) for r in posta}, {(self.sol, otro), (self.pedro, otro)})
        self.assertEqual(Resultado.objects.get(importacion=imp, persona=self.juan).evento, self.evento)
        # subirlo desde el otro evento reemplaza el borrador, no lo duplica
        imp2 = res.preparar(otro, TXT, 'unico.racecheck', self.staff)
        self.assertEqual(ImportacionResultados.objects.count(), 1)
        res.confirmar(imp2)
        self.client.force_login(self.staff)
        r = self.client.get(reverse('resultados_evento', args=[self.evento.pk]))
        self.assertContains(r, 'una sola vez')
        self.client.force_login(self.sol)
        self.assertContains(self.client.get(reverse('mis_carreras')), 'MTB Y POSTAS')

    def test_un_archivo_por_evento_se_suman_y_uno_nuevo_reemplaza_solo_sus_modalidades(self):
        otro = Eventos.objects.get(pk=self.evento.pk)
        otro.pk, otro.nombreEvento = None, 'MTB Y POSTAS'
        otro.save()
        Inscripcion.objects.filter(pk__in=[self.i_sol.pk, self.i_pedro.pk]).update(eventoRelacionado=otro)
        sprint, posta = TXT.split('\n\n')
        posta = '1|Triatlon Prueba 14 Nov\n' + posta
        a = res.preparar(self.evento, sprint, 'sprint.racecheck', self.staff)
        b = res.preparar(otro, posta, 'posta.racecheck', self.staff)        # no borra el borrador del sprint
        self.assertEqual(ImportacionResultados.objects.count(), 2)
        self.assertNotIn(self.i_sol, list(res.revision(a)['no_corrieron']))  # la posta no es "no corrió" del sprint
        res.confirmar(a)
        res.confirmar(b)
        self.assertEqual(Resultado.objects.filter(importacion__confirmada=True).count(), 5)
        # el sprint corregido reemplaza solo al sprint; la posta sigue
        c = res.preparar(self.evento, sprint.replace('01:14:59.027', '01:14:58.000'), 'sprint2.racecheck', self.staff)
        res.confirmar(c)
        self.assertFalse(ImportacionResultados.objects.filter(pk=a.pk).exists())
        self.assertEqual(Resultado.objects.get(persona=self.juan).tiempo_texto, '01:14:58.000')
        self.assertEqual(Resultado.objects.filter(importacion=b).count(), 2)
        self.client.force_login(self.staff)
        r = self.client.get(reverse('resultados_evento', args=[otro.pk]))
        self.assertContains(r, 'sprint2.racecheck')
        self.assertContains(r, 'posta.racecheck')

    def test_reloj_de_resultados_solo_desde_el_dia_del_evento(self):
        self.client.force_login(self.staff)
        url = reverse('resultados_evento', args=[self.evento.pk])
        self.assertContains(self.client.get(reverse('lista_eventos')), url)          # ya se corrió
        Eventos.objects.filter(pk=self.evento.pk).update(fechaEvento=date.today() + timedelta(days=2))
        self.assertNotContains(self.client.get(reverse('lista_eventos')), url)       # próximo

    def test_carreras_separa_eventos_y_ordena_general_y_por_categoria(self):
        otro = Eventos.objects.get(pk=self.evento.pk)
        otro.pk, otro.nombreEvento = None, 'DUATLON'
        otro.save()
        Inscripcion.objects.filter(pk__in=[self.i_sol.pk, self.i_pedro.pk]).update(eventoRelacionado=otro)
        txt = TXT.replace('Masculino|Desconocido Fulano|TC00500|500|TRIATLON SPRINT|Varon 30/34|01:30:00.000|3|2|1|',
                          'Masculino|Desconocido Fulano|TC00500|500|TRIATLON SPRINT|Varon 30/34|01:30:00.000|3|2|1|\n'
                          'Femenino|Zeta Ana|TC00501|501|TRIATLON SPRINT|Mujer 30/34|01:25:00.000|4|2|2|')
        res.preparar(self.evento, txt, 'todo.racecheck', self.staff)
        # el no vinculado queda en el evento de su modalidad
        self.assertEqual(Resultado.objects.get(nombre='Desconocido Fulano').evento, self.evento)
        self.client.force_login(self.staff)
        r = self.client.get(reverse('carreras'))
        self.assertEqual([e['nombre'] for e in r.context['eventos']], ['DUATLON', 'EVENTO DE PRUEBA'])
        r = self.client.get(reverse('carreras'), {'evento': self.evento.pk})
        self.assertContains(r, 'Pos. Gral.')
        orden = [(s['titulo'], [f.nombre for f in s['filas']]) for s in r.context['secciones']]
        self.assertEqual(orden, [
            ('TRIATLON SPRINT · Mujeres', ['Gomez Laura', 'Zeta Ana']),
            ('TRIATLON SPRINT · Varones', ['Clementi Juan Igancio', 'Desconocido Fulano'])])
        self.assertEqual(r.context['secciones'][0]['filas'][0].sexo_letra, 'F')
        r = self.client.get(reverse('carreras'), {'evento': self.evento.pk, 'vista': 'categoria'})
        self.assertEqual([s['titulo'] for s in r.context['secciones']], [
            'TRIATLON SPRINT · Mujeres · Mujer 30/34', 'TRIATLON SPRINT · Varones · Varon 30/34',
            'TRIATLON SPRINT · Varones · Varon 45/49'])
        r = self.client.get(reverse('carreras'), {'evento': otro.pk})
        self.assertEqual([f.nombre for s in r.context['secciones'] for f in s['filas']], ['Vargas Sol / Diaz Pedro'] * 2)
