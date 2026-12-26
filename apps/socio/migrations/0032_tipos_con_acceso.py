from django.db import migrations


def marcar(apps, schema_editor):
    apps.get_model('socio', 'AsociadoTipo').objects.filter(tipoAsociado__icontains='con acceso').update(acceso_kempes=True)


class Migration(migrations.Migration):
    dependencies = [('socio', '0031_cambio_condicion')]
    operations = [migrations.RunPython(marcar, migrations.RunPython.noop)]
