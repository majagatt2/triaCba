"""
Cronometraje: Excel para Time Control, importación del TXT de resultados y "Mis carreras".
Correr con:  LOCAL_SYNCDB=1 python manage.py test apps.inscripcion.tests_resultados
"""
from datetime import date, timedelta
from io import BytesIO, StringIO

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

    def test_corrige_posiciones_que_no_coinciden_con_los_tiempos(self):
        # Caso real (Rumipal 12/12): el TXT pone 2a en sexo y categoría a quien tiene el mejor tiempo.
        txt = """1|Duatlon Prueba
;1|DUATLON SPRINT
;SEXO|NOMBRE|CHIP|DORSAL|MODALIDAD|CATEGORIA|TIEMPO|POSICION|POS.SEX.|POS.CAT.|RITMO
Masculino|Rapido Juan|TC00001|1|DUATLON SPRINT|Varon 30/34|00:50:00.000|1|1|1|
Femenino|Otra Ana|TC00002|2|DUATLON SPRINT|Mujer 18/24|00:58:00.000|3|1|1|
Femenino|Ureta Manuela|TC00003|3|DUATLON SPRINT|Mujer 18/24|00:57:00.000|2|2|2|
Femenino|Empate Uno|TC00004|4|DUATLON SPRINT|Mujer 30/34|01:05:00.000|5|4|2|
Femenino|Empate Dos|TC00005|5|DUATLON SPRINT|Mujer 30/34|01:05:00.000|4|3|1|
Femenino|Abandono Eva|TC00006|6|DUATLON SPRINT|Mujer 30/34|DNF||||
"""
        imp = res.preparar(self.evento, txt, 'duatlon.racecheck', self.staff)
        pos = {r.nombre: (r.posicion, r.posicion_sexo, r.posicion_categoria) for r in imp.resultados.all()}
        self.assertEqual(pos['Ureta Manuela'], (2, 1, 1))
        self.assertEqual(pos['Otra Ana'], (3, 2, 2))
        self.assertEqual(pos['Rapido Juan'], (1, 1, 1))
        # con el mismo tiempo se respeta el orden del archivo
        self.assertEqual((pos['Empate Dos'], pos['Empate Uno']), ((4, 3, 1), (5, 4, 2)))
        self.assertEqual(pos['Abandono Eva'], (None, None, None))
        manuela = imp.resultados.get(nombre='Ureta Manuela')
        self.assertEqual(manuela.posiciones_archivo, {'posicion_sexo': 2, 'posicion_categoria': 2})
        self.assertEqual({r.nombre for r in res.revision(imp)['corregidas']}, {'Ureta Manuela', 'Otra Ana'})
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse('resultados_revisar', args=[imp.pk])),
                            'Posiciones corregidas según los tiempos (2)')

    def test_respeta_la_numeracion_de_toda_la_carrera(self):
        # Time Control numera general y sexo sobre toda la carrera: 3° y 21° dentro de "Participativo" está bien
        txt = """1|Crono
;1|CRONO
;SEXO|NOMBRE|CHIP|DORSAL|MODALIDAD|CATEGORIA|TIEMPO|POSICION|POS.SEX.|POS.CAT.|RITMO
Masculino|Uno Ana|TC1|1|CRONO Participativo|Varones|01:11:30.000|3|3|1|
Masculino|Dos Beto|TC2|2|CRONO Participativo|Varones|01:24:12.000|21|19|2|
Masculino|Tres Ciro|TC3|3|CRONO Participativo|Varones|01:20:00.000|22|20|3|
"""
        imp = res.preparar(self.evento, txt, 'crono.racecheck', self.staff)
        pos = {r.nombre: (r.posicion, r.posicion_sexo, r.posicion_categoria) for r in imp.resultados.all()}
        self.assertEqual(pos, {'Uno Ana': (3, 3, 1), 'Tres Ciro': (21, 19, 2), 'Dos Beto': (22, 20, 3)})

    def test_comando_recalcula_resultados_ya_cargados(self):
        imp = res.preparar(self.evento, TXT, 'prueba.racecheck', self.staff)
        juan = imp.resultados.get(persona=self.juan)
        imp.resultados.filter(pk=juan.pk).update(posicion_sexo=2)            # como venía mal en el archivo:
        imp.resultados.filter(nombre='Desconocido Fulano').update(posicion_sexo=1)   # invertidos
        out = StringIO()
        call_command('recalcular_posiciones', evento=self.evento.pk, stdout=out)
        self.assertIn('sexo 2→1', out.getvalue())
        juan.refresh_from_db()
        self.assertEqual(juan.posicion_sexo, 2)                              # sin --aplicar no guarda
        call_command('recalcular_posiciones', evento=self.evento.pk, aplicar=True, stdout=StringIO())
        juan.refresh_from_db()
        self.assertEqual((juan.posicion_sexo, juan.posiciones_archivo), (1, {'posicion_sexo': 2}))
        # la posta cuenta una vez: sus dos integrantes quedan 1° de su modalidad
        self.assertEqual({r.posicion for r in imp.resultados.filter(modalidad__startswith='POSTA')}, {1})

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

    def test_importar_time_control_online_y_planilla_con_parciales(self):
        imp = res.preparar(self.evento, _html_timecontrol_online(), 'https://tc', self.staff, proveedor='timecontrol_online')
        r = Resultado.objects.get(importacion=imp, persona=self.juan)
        self.assertEqual(r.parciales[1], ['Bike', '0:40:00'])
        laura = Resultado.objects.get(importacion=imp, persona=self.laura)
        self.assertEqual(laura.estado, 'dnf')
        self.client.force_login(self.staff)
        pag = self.client.get(reverse('carreras'), {'evento': self.evento.pk})
        self.assertContains(pag, 'DNF')
        self.assertContains(pag, 'Bike <b>0:40:00</b>', html=True)
        # planilla con DNI: vincula por DNI aunque el nombre esté incompleto
        Persona.objects.filter(pk=self.juan.pk).update(dni='20111222')
        imp = res.preparar(self.evento, _xlsx_planilla(), 'planilla.xlsx', self.staff, proveedor='planilla')
        r = Resultado.objects.get(importacion=imp, nombre='Clementi Juan')
        self.assertEqual((r.persona, r.vinculo), (self.juan, 'dni'))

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


