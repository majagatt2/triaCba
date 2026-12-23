"""
Correcciones de una inscripcion en la mesa de acreditacion (22/12/2026).

Quien acredita puede cambiar modalidad, distancia, categoria, bici, equipo y obra social; la fecha de nacimiento
y el sexo son datos de la cuenta y los cambia solo el staff. Cada cambio queda en InscripcionCambio.
"""
from datetime import date

from django.db import transaction

from apps.inscripcion.models import EventoCosto, Inscripcion, InscripcionCambio, ModalidadEventos

NOMBRES = {'modalidad': 'Modalidad', 'distancia': 'Distancia', 'categoria': 'Categoría', 'bici': 'Bici',
           'nombreEquipoPosta': 'Equipo', 'obra_social': 'Obra social'}


class ErrorCorreccion(Exception):
    """El texto se muestra en la mesa."""


def edad_al(nacimiento, fecha):
    return fecha.year - nacimiento.year - ((fecha.month, fecha.day) < (nacimiento.month, nacimiento.day))


def _modalidades(evento):
    return list(ModalidadEventos.objects.filter(evento=evento, modalidad__isnull=False).select_related('modalidad')
                .prefetch_related('categoria_disponible', 'distancia_disponible', 'bici_disponible').order_by('pk'))


def opciones(evento):
    """Lo que ofrece el evento, para armar el formulario: {modalidad: {distancias, bicis, categorias}}."""
    salida = {}
    for m in _modalidades(evento):
        o = salida.setdefault(str(m), {'distancias': [], 'bicis': [], 'categorias': []})
        o['distancias'] += [d.distancia for d in m.distancia_disponible.all() if d.distancia not in o['distancias']]
        o['bicis'] += [b.bici for b in m.bici_disponible.all() if b.bici not in o['bicis']]
        vistas = {c['n'] for c in o['categorias']}
        o['categorias'] += [{'n': c.categoria, 'd': c.edad_desde, 'h': c.edad_hasta, 's': c.sexo or ''}
                            for c in m.categoria_disponible.all() if c.categoria not in vistas]
    return salida


def _aviso_pago(insc):
    """Si cambio la modalidad y lo que pago es de otra: se avisa, no se bloquea."""
    if not (insc.eventoRelacionado.pide_pago and str(insc.formaPago).isdigit()):
        return ''
    costo = EventoCosto.objects.filter(pk=insc.formaPago, evento=insc.eventoRelacionado).first()
    if costo is None:
        return ''
    ids = [m.pk for m in _modalidades(insc.eventoRelacionado) if str(m) == insc.modalidad]
    if not ids or any(costo.aplica_a(pk) for pk in ids):
        return ''
    precios = sorted({c.precio for c in EventoCosto.objects.filter(evento=insc.eventoRelacionado, asociado=costo.asociado)
                      .prefetch_related('modalidades') if any(c.aplica_a(pk) for pk in ids)})
    pesos = lambda n: f'${n:,}'.replace(',', '.')
    return (f' Revisá el pago: abonó {pesos(insc.montoAbonado or 0)}'
            + (f' y esta modalidad cuesta {" / ".join(pesos(p) for p in precios)}.' if precios else ' por otra modalidad.'))


