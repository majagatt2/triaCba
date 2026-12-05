from datetime import date

from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from apps.usuarios.models import Persona


D = dict(fechaNacimiento=date(1990, 1, 1), dni='1', domicilio='-', ciudad='-', telefono='-')


class GruposAdminTests(TestCase):
    def setUp(self):
        self.admin = Persona.objects.create_superuser(username='jefe', password='x', email='j@x.com', cuil='20111111112', **D)
        self.ana = Persona.objects.create_user(username='ana', password='x', first_name='Ana', last_name='Zeta',
                                               cuil='27222222223', **{**D, 'dni': '2'})
        self.otro = Persona.objects.create_user(username='otro', password='x', first_name='Otro', last_name='Ajeno',
                                                cuil='20333333334', **{**D, 'dni': '3'})
        self.g = Group.objects.create(name='Inscripciones')
        self.ana.groups.add(self.g)
        self.client.force_login(self.admin)

    def test_grupo_muestra_integrantes(self):
        r = self.client.get(reverse('admin:auth_group_change', args=[self.g.pk]), secure=True)
        self.assertContains(r, 'Zeta Ana')
        self.assertNotContains(r, 'Ajeno')
        r = self.client.get(reverse('admin:auth_group_changelist'), secure=True)
        self.assertContains(r, 'Inscripciones')

    def test_personas_filtra_por_grupo(self):
        r = self.client.get(reverse('admin:usuarios_persona_changelist') + f'?groups__id__exact={self.g.pk}', secure=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual([p.pk for p in r.context['cl'].result_list], [self.ana.pk])
