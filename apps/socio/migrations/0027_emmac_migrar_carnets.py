"""Pasa el EMMAC declarado en cada carnet al registro propio (Emmac).
Acordado con Mariano (17/12/2026): los vencimientos existentes se migran como emision + 365,
marcados como estimados. Un registro por persona y fecha de emision (las renovaciones repiten la
misma emision). No toca Asociado."""
from datetime import date, datetime, time, timedelta

from django.db import migrations
from django.utils import timezone

SIN_EMISION = date(2000, 1, 1)
ARCHIVO_FALTA = 'media/emmac/FALTA_EMMAC.png'


def migrar(apps, schema_editor):
    Asociado = apps.get_model('socio', 'Asociado')
    Emmac = apps.get_model('socio', 'Emmac')
    EmmacCambio = apps.get_model('socio', 'EmmacCambio')
    vistos = set()
    qs = (Asociado.objects.exclude(fecha_emision_emmac__isnull=True)
          .exclude(fecha_emision_emmac=SIN_EMISION).exclude(persona__isnull=True).order_by('fecha', 'id'))
    for a in qs.iterator():
        clave = (a.persona_id, a.fecha_emision_emmac)
        if clave in vistos:
            continue
        vistos.add(clave)
        archivo = a.emmac_file.name if a.emmac_file and a.emmac_file.name != ARCHIVO_FALTA else None
        registrado = timezone.make_aware(datetime.combine(a.fecha or a.fecha_emision_emmac, time(12, 0)))
        vence = a.fecha_emision_emmac + timedelta(days=365)
        e = Emmac.objects.create(
            persona_id=a.persona_id, asociado_id=a.id, fecha_emision=a.fecha_emision_emmac,
            vencimiento=vence, fuente_vencimiento='365',
            numero='' if a.numero_emmac in (None, 's/d') else a.numero_emmac,
            archivo=archivo, origen='migracion', detalle_origen=f'Carnet #{a.id}', registrado=registrado)
        EmmacCambio.objects.create(emmac=e, campo='alta', despues=f'vence {vence:%d/%m/%Y} (emisión + 365)',
                                   motivo='Migrado del carnet')


def deshacer(apps, schema_editor):
    apps.get_model('socio', 'Emmac').objects.filter(origen='migracion').delete()


class Migration(migrations.Migration):
    dependencies = [('socio', '0026_emmac_registro')]
    operations = [migrations.RunPython(migrar, deshacer)]
