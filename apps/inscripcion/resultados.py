"""
Importación de resultados de carrera: lee el archivo de la empresa de cronometraje, vincula cada fila con la
inscripción del atleta (primero por nombre; dorsal y chip desempatan) y lo deja para revisar antes de confirmar.
"""
from collections import Counter, defaultdict

from django.db import transaction
from django.db.models import Count

from .cronometraje import PROVEEDORES, vincular
from .models import Eventos, ImportacionResultados, Inscripcion, Resultado

CAMPOS = ['sexo', 'dorsal', 'chip', 'modalidad', 'categoria', 'tiempo', 'tiempo_texto', 'posicion',
          'posicion_sexo', 'posicion_categoria', 'ritmo', 'parciales', 'estado']


def eventos_del_dia(evento):
    """Una misma carrera puede estar cargada como varios eventos el mismo día (ej. Sprint y Supersprint por un lado
    y MTB por otro): el TXT de la cronometradora trae todo junto, así que se vincula con todos ellos."""
    if not evento.fechaEvento:
        return [evento]
    return list(Eventos.objects.filter(fechaEvento=evento.fechaEvento))


def importaciones_del_dia(evento):
    return ImportacionResultados.objects.filter(evento__in=eventos_del_dia(evento))


@transaction.atomic
def preparar(evento, texto, nombre_archivo='', usuario=None, proveedor='timecontrol'):
    """Crea la importación SIN confirmar (los atletas todavía no la ven). Borra los borradores anteriores."""
    titulo, filas = PROVEEDORES[proveedor]['leer'](texto)
    if not filas:
        raise ValueError('El archivo no tiene resultados que se puedan leer. ¿Es el TXT de resultados de la carrera?')
    del_dia = eventos_del_dia(evento)
    # un borrador anterior se descarta solo si trae alguna de las mismas modalidades (si Andrés manda un archivo
    # por evento, se pueden leer los dos antes de confirmar)
    nuevas = {_mod(f.get('modalidad')) for f in filas}
    for viejo in ImportacionResultados.objects.filter(evento__in=del_dia, confirmada=False):
        if nuevas & _modalidades(viejo):
            viejo.delete()
    imp = ImportacionResultados.objects.create(evento=evento, proveedor=proveedor, archivo=nombre_archivo[:200],
                                               titulo=titulo[:200], creado_por=usuario, filas=len(filas))
    inscripciones = list(Inscripcion.objects.filter(eventoRelacionado__in=del_dia)
                         .select_related('persona', 'eventoRelacionado'))
    usadas, nuevos = set(), []
    for fila in filas:
        datos = {c: fila.get(c) for c in CAMPOS}
        datos['parciales'] = fila.get('parciales') or []
        datos['estado'] = (fila.get('estado') or '')[:3]
        datos['ritmo'] = (fila.get('ritmo') or '')[:30]
        datos['tiempo_texto'] = (fila.get('tiempo_texto') or '')[:20]
        datos['sexo'], datos['categoria'] = (fila.get('sexo') or '')[:20], (fila.get('categoria') or '')[:80]
        datos['modalidad'] = (fila.get('modalidad') or '')[:80]
        datos['dorsal'], datos['chip'] = str(fila.get('dorsal') or '')[:20], (fila.get('chip') or '')[:30]
        # una posta trae los integrantes juntos: "Apellido Nombre / Apellido Nombre"
        integrantes = [n.strip() for n in fila['nombre'].split('/')] if '/' in fila['nombre'] else [fila['nombre']]
        alguno = False
        for nombre in integrantes:
            insc, vinculo = vincular(dict(fila, nombre=nombre), inscripciones, usadas)
            if insc:
                usadas.add(insc.pk)
                alguno = True
                nuevos.append(Resultado(importacion=imp, evento=insc.eventoRelacionado, inscripcion=insc, persona=insc.persona,
                                        vinculo=vinculo, nombre=fila['nombre'][:150], **datos))
        if not alguno:
            nuevos.append(Resultado(importacion=imp, evento=evento, nombre=fila['nombre'][:150], **datos))
    # los que no se vincularon van al evento donde corre su modalidad (si el TXT trae varios eventos del día)
    por_modalidad = {}
    for r in nuevos:
        if r.inscripcion_id:
            por_modalidad.setdefault(_mod(r.modalidad), Counter())[r.evento] += 1
    for r in nuevos:
        if not r.inscripcion_id and _mod(r.modalidad) in por_modalidad:
            r.evento = por_modalidad[_mod(r.modalidad)].most_common(1)[0][0]
    recalcular_posiciones(nuevos)
    Resultado.objects.bulk_create(nuevos)
    imp.vinculados = sum(1 for r in nuevos if r.inscripcion_id)
    imp.save(update_fields=['vinculados'])
    return imp


