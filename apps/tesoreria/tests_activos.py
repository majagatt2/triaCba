from datetime import date
from decimal import Decimal

from django.contrib.admin.sites import site
from django.urls import reverse

from .forms import FiltroForm, MovimientoForm
from .models import Gestion, Movimiento, Proveedor, Unidad
from .tests import Base


class ActivosTests(Base):
    def setUp(self):
        super().setUp()
        self.vieja = Unidad.objects.create(nombre='Duatlón 2021', activa=False)
        self.prov_viejo = Proveedor.objects.create(nombre='Imprenta vieja', activa=False)
        self.mov = Movimiento.objects.create(cuenta=self.mp, fecha=date(2021, 5, 1), importe=Decimal('-500'),
                                             categoria=self.cat, gestion=self.ges, unidad=self.vieja,
                                             proveedor=self.prov_viejo, concepto='Remeras 2021')

    def test_al_cargar_no_se_ofrecen_los_inactivos(self):
        f = MovimientoForm()
        self.assertIn(self.uni, f.fields['unidad'].queryset)
        self.assertNotIn(self.vieja, f.fields['unidad'].queryset)
        self.assertNotIn(self.prov_viejo, f.fields['proveedor'].queryset)

    def test_editar_un_movimiento_viejo_conserva_lo_inactivo(self):
        f = MovimientoForm(instance=self.mov)
        self.assertIn(self.vieja, f.fields['unidad'].queryset)
        self.assertIn(self.prov_viejo, f.fields['proveedor'].queryset)
        self.client.force_login(self.carga)
        r = self.client.post(reverse('tesoreria_movimiento_editar', args=[self.mov.pk]), {
            'tipo': 'egreso', 'fecha': '2021-05-01', 'monto': '600', 'cuenta': self.mp.pk, 'categoria': self.cat.pk,
            'gestion': self.ges.pk, 'unidad': self.vieja.pk, 'proveedor': self.prov_viejo.pk, 'concepto': 'Remeras 2021'})
        self.assertEqual(r.status_code, 302, getattr(r, 'context', None) and r.context['form'].errors)
        self.mov.refresh_from_db()
        self.assertEqual((self.mov.importe, self.mov.unidad), (Decimal('-600'), self.vieja))

    def test_filtro_del_historial_muestra_todos(self):
        f = FiltroForm()
        etiquetas = [e for _, e in f.fields['unidad'].choices]
        self.assertIn('Duatlón 2021 (inactiva)', etiquetas)
        self.assertLess(etiquetas.index('General'), etiquetas.index('Duatlón 2021 (inactiva)'))

    def test_admin_desactiva_de_a_muchos_y_muestra_uso(self):
        admin = site._registry[Unidad]
        otra = Unidad.objects.create(nombre='Triatlón 2022')
        self.client.force_login(self.admin_user())
        r = self.client.post(reverse('admin:tesoreria_unidad_changelist'),
                             {'action': 'desactivar', '_selected_action': [self.uni.pk, otra.pk]}, secure=True)
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Unidad.objects.filter(activa=True).exists())
        fila = admin.get_queryset(None).get(pk=self.vieja.pk)
        self.assertEqual((admin.usos(fila), admin.ultimo_uso(fila)), (1, '01/05/2021'))
        r = self.client.get(reverse('admin:tesoreria_proveedor_changelist'), secure=True)
        self.assertContains(r, 'Imprenta vieja')

    def admin_user(self):
        from apps.usuarios.models import Persona
        u = Persona.objects.filter(is_superuser=True).first()
        if not u:
            u = Persona.objects.create_superuser(username='jefe', password='x', email='j@x.com', cuil='20111111112',
                                                 fechaNacimiento=date(1990, 1, 1), dni='9', domicilio='-',
                                                 ciudad='-', telefono='-')
        return u
