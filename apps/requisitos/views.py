"""
Escritorio de aprobacion (Alejandro, todos los requisitos; Guada, solo el pago) y reenvio del atleta.

- /aprobaciones/                      resumen y cola por orden de inscripcion (filtros por evento y reenviados)
- /aprobaciones/inscripcion/<pk>/     ficha: cada requisito con su archivo al lado, Aprobar / Rechazar, Siguiente
- /aprobaciones/esperando/            rechazados que el atleta todavia no reenvio
- /aprobaciones/certificados/         buscar un atleta y corregir un certificado ya verificado
- /aprobaciones/reenviar/<token>/     pagina del atleta para subir el reemplazo, sin entrar a la cuenta
"""
from datetime import date
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.inscripcion.models import EventoCosto, Eventos, Inscripcion
from apps.requisitos import servicio as srv
from apps.requisitos.forms import form_de_reenvio
from apps.requisitos.models import Requisito
from apps.requisitos.pestanias import armar as _pestanias
from apps.requisitos.permisos import hora_de_cordoba, quiere_avisar, solo_aprobador_general, solo_aprobadores, tipos_que_aprueba
from apps.socio import emmac as srv_emmac
from apps.socio.models import Emmac
from apps.usuarios.models import Persona

MOTIVOS = {
    Requisito.CERTIFICADO: ['La foto no se lee', 'Está vencido', 'Vence antes del evento', 'Falta la firma o el sello del médico',
                            'No es un certificado médico', 'Está a nombre de otra persona'],
    Requisito.PAGO: ['El comprobante no se lee', 'El monto no coincide con el precio del evento',
                     'No encontramos el pago en la cuenta', 'El comprobante es de otro pago'],
    Requisito.MENOR: ['Faltan datos del adulto responsable', 'El DNI del responsable no es correcto'],
    Requisito.DESLINDE: ['Falta la firma'],
    Requisito.ENTRENADOR: ['Tu entrenador no te confirmó', 'Elegí el entrenador con el que entrenás en el Kempes'],
}


def _filtros(datos, tipos):
    """(tipos a mostrar, evento, solo_reenviados, 'ver=certificado&evento=3') de la direccion o del formulario.
    `ver` deja un solo tipo de requisito: por ejemplo, un dia dedicado solo a los certificados."""
    ver = datos.get('ver') if datos.get('ver') in tipos else ''
    ev = datos.get('evento') or ''
    evento = int(ev) if ev.isdigit() else None
    reenviados = datos.get('reenviados') == '1'
    params = {k: v for k, v in (('ver', ver), ('evento', evento), ('reenviados', '1' if reenviados else ''),
                                 ('sola', '1' if datos.get('sola') == '1' else '')) if v}
    return ((ver,) if ver else tipos), evento, reenviados, urlencode(params)


def _con_query(url, query):
    return url + ('?' + query if query else '')


@hora_de_cordoba
@login_required
@solo_aprobadores
def escritorio(request):
    tipos = tipos_que_aprueba(request.user)
    elegidos, evento, reenviados, query = _filtros(request.GET, tipos)
    filas = []
    for i in srv.cola(elegidos, evento, reenviados):
        filas.append({'i': i, 'requisitos': [r for r in i.requisitos.all()
                                             if r.tipo in tipos and r.estado != Requisito.NO_CORRESPONDE]})
    con_pendientes = Eventos.objects.filter(
        pk__in=srv.a_revisar(elegidos).values('inscripcion__eventoRelacionado')).order_by('fechaEvento')
    return render(request, 'requisitos/escritorio.html', {
        'filas': filas, 'est': srv.estadisticas(tipos), 'eventos': con_pendientes, 'evento': evento,
        'reenviados': reenviados, 'query': query, 'ver': request.GET.get('ver') if len(elegidos) < len(tipos) else '',
        **_pestanias('cola', tipos)})