POSICIONES = ('posicion', 'posicion_sexo', 'posicion_categoria')


def _letra_sexo(r):
    s = (r.sexo or (r.persona.sexo if r.persona_id and r.persona else '') or '').strip().upper()[:1]
    return {'V': 'M', 'H': 'M', 'W': 'F', 'D': 'F'}.get(s, s)


def recalcular_posiciones(resultados):
    """Control de las posiciones del archivo contra los tiempos. Para la posición general (modalidad), la de sexo
    (modalidad + sexo) y la de categoría (modalidad + sexo + categoría): si dentro del grupo el orden de las
    posiciones no sigue el de los tiempos, reparte los MISMOS números del archivo por orden de tiempo.
    No renumera 1, 2, 3: Time Control a veces numera sobre toda la carrera (competitivo y participativo juntos)
    y eso se respeta; solo se corrigen las inversiones. Si el archivo no trae posiciones, se numeran 1, 2, 3.
    La del archivo queda en posiciones_archivo. Cambia los objetos en memoria y devuelve los que cambiaron,
    cada uno con r.correccion = {campo: (del archivo, calculada)}.
    - Solo cuentan los que terminaron (sin DNF/DSQ/DNS) y tienen tiempo.
    - Con el mismo tiempo se respeta el orden del archivo (puede desempatar por milésimas que no vemos).
    - Una posta (un resultado por integrante) cuenta una sola vez.
    - Las que el archivo no traía y se numeraron quedan en r.completadas = {campo: valor}.
    - Si en una modalidad alguien terminó con posición pero sin tiempo, esa modalidad no se toca."""
    por_modalidad = defaultdict(list)
    for r in resultados:
        por_modalidad[_mod(r.modalidad)].append(r)
    nuevas = {}                                   # id(resultado) -> {campo: valor}
    for filas in por_modalidad.values():
        terminaron = [r for r in filas if not r.estado and (r.tiempo is not None or r.posicion)]
        if not terminaron or any(r.tiempo is None for r in terminaron):
            continue
        unidades = {}
        for r in terminaron:
            unidades.setdefault((r.nombre, r.dorsal, r.tiempo), []).append(r)
        unidades = list(unidades.values())
        for campo, clave in (('posicion', lambda r: ()),
                             ('posicion_sexo', lambda r: (_letra_sexo(r),)),
                             ('posicion_categoria', lambda r: (_letra_sexo(r), _mod(r.categoria)))):
            grupos = defaultdict(list)
            for g in unidades:
                k = clave(g[0])
                if all(k):                        # sin sexo o sin categoría no hay posición que controlar
                    grupos[k].append(g)
            for grupo in grupos.values():
                actuales = [g[0].posiciones_archivo.get(campo, getattr(g[0], campo))
                            if g[0].posiciones_archivo else getattr(g[0], campo) for g in grupo]
                if all(a is None for a in actuales):
                    numeros = list(range(1, len(grupo) + 1))
                elif any(a is None for a in actuales):
                    continue                      # el archivo numeró a unos sí y a otros no: no se adivina
                else:
                    numeros = sorted(actuales)
                orden = sorted(zip(grupo, actuales), key=lambda x: (x[0][0].tiempo, x[1] or 0, x[0][0].nombre))
                for (g, _), numero in zip(orden, numeros):
                    for r in g:
                        nuevas.setdefault(id(r), (r, {}))[1][campo] = numero
    cambiados = []
    for r, valores in nuevas.values():
        correccion, r.completadas = {}, {}
        for campo, valor in valores.items():
            actual = getattr(r, campo)
            if actual == valor:
                continue
            if actual is not None:
                original = (r.posiciones_archivo or {}).get(campo, actual)
                correccion[campo] = (original, valor)
                r.posiciones_archivo = dict(r.posiciones_archivo or {}, **{campo: original})
            else:
                r.completadas[campo] = valor
            setattr(r, campo, valor)
        if correccion:
            r.correccion = correccion
            cambiados.append(r)
    return cambiados


