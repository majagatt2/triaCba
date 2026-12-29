from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('socio', '0033_rechazo_sin_avisar'),
    ]

    operations = [
        migrations.AddField(
            model_name='asociadopagos',
            name='monto_leido',
            field=models.IntegerField(blank=True, help_text='Lo lee el sistema al subirlo (apps/socio/lector_comprobante.py). Vacío = no se pudo leer.', null=True, verbose_name='Monto leído del comprobante'),
        ),
    ]
