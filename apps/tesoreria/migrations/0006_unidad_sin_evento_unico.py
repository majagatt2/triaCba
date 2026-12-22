"""Aparte de la 0005: PostgreSQL no deja cambiar la tabla en la misma transaccion en que se copiaron los datos."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [("tesoreria", "0005_unidad_varios_eventos")]

    operations = [migrations.RemoveField(model_name="unidad", name="evento")]