@transaction.atomic
def corregir(insc, datos, usuario):
    """Aplica lo que cambio. Devuelve el texto del aviso ('' si no cambio nada) o levanta ErrorCorreccion."""
    insc = Inscripcion.objects.select_for_update(of=('self',)).select_related('persona', 'eventoRelacionado').get(pk=insc.pk)
    evento, persona = insc.eventoRelacionado, insc.persona
    valor = lambda c: ' '.join((datos.get(c) or '').split())
    nuevos = {c: valor(c) or getattr(insc, c) or '' for c in ('modalidad', 'distancia', 'categoria', 'bici')}
    nuevos['nombreEquipoPosta'] = valor('nombreEquipoPosta')[:40] if 'nombreEquipoPosta' in datos else insc.nombreEquipoPosta or ''
    nuevos['obra_social'] = valor('obra_social')[:60] or insc.obra_social

    nacimiento, sexo = persona.fechaNacimiento, persona.sexo
    if usuario.is_staff:
        if valor('fechaNacimiento'):
            try:
                nacimiento = date.fromisoformat(valor('fechaNacimiento'))
            except ValueError:
                raise ErrorCorreccion('La fecha de nacimiento no es válida.')
            if not 3 <= edad_al(nacimiento, evento.fechaEvento) <= 100:
                raise ErrorCorreccion('Revisá la fecha de nacimiento: la edad no es posible.')
        if valor('sexo') in ('F', 'M'):
            sexo = valor('sexo')
    cambio_persona = nacimiento != persona.fechaNacimiento or sexo != persona.sexo

    cambian = {c for c, v in nuevos.items() if v != (getattr(insc, c) or '')}
    if not cambian and not cambio_persona:
        return ''
    if cambian & {'modalidad', 'distancia', 'categoria', 'bici'} or cambio_persona:
        modalidades = [m for m in _modalidades(evento) if str(m) == nuevos['modalidad']]
        if not modalidades and 'modalidad' in cambian:
            raise ErrorCorreccion('Elegí una modalidad de este evento.')
        distancias = {d.distancia for m in modalidades for d in m.distancia_disponible.all()}
        bicis = {b.bici for m in modalidades for b in m.bici_disponible.all()}
        for campo, validas in (('distancia', distancias), ('bici', bicis)):
            if validas and nuevos[campo] not in validas | {'Elegir'} and cambian & {'modalidad', campo}:
                raise ErrorCorreccion(f'{NOMBRES[campo]}: "{nuevos[campo]}" no corresponde a {nuevos["modalidad"]}. Elegí otra de la lista.')
        edad = edad_al(nacimiento, evento.fecha_calculo_edad)
        aptas = {c.categoria for m in modalidades for c in m.categorias_para(edad, sexo)}
        if modalidades and nuevos['categoria'] not in aptas and (cambian & {'modalidad', 'categoria'} or cambio_persona):
            raise ErrorCorreccion(f'La categoría "{nuevos["categoria"]}" no corresponde a {nuevos["modalidad"]} con {edad} años'
                                  f' al {evento.fecha_calculo_edad:%d/%m/%Y}. Elegí otra de la lista.')

    detalle = [f'{NOMBRES[c]}: {getattr(insc, c) or "—"} → {nuevos[c] or "—"}' for c in NOMBRES if c in cambian]
    if nacimiento != persona.fechaNacimiento:
        detalle.append(f'Nacimiento: {persona.fechaNacimiento:%d/%m/%Y} → {nacimiento:%d/%m/%Y}')
    if sexo != persona.sexo:
        detalle.append(f'Sexo: {persona.get_sexo_display()} → {"Mujer" if sexo == "F" else "Hombre"}')
    for c in cambian:
        setattr(insc, c, nuevos[c])
    if cambian:
        insc.save(update_fields=sorted(cambian))
    if cambio_persona:
        persona.fechaNacimiento, persona.sexo = nacimiento, sexo
        persona.save(update_fields=['fechaNacimiento', 'sexo'])
    InscripcionCambio.objects.create(inscripcion=insc, usuario=usuario, detalle=' · '.join(detalle)[:500])

    texto = 'Corregido. ' + ' · '.join(detalle) + '.'
    if 'modalidad' in cambian:
        texto += _aviso_pago(insc)
    if cambio_persona and not evento.ya_paso:
        from apps.requisitos.servicio import asegurar
        antes = insc.confirm_pago
        asegurar(insc, usuario)                      # si ahora es menor (o dejo de serlo) cambia lo que se le pide
        if antes and not insc.confirm_pago:
            texto += ' Con esa edad es menor: falta aprobar la autorización del responsable.'
    return texto


@transaction.atomic
def corregir_pago(insc, monto, fecha, motivo, usuario):
    """El monto o la fecha que informo el atleta. Devuelve el detalle de lo que cambio ('' si nada); queda en el historial."""
    insc = Inscripcion.objects.select_for_update(of=('self',)).get(pk=insc.pk)
    pesos = lambda n: f'${n or 0:,}'.replace(',', '.')
    detalle = []
    if monto != insc.montoAbonado:
        detalle.append(f'Pago: {pesos(insc.montoAbonado)} → {pesos(monto)}')
    if fecha != insc.fechaPago:
        detalle.append(f'Fecha de pago: {insc.fechaPago:%d/%m/%Y} → {fecha:%d/%m/%Y}')
    if not detalle:
        return ''
    insc.montoAbonado, insc.fechaPago = monto, fecha
    insc.save(update_fields=['montoAbonado', 'fechaPago'])
    texto = ' · '.join(detalle)
    InscripcionCambio.objects.create(inscripcion=insc, usuario=usuario, detalle=(texto + (f' · {motivo}' if motivo else ''))[:500])
    return texto