def _html_timecontrol_online():
    import json
    datos = {
        'event': {'name': 'TRIATLÓN - PRUEBA', 'date': '2026-11-15', 'partials': [
            {'key': 'p0', 'columnName': 'Start', 'order': 0}, {'key': 'p1', 'columnName': 'Siwm + T1', 'order': 1},
            {'key': 'p2', 'columnName': 'Bike', 'order': 2}, {'key': 'p3', 'columnName': 'T2 +Run', 'order': 3}]},
        'modalities': [{'_id': 'm1', 'name': 'TRIATLON SPRINT'}],
        'categories': [{'_id': 'c1', 'name': 'Varon 45/49'}, {'_id': 'c2', 'name': 'Mujer 30/34'}],
        'registrations': [
            {'modality': 'm1', 'category': 'c1', 'participants': [{'name': 'Clementi Juan Ignacio', 'sex': 'male'}],
             'dorsal': 825, 'time': '01:14:59.027', 'partials': {'p1': '0:12:00', 'p2': '0:40:00', 'p3': '0:22:59',
                                                                 'viejo': '0:01:00'},
             'position': 1, 'posCategory': 1, 'posSex': 1, 'rowSex': 'male', 'pace': '$undefined'},
            {'modality': 'm1', 'category': 'c2', 'participants': [{'name': 'Gomez Laura', 'sex': 'female'}],
             'dorsal': 11, 'partials': {'p1': '0:15:00'}, 'raceOutcome': 'dnf', 'position': '$undefined',
             'posCategory': '$undefined', 'posSex': '$undefined', 'rowSex': 'female'}],
        'isLive': False}
    linea = '7a:' + json.dumps(['$', 'div', None, {'children': datos}]) + '\n'
    mitad = len(linea) // 2
    push = lambda t: '<script>self.__next_f.push([1,' + json.dumps(t) + '])</script>'
    return '<html>' + push('1:"$Sreact.fragment"\n') + push(linea[:mitad]) + push(linea[mitad:]) + '</html>'


