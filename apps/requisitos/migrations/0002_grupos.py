from django.db import migrations


def crear(apps, schema_editor):
    """Los grupos quedan vacios: se agrega a cada persona desde el Admin."""
    for nombre in ('Aprobador', 'Aprobador de pagos'):
        apps.get_model('auth', 'Group').objects.get_or_create(name=nombre)


class Migration(migrations.Migration):
    dependencies = [('requisitos', '0001_inicial'), ('auth', '0012_alter_user_first_name_max_length')]
    operations = [migrations.RunPython(crear, migrations.RunPython.noop)]