def _siguiente(actual, tipos, evento, reenviados):
    """La que sigue en la cola despues de esta (al terminar, vuelve a empezar por la primera)."""
    cola = srv.cola(tipos, evento, reenviados).exclude(pk=actual.pk).prefetch_related(None)
    return (cola.filter(Q(creado__gt=actual.creado) | Q(creado=actual.creado, pk__gt=actual.pk)).first()
            or cola.first())


def _vista_archivo(archivo):
    """Lo que necesita la plantilla para mostrar un archivo: direccion y si es PDF."""
    if not archivo:
        return None
    return {'url': archivo.url, 'pdf': archivo.name.lower().endswith('.pdf')}


def _datos_pago(insc, user):
    from apps.socio.situacion import situacion_de
    costo = None
    if str(insc.formaPago).isdigit():
        costo = (EventoCosto.objects.filter(pk=insc.formaPago, evento=insc.eventoRelacionado)
                 .select_related('formaPago').first())
    # el monto "a abonar" lo manda el navegador del atleta: el que vale es el precio cargado en el evento
    precio = costo.precio if costo else insc.montoDebeAbonar
    sit = situacion_de(insc.persona)
    socio = sit.es_socio and sit.aprobado
    alertas = []
    if insc.montoAbonado < precio:
        alertas.append(f'Informó $ {precio - insc.montoAbonado:,} menos que el precio.'.replace(',', '.'))
    if costo and costo.asociado == '1' and not socio:
        alertas.append('Eligió el precio de asociado y hoy no tiene la asociación aprobada y vigente.')
    from apps.tesoreria.conciliacion import estado_del_pago, para_aprobaciones
    from apps.tesoreria.views import puede_cargar
    cuenta = estado_del_pago(insc)
    unir = para_aprobaciones(insc) if cuenta and puede_cargar(user) else None
    return {'costo': costo, 'precio': precio, 'socio': socio, 'alertas': alertas, 'cuenta': cuenta, 'unir': unir}


@hora_de_cordoba
@login_required
@solo_aprobadores
def ficha(request, pk):
    tipos = tipos_que_aprueba(request.user)
    elegidos, evento, reenviados, query = _filtros(request.GET, tipos)
    insc = get_object_or_404(Inscripcion.objects.select_related('persona', 'eventoRelacionado__tipo'), pk=pk,
                             eventoRelacionado__isnull=False)
    bloques = []
    for r in (insc.requisitos.filter(tipo__in=elegidos).exclude(estado=Requisito.NO_CORRESPONDE)
              .select_related('emmac', 'revisado_por').prefetch_related('cambios__usuario')):
        cambios = list(r.cambios.all())
        b = {'r': r, 'cambios': cambios, 'visto': cambios[0].pk if cambios else 0, 'motivos': MOTIVOS[r.tipo],
             'anterior': next((c for c in cambios if c.archivo_anterior), None)}
        if r.tipo == Requisito.CERTIFICADO:
            archivo = r.emmac.archivo if r.emmac else srv.archivo_real(insc.emmac_file)
        elif r.tipo == Requisito.PAGO:
            archivo, b['pago'] = srv.archivo_real(insc.comprobPago), _datos_pago(insc, request.user)
        else:
            archivo = r.archivo
        b['archivo'] = _vista_archivo(archivo)
        bloques.append(b)
    # lo que falta revisar, primero
    bloques.sort(key=lambda b: (not b['r'].a_revisar, b['r'].pk))
    p = insc.persona
    return render(request, 'requisitos/ficha.html', {
        'i': insc, 'p': p, 'bloques': bloques, 'query': query, 'tipos_certificado': Emmac.TIPOS,
        'solo_emmac': insc.eventoRelacionado.pide_certificado == Eventos.CERTIFICADO_EMMAC,
        'dni_url': p.fotoDni.url if p.fotoDni and p.fotoDni.name != 'foto Dni' else '',
        'solo_un_tipo': len(elegidos) < len(tipos),
        'siguiente': _siguiente(insc, elegidos, evento, reenviados), **_pestanias('cola', tipos)})