def _orden(n):
    return n if n is not None else 10 ** 6


def _mod(m):
    return ' '.join((m or '').upper().split())


def _modalidades(imp):
    return {_mod(m) for m in imp.resultados.values_list('modalidad', flat=True).distinct()}


@transaction.atomic
def confirmar(imp):
    """La importación pasa a ser la vigente para las modalidades que trae: si el día ya tenía resultados de esas
    modalidades, se reemplazan; las demás modalidades (otro archivo del mismo día) quedan como estaban."""
    nuevas = _modalidades(imp)
    for otra in importaciones_del_dia(imp.evento).exclude(pk=imp.pk):
        viejos = [r.pk for r in otra.resultados.only('pk', 'modalidad') if _mod(r.modalidad) in nuevas]
        Resultado.objects.filter(pk__in=viejos).delete()
        if not otra.resultados.exists():
            otra.delete()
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
    # "no corrieron": solo de los eventos que cubre este archivo (si Andrés manda uno por evento, el otro no cuenta)
    eventos_archivo = {r.evento_id for r in resultados if r.inscripcion_id} or {imp.evento_id}
    corregidas = sorted((r for r in resultados if r.posiciones_archivo),
                        key=lambda r: (r.modalidad, r.categoria, r.posicion_categoria or 0))
    no_corrieron = (Inscripcion.objects.filter(eventoRelacionado__in=eventos_archivo, confirm_pago=True)
                    .exclude(pk__in=con_resultado).select_related('persona').order_by('persona__last_name'))
    return {
        'resultados': resultados, 'sin_vincular': sin_vincular, 'a_revisar': a_revisar, 'cambios': cambios,
        'no_corrieron': no_corrieron, 'corregidas': corregidas,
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


def temporada_atleta(persona, evento):
    """Las fechas de la temporada del evento anteriores a él, y si el atleta corrió cada una.
    Corrió = tiene resultado cargado en algún evento de esa fecha o, si todavía no hay resultados, fue acreditado.
    Los eventos del mismo día (ej. triatlón y duatlón) son una sola fecha."""
    if not (evento.temporada or '').strip() or not evento.fechaEvento:
        return None
    eventos = list(Eventos.objects.filter(temporada=evento.temporada, fechaEvento__lt=evento.fechaEvento)
                   .select_related('tipo').order_by('fechaEvento', 'nombreEvento'))
    if not eventos:
        return {'temporada': evento.temporada, 'fechas': [], 'corridas': 0}
    resultados = {}
    for r in (Resultado.objects.filter(persona=persona, evento__in=eventos)
              .order_by('importacion__confirmada')):            # si hay dos, gana el confirmado
        resultados[r.evento_id] = r
    acreditadas = {i.eventoRelacionado_id: i for i in Inscripcion.objects.filter(
        persona=persona, eventoRelacionado__in=eventos, acreditacion=True)}
    con_resultados = set(Resultado.objects.filter(evento__in=eventos).values_list('evento_id', flat=True))
    fechas = []
    for e in eventos:
        if not fechas or fechas[-1]['fecha'] != e.fechaEvento:
            fechas.append({'fecha': e.fechaEvento, 'eventos': [], 'corrio': False, 'detalle': None})
        f = fechas[-1]
        f['eventos'].append(e)
        r, insc = resultados.get(e.pk), acreditadas.get(e.pk)
        if r or (insc and e.pk not in con_resultados):
            f['corrio'] = True
            f['detalle'] = {'evento': e, 'resultado': r, 'inscripcion': insc,
                            'modalidad': r.modalidad if r else insc.modalidad}
        elif insc and not f['detalle']:
            f['detalle'] = {'evento': e, 'resultado': None, 'inscripcion': insc, 'modalidad': insc.modalidad,
                            'sin_llegada': True}       # acreditado pero no figura en los resultados
    for f in fechas:
        f['nombre'] = ' / '.join(str(e.tipo) for e in f['eventos'])
    return {'temporada': evento.temporada, 'fechas': fechas, 'corridas': sum(f['corrio'] for f in fechas)}