def _xlsx_planilla():
    from datetime import time as dtime
    from openpyxl import Workbook
    wb = Workbook()
    h = wb.active
    h.title = 'Triatlon Sprint'
    h.append(['RESULTADOS OFICIALES'])
    h.append(['Pos General', 'Pos Categoria', 'Pos Sexo', 'Número', 'Apellido , Nombre', 'Documento', 'Sexo',
              'Categoría', None, 'SWIM', 'BIKE', 'RUN'])
    h.append([1, 1, 1, 825, 'Clementi, Juan', '20111222', 'M', 'Varon 45/49', dtime(1, 14, 59), dtime(0, 12, 1),
              dtime(0, 40), dtime(0, 22, 58)])
    h.append(['DNF', None, None, 11, 'Gomez, Laura', None, 'F', 'Mujer 30/34', None, dtime(0, 15), None, None])
    # la misma gente repetida por categoría, con su propio encabezado (como las planillas de Rumipal)
    h.append(['Gen', 'Pos. Cat', 'Pos. Sexo', 'Número', 'Apellido , Nombre'])
    h.append(['Gen', 'Pos. Cat', 'Pos. Sexo', 'Número', 'Nombre y Apellido', None, None, 'Modalidad'])
    h.append([1, 1, 1, 825, 'Clementi, Juan', '20111222', 'M', 'Varon 45/49', dtime(1, 14, 59)])
    c = wb.create_sheet('CAMPEONATO')
    c.append(['DNI', 'PARTICIPANTE', 'PUNTOS'])
    c.append(['1', 'Alguien', 10000])
    b = BytesIO()
    wb.save(b)
    return b.getvalue()


class LectoresDeResultadosTests(TestCase):

    def test_time_control_online(self):
        from apps.inscripcion.cronometraje import leer_timecontrol_online
        titulo, filas = leer_timecontrol_online(_html_timecontrol_online())
        self.assertEqual(titulo, 'TRIATLÓN - PRUEBA')
        self.assertEqual(len(filas), 2)
        juan, laura = filas
        self.assertEqual((juan['dorsal'], juan['modalidad'], juan['categoria'], juan['sexo']),
                         ('825', 'TRIATLON SPRINT', 'Varon 45/49', 'Masculino'))
        self.assertEqual(juan['parciales'], [['Siwm + T1', '0:12:00'], ['Bike', '0:40:00'], ['T2 +Run', '0:22:59']])
        self.assertEqual((juan['posicion'], juan['tiempo']), (1, timedelta(hours=1, minutes=14, seconds=59,
                                                                             microseconds=27000)))
        self.assertEqual((laura['estado'], laura['posicion'], laura['ritmo']), ('dnf', None, ''))

    def test_planilla(self):
        from apps.inscripcion.cronometraje import leer_planilla
        _, filas = leer_planilla(_xlsx_planilla())
        self.assertEqual(len(filas), 2)                          # la hoja CAMPEONATO no se lee
        juan, laura = filas
        self.assertEqual((juan['nombre'], juan['dni'], juan['dorsal'], juan['sexo'], juan['modalidad']),
                         ('Clementi Juan', '20111222', '825', 'Masculino', 'Triatlon Sprint'))
        self.assertEqual(juan['tiempo_texto'], '1:14:59')
        self.assertEqual(juan['parciales'], [['Natación', '0:12:01'], ['Bici', '0:40:00'], ['Running', '0:22:58']])
        self.assertEqual((laura['estado'], laura['posicion']), ('dnf', None))

    def test_descarga_sigue_el_acortador_hasta_google(self):
        from unittest import mock
        from apps.inscripcion import resultados_enlace as re_

        class R:
            def __init__(self, url, content=b'', text=''):
                self.url, self.content, self.text, self.status_code = url, content, text, 200

            def raise_for_status(self):
                pass

        def get(url, **kw):
            if 'acortar' in url:
                return R(url, text='<a href="https://docs.google.com/spreadsheets/d/ABC123/edit?usp=sharing">x</a>')
            if 'export?format=xlsx' in url:
                return R(url, content=b'PK\x03\x04resto')
            raise AssertionError(url)
        with mock.patch.object(re_.requests, 'get', side_effect=get):
            self.assertEqual(re_.descargar('https://acortar.link/XYZ'), ('planilla', b'PK\x03\x04resto'))
        with self.assertRaises(re_.EnlaceInvalido):
            re_.descargar('hola')


