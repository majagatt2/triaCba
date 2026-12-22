"""Una unidad puede abarcar varios eventos (triatlon y duatlon del mismo dia). Conserva el evento que ya tuviera."""
from django.db import migrations, models


def pasar(apps, schema_editor):
    for u in apps.get_model('tesoreria', 'Unidad').objects.filter(evento__isnull=False):
        u.eventos.add(u.evento_id)


class Migration(migrations.Migration):

    dependencies = [
        ("inscripcion", "0038_qr_acreditacion"),
        ("tesoreria", "0004_nacion_y_conciliacion"),
    ]

    operations = [
        migrations.AddField(
            model_name="unidad",
            name="eventos",
            field=models.ManyToManyField(
                blank=True,
                help_text="Los eventos del portal que abarca (el triatlón y el duatlón del mismo día).",
                related_name="unidades",
                to="inscripcion.eventos",
            ),
        ),
        migrations.RunPython(pasar, migrations.RunPython.noop),
    ]
