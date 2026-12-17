"""Corrige el DNI o el CUIL de una persona sin perder nada de lo que cuelga de ella.

El CUIL es la clave de Persona: carnets, pagos, inscripciones, resultados, EMMAC, grupos, cuenta de
Google, etc. apuntan a el. Cambiarlo con el admin crearia otra persona. Este comando cambia la clave
y todas las referencias en una sola transaccion (las claves foraneas son diferidas en PostgreSQL).

  manage.py corregir_persona --cuil 20454692056 --dni 45469205                  # solo el DNI
  manage.py corregir_persona --cuil 20456970809 --cuil-nuevo 20456970800        # cambia el CUIL
  manage.py corregir_persona --cuil 20456970809 --cuil-nuevo 20456970800 --borrar-vacia
        # el CUIL nuevo ya existe en una cuenta duplicada SIN datos: se borra y queda la que tiene todo
Sin --aplicar es una prueba: muestra que cambiaria y no graba.
"""
from django.apps import apps
from django.contrib.admin.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.usuarios.models import Persona, validar_cuil


def referencias_a_persona():
    """(modelo, campo) de cada clave foranea a Persona, incluidas las tablas intermedias M2M."""
    refs = []
    for modelo in apps.get_models(include_auto_created=True):
        for campo in modelo._meta.concrete_fields:
            if campo.is_relation and campo.remote_field and campo.remote_field.model is Persona:
                refs.append((modelo, campo))
    return refs


def datos_de(cuil):
    """{tabla.campo: cantidad} de lo que apunta a esa persona."""
    conteo = {}
    for modelo, campo in referencias_a_persona():
        n = modelo._base_manager.filter(**{campo.attname: cuil}).count()
        if n:
            conteo[f'{modelo._meta.label}.{campo.name}'] = n
    return conteo


def cambiar_cuil(viejo, nuevo):
    """Cambia la clave de la persona y todas las referencias. Llamar dentro de una transaccion."""
    q = connection.ops.quote_name
    with connection.cursor() as c:
        for modelo, campo in referencias_a_persona():
            c.execute(f'UPDATE {q(modelo._meta.db_table)} SET {q(campo.column)} = %s WHERE {q(campo.column)} = %s',
                      [nuevo, viejo])
        c.execute(f'UPDATE {q(Persona._meta.db_table)} SET {q(Persona._meta.pk.column)} = %s '
                  f'WHERE {q(Persona._meta.pk.column)} = %s', [nuevo, viejo])
    # historial del admin (guarda la clave como texto)
    tipo = ContentType.objects.get_for_model(Persona)
    LogEntry.objects.filter(content_type=tipo, object_id=viejo).update(object_id=nuevo)


class Command(BaseCommand):
    help = 'Corrige DNI o CUIL de una persona manteniendo todas sus relaciones (prueba salvo --aplicar).'

    def add_arguments(self, parser):
        parser.add_argument('--cuil', required=True, help='CUIL actual de la persona')
        parser.add_argument('--dni', help='DNI correcto')
        parser.add_argument('--cuil-nuevo', help='CUIL correcto')
        parser.add_argument('--borrar-vacia', action='store_true',
                            help='si el CUIL nuevo ya es de otra cuenta sin ningún dato, borrarla')
        parser.add_argument('--aplicar', action='store_true')

    def handle(self, *args, **o):
        w = self.stdout.write
        persona = Persona.objects.filter(pk=o['cuil']).first()
        if not persona:
            raise CommandError(f'No existe la persona con CUIL {o["cuil"]}')
        if not o['dni'] and not o['cuil_nuevo']:
            raise CommandError('Indicar --dni y/o --cuil-nuevo')
        w(f'Persona: {persona} · CUIL {persona.cuil} · DNI {persona.dni} · usuario {persona.username}')
        w(f'  Datos relacionados: {datos_de(persona.cuil) or "ninguno"}')

        vacia = None
        nuevo = o['cuil_nuevo']
        if nuevo:
            if not validar_cuil(nuevo):
                raise CommandError(f'CUIL inválido: {nuevo}')
            if nuevo == persona.cuil:
                raise CommandError('El CUIL nuevo es igual al actual')
            vacia = Persona.objects.filter(pk=nuevo).first()
            if vacia:
                datos = datos_de(nuevo)
                w(f'  El CUIL {nuevo} ya es de: {vacia} · usuario {vacia.username} · datos: {datos or "ninguno"}')
                if datos:
                    raise CommandError('Esa cuenta tiene datos: no se borra. Hay que unificarla a mano.')
                if not o['borrar_vacia']:
                    raise CommandError('Para borrar esa cuenta vacía y usar su CUIL, agregar --borrar-vacia')
            w(f'  CUIL: {persona.cuil} → {nuevo}' + (f' (se borra la cuenta vacía {vacia.username})' if vacia else ''))
        if o['dni']:
            w(f'  DNI: {persona.dni} → {o["dni"]}')
            otros = Persona.objects.filter(dni=o['dni']).exclude(pk__in=[persona.pk] + ([vacia.pk] if vacia else []))
            if otros.exists():
                w(self.style.WARNING(f'  Aviso: ese DNI también lo tiene {", ".join(str(p) for p in otros)}'))

        if not o['aplicar']:
            w(self.style.WARNING('PRUEBA: no se grabó nada. Para grabar: --aplicar'))
            return
        with transaction.atomic():
            if vacia:
                vacia.delete()
            if nuevo:
                cambiar_cuil(persona.cuil, nuevo)
            if o['dni']:
                Persona.objects.filter(pk=nuevo or persona.cuil).update(dni=o['dni'])
        p = Persona.objects.get(pk=nuevo or persona.cuil)
        w(self.style.SUCCESS(f'Listo: {p} · CUIL {p.cuil} · DNI {p.dni} · datos: {datos_de(p.cuil)}'))
