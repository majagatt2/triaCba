"""Menu de Administracion por roles, Para terceros, Configuracion y filtro de Personas (26/12/2026)."""
import re

from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import get_resolver, reverse

from apps.registro.menu import BLOQUES
from apps.registro.models import Modulo
from apps.tesoreria.tests import usuario

NUEVE = ['Hoy', 'Aprobaciones', 'Eventos', 'Personas', 'Tesorería', 'Comunicación', 'Estadísticas', 'Para terceros', 'Configuración']


@override_settings(SECURE_SSL_REDIRECT=False, STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class MenuTests(TestCase):
    def persona(self, nombre, *grupos, **extra):
        p = usuario(nombre, **extra)
        p.groups.add(*[Group.objects.get_or_create(name=g)[0] for g in grupos])
        return p

    def setUp(self):
        self.ale = self.persona('ale', 'Admin', 'Aprobador', is_staff=True)

    def abrir(self, quien, url='hoy', *args, **params):
        self.client.force_login(quien)
        return self.client.get(reverse(url, args=args), params)

    def menu(self, r):
        lateral = r.content.decode().split('id="sidebar-nav"')[1].split('</aside>')[0]
        return re.findall(r'<a class="nav-link[^>]*>\s*<i[^>]*></i><span>([^<]*)</span>', lateral)

    def activas(self, r):
        lateral = r.content.decode().split('id="sidebar-nav"')[1].split('</aside>')[0]
        return re.findall(r'aria-current="page"><i[^>]*></i><span>([^<]*)</span>', lateral)

    def test_admin_ve_las_nueve(self):
        self.assertEqual(self.menu(self.abrir(self.ale)), NUEVE + ['Volver a mi cuenta'])

    def test_guada_con_y_sin_grupo_admin(self):
        guada = self.persona('guada', 'Aprobador de pagos', 'Tesorería', is_staff=True)
        self.assertEqual(self.menu(self.abrir(guada)), ['Hoy', 'Aprobaciones', 'Tesorería', 'Volver a mi cuenta'])
        guada.groups.add(Group.objects.get(name='Admin'))
        r = self.abrir(type(guada).objects.get(pk=guada.pk), 'desk_email')
        self.assertEqual(self.menu(r), NUEVE + ['Volver a mi cuenta'])
        self.assertNotContains(r, reverse('emails_automaticos'))          # muestra motivos de rechazo: no los ve

    def test_inscripciones_y_profes(self):
        ines = self.persona('ines', 'Inscripciones')
        r = self.abrir(ines, 'lista_eventos')
        self.assertEqual(self.menu(r), ['Hoy', 'Eventos', 'Volver a mi cuenta'])
        self.assertNotContains(r, 'sec-tabs')
        r = self.abrir(self.persona('mpolo'), 'lista_escuela')           # la ven aunque este apagada
        self.assertEqual(self.menu(r), ['Hoy', 'Escuela', 'Volver a mi cuenta'])
        self.assertContains(r, reverse('estad_escuela'))

    def test_quien_acredita_ve_solo_acreditacion(self):
        vol = self.persona('vol', 'Acreditador')
        menu = self.menu(self.abrir(vol, 'acreditacion'))
        self.assertIn('Acreditación', menu)
        for nombre in NUEVE:
            self.assertNotIn(nombre, menu)
        self.assertNotIn('Administración', menu)
        for url in ('para_terceros', 'configuracion'):
            self.assertEqual(self.abrir(vol, url).status_code, 302)

    def test_menu_del_atleta(self):
        menu = self.menu(self.abrir(self.ale, 'ayuda'))
        self.assertEqual(menu[0], 'Inicio')
        self.assertEqual(menu.count('Inicio'), 1)
        self.assertIn('Administración', menu)
        self.assertNotIn('Tesorería', menu)
        guada = self.persona('guada', 'Aprobador de pagos', 'Tesorería', is_staff=True)
        menu = self.menu(self.abrir(guada, 'ayuda'))
        for nombre in ('Administración', 'Aprobaciones', 'Acreditación', 'Tesorería'):
            self.assertIn(nombre, menu)                                   # sin el grupo Admin quedan los accesos directos

    def test_cada_pantalla_marca_su_entrada(self):
        for url, entrada in (('hoy', 'Hoy'), ('index2', 'Hoy'), ('emmac_a_verificar', 'Aprobaciones'), ('carreras', 'Eventos'),
                             ('acreditacion', 'Eventos'), ('lista_entrenadores', 'Personas'), ('lista_pagos_socios', 'Personas'),
                             ('tesoreria_conciliar', 'Tesorería'), ('emails_automaticos', 'Comunicación'), ('resumen', 'Estadísticas'),
                             ('lista_kempes', 'Para terceros'), ('configuracion', 'Configuración')):
            self.assertEqual(self.activas(self.abrir(self.ale, url)), [entrada], url)
        r = self.abrir(self.ale, 'lista_inscriptos_admin', 1)
        self.assertEqual(self.activas(r), ['Eventos'])

    def test_los_nombres_de_pagina_existen(self):
        existen = {k for k in get_resolver().reverse_dict if isinstance(k, str)}
        for _, entradas in BLOQUES:
            for e in entradas:
                self.assertEqual(e.todas - existen, set(), e.titulo)

    def test_pestanias(self):
        r = self.abrir(self.ale, 'asociados_a_vencer')
        for url in ('lista_asociados', 'lista_personas', 'lista_pagos_socios', 'lista_asociados_asamblea', 'lista_entrenadores'):
            self.assertContains(r, f'href="{reverse(url)}"')
        self.assertContains(r, 'class="activa" aria-current="page">Asociados<')
        self.assertContains(r, 'lista-filtro activo" aria-current="page">A vencer<')
        self.assertNotContains(self.abrir(self.ale, 'hoy'), 'sec-tabs')

    def test_escuela_se_activa_y_se_apaga(self):
        url = reverse('modulo_cambiar', args=['escuela'])
        self.assertContains(self.abrir(self.ale, 'lista_escuela'), 'aria-label="Escuela"')     # apagada: se consulta igual
        self.assertRedirects(self.client.post(url, {'activo': '1'}), reverse('configuracion'))
        self.assertIn('Escuela', self.menu(self.abrir(self.ale)))
        self.assertEqual(Modulo.objects.get().modificado_por, self.ale)
        self.client.post(url, {'activo': '0'})
        self.assertNotIn('Escuela', self.menu(self.abrir(self.ale)))
        self.assertEqual(self.client.post(reverse('modulo_cambiar', args=['otro'])).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.force_login(self.persona('staff2', is_staff=True))
        self.client.post(url, {'activo': '1'})
        self.assertFalse(Modulo.esta_activo('escuela'))

    @override_settings(TERCEROS_CLAVE='abc 123', TIME_CONTROL_CLAVE='')
    def test_para_terceros(self):
        r = self.abrir(self.ale, 'para_terceros')
        self.assertContains(r, f'data-copiar="http://testserver{reverse("seguro_asociados")}?clave=abc+123"')
        self.assertContains(r, f'data-copiar="http://testserver{reverse("lista_kempes")}"')
        self.assertContains(r, 'Falta cargar TIME_CONTROL_CLAVE')
        self.assertNotContains(r, f'data-copiar="http://testserver{reverse("anexo_agencia")}')
        self.assertIn('no-store', r['Cache-Control'])
        self.client.logout()
        copiado = reverse('seguro_asociados') + '?clave=abc+123'
        self.assertEqual(self.client.get(copiado).status_code, 200)       # el enlace copiado abre sin usuario

    def test_configuracion_segun_permisos(self):
        r = self.abrir(self.ale, 'configuracion')
        self.assertNotContains(r, reverse('admin:auth_group_changelist'))
        jefe = self.persona('jefe', 'Admin', is_staff=True, is_superuser=True)
        r = self.abrir(jefe, 'configuracion')
        for nombre in ('auth_group', 'socio_asociadocosto', 'inscripcion_eventocosto', 'escuela_escuelacosto'):
            self.assertRegex(r.content.decode(), f'href="{reverse(f"admin:{nombre}_changelist")}" data-ventana="[^"]+" data-lista>')
        self.assertContains(r, f'href="{reverse("admin:index")}" target="_blank"')
        en_ventana = {t['clave'] for t in self.abrir(jefe, 'hoy').context['listos'] if t['ventana']}
        self.assertEqual(en_ventana, set())                             # desde Hoy ya nada va al Admin (altas: Aprobaciones)

    def test_personas_por_relacion(self):
        self.persona('vol', 'Acreditador')
        for relacion, quienes in (('', {'ale', 'vol'}), ('staff', {'ale'}), ('acreditadores', {'vol'}), ('asociados', set()), ('otra', {'ale', 'vol'})):
            r = self.abrir(self.ale, 'lista_personas', relacion=relacion)
            self.assertEqual({p.username for p in r.context['object_list']}, quienes, relacion)
        self.assertContains(r, 'Acreditadores <b>1</b>')

    def test_el_menu_no_suma_consultas_por_entrada(self):
        """El menu cuesta una consulta (si la Escuela esta activa); los grupos y las aprobaciones ya se leian."""
        from django.db import connection
        from django.test import RequestFactory
        from django.test.utils import CaptureQueriesContext
        from apps.registro.menu import armar_menu
        request = RequestFactory().get('/')
        request.user = type(self.ale).objects.get(pk=self.ale.pk)
        with CaptureQueriesContext(connection) as c:
            armar_menu(request)
        self.assertLessEqual(len(c), 2)