def _fecha(texto):
    """date, None si vino vacio; ValueError si no es una fecha."""
    return date.fromisoformat(texto) if texto else None


def datos_del_certificado(post):
    """Lo que corrigio quien revisa un certificado; ValueError si la fecha no es valida."""
    datos = {'vencimiento': _fecha(post.get('vencimiento'))}
    if post.get('tipo') in dict(Emmac.TIPOS):
        datos['tipo_certificado'] = post['tipo']
        datos['nombre_certificado'] = (post.get('nombre_tipo') or '').strip()
    return datos


@hora_de_cordoba
@login_required
@solo_aprobadores
@require_POST
def revisar(request, pk):
    tipos = tipos_que_aprueba(request.user)
    r = get_object_or_404(Requisito.objects.select_related('inscripcion__persona'), pk=pk, tipo__in=tipos,
                          inscripcion__isnull=False)
    insc = r.inscripcion
    elegidos, evento, reenviados, query = _filtros(request.POST, tipos)
    volver = _con_query(reverse('aprobaciones_ficha', args=[insc.pk]), query)
    ultimo = r.cambios.values_list('pk', flat=True).first() or 0
    if request.POST.get('visto') != str(ultimo):
        messages.warning(request, 'Este requisito cambió mientras lo mirabas (lo revisó otra persona o el atleta '
                                  'mandó algo nuevo). Miralo de nuevo.')
        return redirect(volver)
    datos = {}
    if r.tipo == Requisito.CERTIFICADO:
        try:
            datos = datos_del_certificado(request.POST)
        except ValueError:
            messages.error(request, 'La fecha de vencimiento no es válida.')
            return redirect(volver)
    try:
        if request.POST.get('accion') == 'aprobar':
            srv.aprobar(r, request.user, nota=request.POST.get('nota'), **datos)
        elif request.POST.get('accion') == 'rechazar':
            if r.tipo == Requisito.CERTIFICADO:
                datos['solo_este_evento'] = request.POST.get('solo_este_evento') == '1'
            avisar = quiere_avisar(request.POST)
            srv.rechazar(r, request.user, request.POST.get('motivo'), avisar=avisar, **datos)
            if not avisar:
                messages.success(request, f'{insc.persona.last_name}, {insc.persona.first_name}: rechazado sin avisarle.')
        elif request.POST.get('accion') == 'avisar':
            if srv.avisar(r, request.user):
                messages.success(request, 'Listo: se le avisa en su cuenta y por email.')
            return redirect(volver)
        else:
            return redirect(volver)
    except srv.ErrorRequisito as e:
        messages.error(request, str(e))
        return redirect(volver)
    if insc.requisitos.filter(tipo__in=elegidos, estado__in=Requisito.A_REVISAR).exists():
        return redirect(volver)                                  # le queda algo por revisar: sigue en la misma ficha
    if request.POST.get('sola') == '1':                          # se abrio desde otra lista para ver solo esta
        messages.success(request, f'Listo: {insc.persona.last_name}, {insc.persona.first_name}.')
        return redirect('aprobaciones')
    siguiente = _siguiente(insc, elegidos, evento, reenviados)
    if siguiente:
        return redirect(_con_query(reverse('aprobaciones_ficha', args=[siguiente.pk]), query))
    messages.success(request, 'Listo: no queda nada por revisar en esta lista.')
    return redirect(_con_query(reverse('aprobaciones'), query))


@hora_de_cordoba
@login_required
@solo_aprobadores
def esperando(request):
    tipos = tipos_que_aprueba(request.user)
    ahora = timezone.now()
    filas = [{'r': r, 'dias': (ahora - r.revisado_en).days if r.revisado_en else None} for r in srv.esperando(tipos)]
    return render(request, 'requisitos/esperando.html', {'filas': filas, **_pestanias('esperando', tipos)})


