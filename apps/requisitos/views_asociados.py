"""
Altas y renovaciones de asociados en Aprobaciones (29/12/2026; reglas en asociados.py).

- /aprobaciones/asociados/        para revisar (y /esperando/ y /aprobados/, sus otras pestañas)
- /aprobaciones/asociados/<pk>/   ficha: cada requisito con su archivo al lado, Aprobar / Rechazar
Alejandro (grupo Aprobador) ve todo; Guada (Aprobador de pagos), solo el pago.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Max
from django.shortcuts import get_object_or_404, redirect, render

from apps.requisitos import asociados as srv
from apps.requisitos.models import Requisito
from apps.requisitos.pestanias import armar as _pestanias
from apps.requisitos.permisos import hora_de_cordoba, quiere_avisar, solo_aprobadores, tipos_que_aprueba
from apps.requisitos.servicio import ErrorRequisito, archivo_real, avisar
from apps.requisitos.views import MOTIVOS, _vista_archivo, datos_del_certificado
from apps.socio.condicion import entrenadores, pesos, precios
from apps.socio.models import Asociado, AsociadoCosto, Emmac

MOTIVOS_ASOCIADO = {**MOTIVOS,
                    Requisito.CERTIFICADO: ['La foto no se lee', 'Está vencido', 'No es un EMMAC', 'No dice APTO', 'Está a nombre de otra persona'],
                    Requisito.PAGO: ['El comprobante no se lee', 'El monto no coincide con la cuota', 'No encontramos el pago en la cuenta',
                                     'El comprobante es de otro pago']}


def _marcar_renovaciones(lista):
    """Agrega .renueva a cada carnet (tenia uno anterior), con una sola consulta."""
    primeros = {}
    for persona, pk in Asociado.objects.filter(persona__in={a.persona_id for a in lista}).order_by('-pk').values_list('persona', 'pk'):
        primeros[persona] = pk
    for a in lista:
        a.renueva = primeros.get(a.persona_id, a.pk) < a.pk
    return lista


@hora_de_cordoba
@login_required
@solo_aprobadores
def lista(request):
    tipos = tipos_que_aprueba(request.user)
    cola = _marcar_renovaciones(list(srv.cola(tipos)))
    for a in cola:
        a.visibles = [r for r in a.requisitos.all() if r.tipo in tipos and r.estado != Requisito.NO_CORRESPONDE]
    return render(request, 'requisitos/asociados.html', {'cola': cola, **_pestanias('asociados', tipos)})


@hora_de_cordoba
@login_required
@solo_aprobadores
def esperando(request):
    tipos = tipos_que_aprueba(request.user)
    filas = list(srv.esperando(tipos))
    ultimos = srv.ultimo_email({r.asociado.persona_id for r in filas})
    for r in filas:
        e = ultimos.get(r.asociado.persona_id)
        r.email = e if e and e.creado >= r.revisado_en else None        # el del rechazo o su recordatorio, no uno anterior
    return render(request, 'requisitos/asociados_esperando.html', {'filas': filas, **_pestanias('asociados_esperando', tipos)})


@hora_de_cordoba
@login_required
@solo_aprobadores
def aprobados(request):
    lista = (Asociado.objects.filter(estado=True, requisitos__isnull=False).annotate(cuando=Max('requisitos__revisado_en'))
             .select_related('persona', 'tipoAsociado').order_by('-cuando')[:30])
    return render(request, 'requisitos/asociados_aprobados.html', {
        'aprobados': lista, **_pestanias('asociados_aprobados', tipos_que_aprueba(request.user))})


def _precio_condicion(a, o):
    """La cuota de la condicion del carnet, con la forma de pago que eligio (si eligio otra condicion, la de su carnet)."""
    if o.tipoSocio_id == a.tipoAsociado_id:
        return o.precio
    misma = AsociadoCosto.objects.filter(tipoSocio=a.tipoAsociado_id, formaPago=o.formaPago_id).first()
    return misma.precio if misma else precios().get(a.tipoAsociado_id, 0)


def _comprobante_repetido(c):
    from apps.socio.condicion import comprobante_repetido
    archivo = archivo_real(c.comprobPago)
    if not archivo:
        return ''
    try:
        return comprobante_repetido(c.personaAsociada, archivo, menos=c.pk)
    except (OSError, ValueError):                 # el archivo ya no esta en el servidor
        return ''
    finally:
        archivo.close()


def _datos_pago(r, user):
    from apps.tesoreria.conciliacion import estado_del_pago
    from apps.tesoreria.views import puede_cargar
    c = r.cuota
    if not c:
        return {'alertas': ['No hay un pago informado con este pedido.']}
    a, o = r.asociado, c.opcionElegida
    precio = _precio_condicion(a, o) if o else c.montoDebeAbonar or 0
    pagado, alertas = c.montoAbonado or 0, []
    if o and o.tipoSocio_id != a.tipoAsociado_id:
        alertas.append(f'Eligió la opción "{o}", que no es la condición que tiene el carnet ({a.tipoAsociado}).')
    elif o and not o.precio:
        alertas.append(f'La opción elegida ("{o}") no tiene precio cargado.')
    if pagado < precio:
        alertas.append(f'Informó {pesos(precio - pagado)} menos que la cuota de {a.tipoAsociado}.')
    from apps.tesoreria.conciliacion import TOLERANCIA            # $100, como en Conciliar pagos
    if c.monto_leido is not None and abs(c.monto_leido - pagado) > TOLERANCIA:
        alertas.append(f'En el comprobante se lee {pesos(c.monto_leido)} y declaró {pesos(pagado)}.')
    repetido = _comprobante_repetido(c)
    if repetido:
        alertas.append(f'El comprobante es el mismo archivo que el del pago de {repetido}.')
    return {'precio': precio, 'pagado': pagado, 'alertas': alertas, 'cuenta': estado_del_pago(c), 'clave': f's{c.pk}',
            'puede_unir': puede_cargar(user)}


def _bloque(r, a, user):
    cambios = list(r.cambios.all())
    b = {'r': r, 'cambios': cambios, 'visto': cambios[0].pk if cambios else 0, 'motivos': MOTIVOS_ASOCIADO[r.tipo],
         'anterior': next((c for c in cambios if c.archivo_anterior), None)}
    archivo = r.archivo
    if r.tipo == Requisito.CERTIFICADO:
        archivo = srv.archivo_del_emmac(r)
    elif r.tipo == Requisito.PAGO:
        archivo, b['pago'] = archivo_real(r.cuota.comprobPago) if r.cuota else None, _datos_pago(r, user)
    b['archivo'] = _vista_archivo(archivo)
    return b


@hora_de_cordoba
@login_required
@solo_aprobadores
def ficha(request, pk):
    tipos = tipos_que_aprueba(request.user)
    a = get_object_or_404(Asociado.objects.select_related('persona', 'tipoAsociado', 'entrenador').filter(requisitos__isnull=False).distinct(), pk=pk)
    if request.method == 'POST':
        return _revisar(request, a, tipos)
    reqs = (a.requisitos.filter(tipo__in=tipos).exclude(estado=Requisito.NO_CORRESPONDE)
            .select_related('emmac', 'cuota__opcionElegida__tipoSocio', 'revisado_por').prefetch_related('cambios__usuario'))
    for r in reqs:
        r.asociado = a
    bloques = sorted((_bloque(r, a, request.user) for r in reqs), key=lambda b: (not b['r'].a_revisar, b['r'].pk))
    anterior = Asociado.objects.filter(persona=a.persona_id, pk__lt=a.pk).select_related('tipoAsociado', 'entrenador').order_by('-pk').first()
    p = a.persona
    return render(request, 'requisitos/asociado.html', {
        'a': a, 'p': p, 'bloques': bloques, 'anterior': anterior, 'fecha_necesaria': srv.fecha_necesaria(a), 'tipos_certificado': Emmac.TIPOS,
        'emails': srv.emails_de(a), 've_motivos': Requisito.CERTIFICADO in tipos,
        'entrenadores': entrenadores(), 'dni_url': p.fotoDni.url if p.fotoDni and p.fotoDni.name != 'foto Dni' else '',
        'siguiente': srv.cola(tipos).exclude(pk=a.pk).first(), **_pestanias('asociados', tipos)})


def _contar_email(request, a, r):
    """Despues de rechazar: dice si el email salio de verdad (queda anotado en la ficha)."""
    e = srv.ultimo_email([a.persona_id]).get(a.persona_id)
    r.refresh_from_db(fields=['revisado_en', 'avisado_en', 'sin_avisar'])
    if r.sin_avisar:
        messages.success(request, 'Rechazado sin avisarle. Podés avisarle después desde su ficha.')
    elif not e or e.creado < (r.avisado_en or r.revisado_en):
        messages.success(request, 'Rechazado. Le quedó el aviso en su cuenta.')
    elif e.ok:
        messages.success(request, f'Rechazado. Se le avisó en su cuenta y por email a {e.para}.')
    else:
        messages.warning(request, 'Rechazado. Le quedó el aviso en su cuenta, pero el email no salió: conviene avisarle por teléfono.')


def _revisar(request, a, tipos):
    post = request.POST
    numero = post.get('requisito', '')
    r = get_object_or_404(Requisito, pk=numero if numero.isdigit() else 0, asociado=a, tipo__in=tipos)
    volver = redirect('aprobaciones_asociado', a.pk)
    if post.get('visto') != str(r.cambios.values_list('pk', flat=True).first() or 0):
        messages.warning(request, 'Este requisito cambió mientras lo mirabas (lo revisó otra persona o el asociado mandó algo nuevo). Miralo de nuevo.')
        return volver
    datos = {}
    if r.tipo == Requisito.CERTIFICADO:
        try:
            datos = datos_del_certificado(post)
        except ValueError:
            messages.error(request, 'La fecha de vencimiento no es válida.')
            return volver
    try:
        if post.get('accion') == 'aprobar':
            if r.tipo == Requisito.ENTRENADOR and post.get('entrenador', '').isdigit():
                datos['entrenador'] = entrenadores().filter(pk=post['entrenador']).first()
            srv.aprobar(r, request.user, nota=post.get('nota'), **datos)
        elif post.get('accion') == 'rechazar':
            srv.rechazar(r, request.user, post.get('motivo'), solo_no_alcanza=post.get('solo_no_alcanza') == '1',
                         vencimiento=datos.get('vencimiento'), avisar=quiere_avisar(post))
            _contar_email(request, a, r)
        elif post.get('accion') == 'avisar':
            if avisar(r, request.user):
                _contar_email(request, a, r)
            return volver
    except ErrorRequisito as e:
        messages.error(request, str(e))
        return volver
    a.refresh_from_db(fields=['estado'])
    if a.estado:
        messages.success(request, f'{a.persona.last_name}, {a.persona.first_name}: asociación activada. Se le avisó.')
    if a.requisitos.filter(tipo__in=tipos, estado__in=Requisito.A_REVISAR).exists():
        return volver                                       # le queda algo por revisar: sigue en la misma ficha
    siguiente = srv.cola(tipos).exclude(pk=a.pk).first()
    return redirect('aprobaciones_asociado', siguiente.pk) if siguiente else redirect('aprobaciones_asociados')
