from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("inscripcion", "0038_qr_acreditacion"),
    ]

    operations = [
        migrations.CreateModel(
            name="ImpresionStickers",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("juego", models.CharField(editable=False, max_length=4, unique=True, verbose_name="Código")),
                ("desde", models.PositiveIntegerField(verbose_name="Desde el Nº")),
                ("hasta", models.PositiveIntegerField(verbose_name="Hasta el Nº")),
                ("uso", models.CharField(blank=True, default="", help_text="Opcional. Ej.: Niños, Sprint, Posta.",
                                         max_length=60, verbose_name="Para qué es")),
                ("color_fondo", models.CharField(default="#FFED00", max_length=7, verbose_name="Color de fondo")),
                ("color_letras", models.CharField(default="#000000", max_length=7, verbose_name="Color de las letras")),
                ("creada_en", models.DateTimeField(default=django.utils.timezone.now, editable=False, verbose_name="Generada el")),
                ("creada_por", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                 related_name="+", to=settings.AUTH_USER_MODEL, verbose_name="Generada por")),
            ],
            options={"verbose_name": "Impresión de stickers", "verbose_name_plural": "Impresiones de stickers",
                     "ordering": ["-creada_en"]},
        ),
    ]