@hora_de_cordoba
@login_required
@solo_aprobador_general
def corregir_certificado(request):
    """Cambiar el vencimiento o el tipo de un certificado, aunque ya este verificado. Queda en el historial."""
    q = (request.GET.get('q') or '').strip()
    if request.method == 'POST':
        e = get_object_or_404(Emmac.objects.select_related('persona'), pk=request.POST.get('certificado'))
        volver = _con_query(reverse('aprobaciones_certificados'), urlencode({'q': request.POST.get('q') or ''}))
        if request.POST.get('accion') == 'quitar':
            try:
                if srv_emmac.quitar_verificacion(e, request.user, request.POST.get('motivo')):
                    messages.success(request, f'Se quitó la verificación del certificado de {e.persona.last_name}, '
                                              f'{e.persona.first_name}: vuelve a "Certificados".')
            except ValueError:
                messages.error(request, 'Para quitar la verificación hace falta escribir el motivo.')
            return redirect(volver)
        motivo = (request.POST.get('motivo') or '').strip()
        try:
            vence = _fecha(request.POST.get('vencimiento'))
        except ValueError:
            vence = None
        tipo = request.POST.get('tipo')
        if not vence or not motivo or tipo not in dict(Emmac.TIPOS):
            messages.error(request, 'Hacen falta el vencimiento y el motivo del cambio.')
            return redirect(volver)
        nombre = '' if tipo == Emmac.TIPO_EMMAC else (request.POST.get('nombre_tipo') or '').strip()[:60]
        cambios = srv_emmac.actualizar(e, usuario=request.user, motivo=motivo[:200], vencimiento=vence, tipo=tipo,
                                       nombre_tipo=nombre)
        if cambios:
            messages.success(request, f'Certificado de {e.persona.last_name}, {e.persona.first_name} corregido.')
        else:
            messages.info(request, 'No había nada para cambiar.')
        return redirect(volver)
    personas = []
    if len(q) >= 3:
        filtro = Q()
        for palabra in q.split():
            filtro &= (Q(last_name__icontains=palabra) | Q(first_name__icontains=palabra) | Q(dni__startswith=palabra))
        personas = list(Persona.objects.filter(filtro, emmacs__isnull=False).distinct()
                        .prefetch_related('emmacs__verificado_por', 'emmacs__cambios__usuario')
                        .order_by('last_name', 'first_name')[:15])
    return render(request, 'requisitos/corregir.html', {
        'q': q, 'personas': personas, 'tipos_certificado': Emmac.TIPOS,
        **_pestanias('corregir', tipos_que_aprueba(request.user))})


@never_cache
def reenviar(request, token):
    """La abre el atleta desde el email. Muestra lo minimo: nombre, evento y motivo."""
    r = srv.requisito_del_link(token)
    if r is None:
        return render(request, 'requisitos/reenviar.html', {'invalido': True}, status=404)
    contexto = {'r': r, 'evento': r.inscripcion.eventoRelacionado if r.inscripcion_id else None, 'persona': r.persona,
                'abierto': srv.se_puede_reenviar(r)}
    if contexto['abierto'] and request.method == 'POST' and request.GET.get('leer') and r.tipo == Requisito.PAGO and r.asociado_id:
        from apps.socio.views import respuesta_lectura
        return respuesta_lectura(request.FILES.get('archivo'))      # completa importe y fecha al elegir el comprobante
    if contexto['abierto']:
        form = form_de_reenvio(r, request.POST or None, request.FILES or None)
        if request.method == 'POST' and form.is_valid():
            srv.reenviar(r, form.cleaned_data)
            return redirect(request.path)               # la pagina ahora dice "ya lo recibimos"
        contexto['form'] = form
        if r.tipo == Requisito.CERTIFICADO:
            from apps.socio.views_emmac import datos_js
            contexto.update(datos_js(r.persona))
            contexto['emmac_nacimiento'] = ''           # la pagina es publica: no se expone la fecha de nacimiento
    return render(request, 'requisitos/reenviar.html', contexto)