@override_settings(SECURE_SSL_REDIRECT=False, STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class ResultadosPublicoTests(TestCase):
    """La página pública: sin login, solo lo confirmado, la última carrera por defecto."""
    setUpTestData = CronometrajeTests.__dict__['setUpTestData']

    def test_publica_solo_confirmados_y_sin_datos_privados(self):
        url = reverse('resultados_publico')
        self.assertContains(self.client.get(url), 'Todavía no hay resultados publicados')
        imp = res.preparar(self.evento, TXT, 'x.txt', self.staff)
        self.assertContains(self.client.get(url), 'Todavía no hay resultados publicados')    # sin confirmar
        res.confirmar(imp)
        r = self.client.get(url)
        self.assertEqual(r.context['elegido']['pk'], self.evento.pk)
        self.assertContains(r, 'Clementi Juan Igancio')
        self.assertContains(r, 'Desconocido Fulano')            # los no vinculados también salen
        self.assertNotContains(r, self.juan.dni)
        self.assertNotContains(r, '?persona=')
        self.assertNotContains(self.client.get(url, {'q': self.juan.dni}), 'Clementi')   # no se busca por DNI
        r = self.client.get(url, {'evento': self.evento.pk, 'vista': 'categoria'})
        self.assertIn('TRIATLON SPRINT · Mujeres · Mujer 30/34', [x['titulo'] for x in r.context['secciones']])

    def test_encabezado_y_pie_del_portal(self):
        url = reverse('resultados_publico')
        r = self.client.get(url)
        self.assertContains(r, 'Ingresar')
        self.assertContains(r, 'instagram.com/triatloncordoba')
        self.assertContains(r, 'Desarrollado por')
        self.client.force_login(self.staff)
        r = self.client.get(url)
        self.assertNotContains(r, 'Ingresar')
        self.assertContains(r, reverse('carreras'))

    def test_completar_posiciones_por_categoria(self):
        from io import StringIO
        from django.core.management import call_command
        imp = res.preparar(self.evento, TXT, 'x.txt', self.staff)
        antes = {r.pk: (r.posicion, r.posicion_sexo, r.posicion_categoria) for r in imp.resultados.all()}
        imp.resultados.update(posicion_categoria=None)
        salida = StringIO()
        call_command('recalcular_posiciones', importacion=imp.pk, completar='categoria', stdout=salida)
        self.assertFalse(imp.resultados.exclude(posicion_categoria=None).exists())       # sin --aplicar no guarda
        call_command('recalcular_posiciones', importacion=imp.pk, completar='categoria', aplicar=True, stdout=salida)
        for r in imp.resultados.all():
            self.assertEqual((r.posicion, r.posicion_sexo), antes[r.pk][:2])
        self.assertTrue(imp.resultados.filter(posicion_categoria=1).exists())
