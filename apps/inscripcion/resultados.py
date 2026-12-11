"""
Importación de resultados de carrera: lee el archivo de la empresa de cronometraje, vincula cada fila con la
inscripción del atleta (primero por nombre; dorsal y chip desempatan) y lo deja para revisar antes de confirmar.
"""
from collections import Counter

from django.db import transaction
from django.db.models import Count

from .cronometraje import PROVEEDORES, vincular
from .models import ImportacionResultados, Inscripcion, Resultado

CAMPOS = ['sexo', 'dorsal', 'chip', 'modalidad', 'categoria', 'tiempo', 'tiempo_texto', 'posicion',
          'posicion_sexo', 'posicion_categoria', 'ritmo']


@transaction.atomic
def preparar(evento, texto, nombre_archivo='', usuario=None, proveedor='timecontrol'):
    """Crea la importación SIN confirmar (los atletas todavía no la ven). Borra los borradores anteriores."""
    titulo, filas = PROVEEDORES[proveedor]['leer'](texto)
    if not filas:
        raise ValueError('El archivo no tiene resultados que se puedan leer. ¿Es el TXT de resultados de la carrera?')
    ImportacionResultados.objects.filter(evento=evento, confirmada=False).delete()
    imp = ImportacionResultados.objects.create(evento=evento, proveedor=proveedor, archivo=nombre_archivo[:200],
                                               titulo=titulo[:200], creado_por=usuario, filas=len(filas))
    inscripciones = list(Inscripcion.objects.filter(eventoRelacionado=evento).select_related('persona'))
    usadas, nuevos = set(), []
    for fila in filas:
        datos = {c: fila.get(c) for c in CAMPOS}
        datos['dorsal'], datos['chip'] = str(fila.get('dorsal') or '')[:20], (fila.get('chip') or '')[:30]
        # una posta trae los integrantes juntos: "Apellido Nombre / Apellido Nombre"
        integrantes = [n.strip() for n in fila['nombre'].split('/')] if '/' in fila['nombre'] else [fila['nombre']]
        alguno = False
        for nombre in integrantes:
            insc, vinculo = vincular(dict(fila, nombre=nombre), inscripciones, usadas)
            if insc:
                usadas.add(insc.pk)
                alguno = True
                nuevos.append(Resultado(importacion=imp, evento=evento, inscripcion=insc, persona=insc.persona,
                                        vinculo=vinculo, nombre=fila['nombre'][:150], **datos))
        if not alguno:
            nuevos.append(Resultado(importacion=imp, evento=evento, nombre=fila['nombre'][:150], **datos))
    Resultado.objects.bulk_create(nuevos)
    imp.vinculados = sum(1 for r in nuevos if r.inscripcion_id)
    imp.save(update_fields=['vinculados'])
    return imp


@transaction.atomic
def confirmar(imp):
    """La importación pasa a ser la vigente del evento (reemplaza a la anterior confirmada)."""
    ImportacionResultados.objects.filter(evento=imp.evento).exclude(pk=imp.pk).delete()
    imp.confirmada = True
    imp.save(update_fields=['confirmada'])


def revision(imp):
    """Lo que hay que mirar antes de confirmar."""
    resultados = list(imp.resultados.select_related('inscripcion__persona'))
    sin_vincular = [r for r in resultados if not r.inscripcion_id]
    a_revisar = [r for r in resultados if r.vinculo == 'dorsal']
    cambios = []                               # dorsal o chip distintos a los de la acreditación
    for r in resultados:
        i = r.inscripcion
        if not i:
            continue
        chip_portal = f'{i.numero_chip:05d}' if i.numero_chip else ''
        chip_archivo = ''.join(ch for ch in r.chip if ch.isdigit()).zfill(5) if r.chip else ''
        if (r.dorsal and str(i.numero or '') != r.dorsal) or (chip_archivo and chip_portal != chip_archivo):
            cambios.append((r, i))
    con_resultado = {r.inscripcion_id for r in resultados if r.inscripcion_id}
    no_corrieron = (Inscripcion.objects.filter(eventoRelacionado=imp.evento, confirm_pago=True)
                    .exclude(pk__in=con_resultado).select_related('persona').order_by('persona__last_name'))
    return {
        'resultados': resultados, 'sin_vincular': sin_vincular, 'a_revisar': a_revisar, 'cambios': cambios,
        'no_corrieron': no_corrieron,
        'por_modalidad': sorted(Counter(r.modalidad for r in resultados).items()),
    }


def totales(importaciones):
    """Cuántos terminaron por modalidad, por modalidad+sexo y por modalidad+categoría (para '33° de 83').
    Las postas cuentan una vez aunque tengan un resultado por integrante."""
    tot = {}
    for clave, campos in (('modalidad', ['modalidad']), ('sexo', ['modalidad', 'sexo']),
                          ('categoria', ['modalidad', 'categoria'])):
        filas = (Resultado.objects.filter(importacion__in=importaciones)
                 .values('importacion_id', *campos).annotate(n=Count('posicion', distinct=True)))
        tot[clave] = {(f['importacion_id'],) + tuple(f[c] for c in campos): f['n'] for f in filas}
    return tot
