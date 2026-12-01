from datetime import datetime, time
from zoneinfo import ZoneInfo

import django.utils.timezone
from django.db import migrations, models

ZONA_AR = ZoneInfo('America/Argentina/Cordoba')


def fecha_pago_como_inscripcion(apps, schema_editor):
    """Las inscripciones viejas no tienen fecha de inscripcion: se usa la fecha de pago (ya controlada),
    a las 12 hs de Argentina. Si quedo una fecha de pago en el futuro (anio mal tipeado), se usa ahora."""
    Inscripcion = apps.get_model('inscripcion', 'Inscripcion')
    ahora = django.utils.timezone.now()
    lote = []
    for i in Inscripcion.objects.only('id', 'fechaPago').iterator(chunk_size=500):
        cuando = datetime.combine(i.fechaPago, time(12), tzinfo=ZONA_AR) if i.fechaPago else ahora
        i.creado = min(cuando, ahora)
        lote.append(i)
        if len(lote) == 500:
            Inscripcion.objects.bulk_update(lote, ['creado'])
            lote = []
    Inscripcion.objects.bulk_update(lote, ['creado'])


class Migration(migrations.Migration):

    dependencies = [
        ('inscripcion', '0032_acreditacion_quien_cuando'),
    ]

    operations = [
        migrations.AddField(
            model_name='inscripcion',
            name='creado',
            field=models.DateTimeField(editable=False, null=True, verbose_name='Inscripto el'),
        ),
        migrations.RunPython(fecha_pago_como_inscripcion, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='inscripcion',
            name='creado',
            field=models.DateTimeField(db_index=True, default=django.utils.timezone.now, editable=False,
                                       verbose_name='Inscripto el'),
        ),
    ]
