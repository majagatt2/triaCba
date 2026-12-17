"""Carga vencimientos de EMMAC declarados en los formularios de la Asociacion (Anexo de la Agencia).

CSV con encabezado: dni,vencimiento[,entrenador,orden]   (vencimiento en AAAA-MM-DD)
El archivo tiene datos de salud: va a /tmp, nunca al repo, y se borra despues.

  manage.py cargar_emmac_formulario --archivo /tmp/f.csv                 # prueba: muestra que haria
  manage.py cargar_emmac_formulario --archivo /tmp/f.csv --aplicar       # graba
Opciones: --detalle "Formulario Asociación 12/2026"  --usuario <username de quien carga>

Cada persona recibe un EMMAC nuevo (origen formulario, sin comprobante) que pasa a ser el vigente;
el anterior queda en el historial. Volver a correrlo no duplica (mismo detalle y vencimiento).
"""
import csv
import re
import unicodedata
from collections import defaultdict
from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.socio import emmac as srv
from apps.socio.models import Asociado, Emmac
from apps.usuarios.models import Persona


def normalizar_dni(valor):
    return re.sub(r'[^0-9A-Z]', '', str(valor or '').upper()).lstrip('0')


def leer_filas(ruta):
    try:
        with open(ruta, newline='', encoding='utf-8') as f:
            filas = list(csv.DictReader(f))
    except OSError as e:
        raise CommandError(f'No se pudo leer {ruta}: {e}')
    if not filas or not {'dni', 'vencimiento'} <= set(filas[0]):
        raise CommandError('El CSV necesita las columnas dni y vencimiento.')
    return filas


def planificar(filas, detalle, hoy=None):
    """Arma el plan sin tocar nada. Devuelve un dict con las altas y las observaciones."""
    hoy = hoy or date.today()
    por_dni = defaultdict(list)
    for p in Persona.objects.only('cuil', 'dni', 'first_name', 'last_name'):
        if p.dni:
            por_dni[normalizar_dni(p.dni)].append(p)

    plan = {'altas': [], 'sin_persona': [], 'dni_repetido_en_sistema': [], 'conflictos': [],
            'ya_cargados': [], 'repetidos_en_archivo': [], 'entrenador_distinto': []}
    vistos = {}
    for n, fila in enumerate(filas, start=2):
        dni = normalizar_dni(fila['dni'])
        try:
            vence = date.fromisoformat(fila['vencimiento'].strip())
        except ValueError:
            raise CommandError(f'Línea {n}: vencimiento inválido "{fila["vencimiento"]}"')
        ref = f"línea {n} ({fila.get('entrenador', '')} #{fila.get('orden', '')})"
        personas = por_dni.get(dni, [])
        if not personas:
            plan['sin_persona'].append(ref)
            continue
        if len(personas) > 1:
            plan['dni_repetido_en_sistema'].append(f"{ref}: {', '.join(str(p) for p in personas)}")
            continue
        p = personas[0]
        if p.pk in vistos:
            if vistos[p.pk] != vence:
                plan['conflictos'].append(f'{p}: {vistos[p.pk]:%d/%m/%Y} y {vence:%d/%m/%Y} ({ref})')
            else:
                plan['repetidos_en_archivo'].append(f'{p} ({ref})')
            continue
        vistos[p.pk] = vence
        if Emmac.objects.filter(persona=p, origen=Emmac.ORIGEN_FORMULARIO, detalle_origen=detalle,
                                vencimiento=vence).exists():
            plan['ya_cargados'].append(str(p))
            continue
        actual = srv.emmac_actual(p)
        carnet = Asociado.objects.filter(persona=p).select_related('entrenador').order_by('id').last()
        ent_form = (fila.get('entrenador') or '').strip()
        if ent_form and carnet and _apellido(ent_form) not in _sin_acentos(carnet.entrenador.nombre):
            plan['entrenador_distinto'].append(f'{p}: formulario {ent_form}, sistema {carnet.entrenador.nombre}')
        plan['altas'].append({'persona': p, 'vencimiento': vence,
                              'antes': actual.vencimiento if actual else None,
                              'antes_fuente': actual.get_fuente_vencimiento_display() if actual else ''})
    # los conflictos no se cargan: se resuelven a mano
    conflictivas = {c.split(':')[0] for c in plan['conflictos']}
    plan['altas'] = [a for a in plan['altas'] if str(a['persona']) not in conflictivas]
    plan['hoy'] = hoy
    return plan


def _sin_acentos(texto):
    return ''.join(c for c in unicodedata.normalize('NFD', texto.lower()) if unicodedata.category(c) != 'Mn')


def _apellido(nombre):
    partes = _sin_acentos(nombre).split()
    return partes[-1] if partes else ''


class Command(BaseCommand):
    help = 'Carga vencimientos de EMMAC de un formulario de la Asociación (prueba salvo --aplicar).'

    def add_arguments(self, parser):
        parser.add_argument('--archivo', required=True)
        parser.add_argument('--detalle', default='Formulario Asociación 12/2026')
        parser.add_argument('--usuario', default='', help='username de quien carga (queda en el historial)')
        parser.add_argument('--aplicar', action='store_true')

    def handle(self, *args, **o):
        usuario = None
        if o['usuario']:
            usuario = Persona.objects.filter(username=o['usuario']).first()
            if not usuario:
                raise CommandError(f'No existe el usuario {o["usuario"]}')
        filas = leer_filas(o['archivo'])
        plan = planificar(filas, o['detalle'])
        hoy = plan['hoy']
        altas = plan['altas']
        w = self.stdout.write

        w(f'Filas en el archivo: {len(filas)}  ·  EMMAC a cargar: {len(altas)}')
        sube = sum(1 for a in altas if a['antes'] and a['vencimiento'] > a['antes'])
        baja = sum(1 for a in altas if a['antes'] and a['vencimiento'] < a['antes'])
        igual = sum(1 for a in altas if a['antes'] == a['vencimiento'])
        sin_antes = sum(1 for a in altas if not a['antes'])
        w(f'  Vencimiento posterior al actual: {sube}  ·  anterior: {baja}  ·  igual: {igual}  ·  sin EMMAC previo: {sin_antes}')
        pasa_vigente = sum(1 for a in altas if a['vencimiento'] >= hoy and (not a['antes'] or a['antes'] < hoy))
        pasa_vencido = sum(1 for a in altas if a['vencimiento'] < hoy and a['antes'] and a['antes'] >= hoy)
        quedan_vencidos = sum(1 for a in altas if a['vencimiento'] < hoy)
        w(f'  Pasan de vencido a vigente: {pasa_vigente}  ·  de vigente a vencido: {pasa_vencido}'
          f'  ·  vencidos según el formulario: {quedan_vencidos}')
        for clave, titulo in [('sin_persona', 'DNI que no está en el sistema'),
                              ('dni_repetido_en_sistema', 'DNI repetido en el sistema (no se carga)'),
                              ('conflictos', 'Misma persona con dos vencimientos distintos (no se carga)'),
                              ('repetidos_en_archivo', 'Repetidos en el archivo, misma fecha (se carga una vez)'),
                              ('ya_cargados', 'Ya cargados antes (se saltean)'),
                              ('entrenador_distinto', 'Entrenador distinto al del sistema (solo aviso)')]:
            if plan[clave]:
                w(f'{titulo}: {len(plan[clave])}')
                for x in plan[clave]:
                    w(f'   - {x}')

        if not o['aplicar']:
            w(self.style.WARNING('PRUEBA: no se grabó nada. Para grabar: --aplicar'))
            return
        with transaction.atomic():
            for a in altas:
                srv.registrar(a['persona'], a['vencimiento'], usuario=usuario, origen=Emmac.ORIGEN_FORMULARIO,
                              fuente=Emmac.FUENTE_FORMULARIO, detalle_origen=o['detalle'],
                              motivo=f'Carga del {o["detalle"]}')
        w(self.style.SUCCESS(f'Grabados {len(altas)} EMMAC.'))
