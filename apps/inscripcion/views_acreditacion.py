"""
Pantalla de acreditacion para la mesa del evento (sin entrar al Admin).

- /inscripcion/acreditacion/            el proximo evento (un evento sale de aca al dia siguiente de su fecha)
- /inscripcion/acreditacion/<evento>/   buscar atleta (DNI, apellido, nombre o Nº corredor),
                                         ver su ficha y acreditarlo

Pueden entrar el staff y los usuarios del grupo "Acreditador" (se crea en el Admin, en
Grupos, y se le agrega a cada voluntario de la mesa). Usa el mismo campo "Acreditado" del
Admin, asi que se puede acreditar desde los dos lados.

QR (22/12/2026, ver qr.py): "Escanear" lee con la camara el QR del atleta y abre su ficha; el boton al lado
del Nº lee el sticker del numero. El campo de busqueda tambien recibe lo que "escribe" un lector USB.
Solo se acreditan inscripciones aprobadas. "Corregir datos" (ver correcciones.py) cambia modalidad, distancia,
categoria, bici, etc. en el momento y deja anotado quien y que.
"""
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth.decorators import login_required, user_passes_test
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from urllib.parse import urlencode
from apps.inscripcion.resultados import temporada_atleta

from apps.inscripcion import qr
from apps.inscripcion.correcciones import ErrorCorreccion, corregir, opciones
from apps.inscripcion.models import Eventos, Inscripcion, hoy_cordoba

GRUPO_ACREDITADOR = 'Acreditador'
ZONA = ZoneInfo('America/Argentina/Cordoba')
DIAS_DESPUES = 30   # se muestran la proxima fecha (falte lo que falte) y las que haya dentro de 30 dias
MAX_ANTERIORES = 6  # con ?anteriores=1 (solo staff): las ultimas que ya pasaron
MAX_RESULTADOS = 30


def puede_acreditar(user):
    return user.is_authenticated and (
        user.is_staff or user.groups.filter(name=GRUPO_ACREDITADOR).exists())


solo_acreditadores = user_passes_test(puede_acreditar)


def base_para(user):
    """El staff ve la pantalla con el menu de Administracion; los voluntarios de la mesa, con el suyo."""
    return 'base/index2.html' if user.is_staff else 'base/index3.html'


def _archivo_cargado(archivo, default):
    """True si el FileField tiene un archivo real (no el valor por defecto del modelo)."""
    nombre = getattr(archivo, 'name', '') or ''
    return bool(nombre) and nombre != default


def federado(persona, fecha):
    """Situacion de federado (= asociado activo) el dia del evento, con el periodo del carnet.
    estado: 'si' | 'pendiente' (carnet cargado, sin activar) | 'vencido' | 'no' (nunca se asocio)."""
    from apps.socio.situacion import situacion_de
    s = situacion_de(persona, fecha)
    if not s.actual:
        return {'estado': 'no'}
    desde, hasta = s.actual.inicio_periodo, s.vencimiento
    if desde > fecha:                       # el unico carnet empieza despues del evento
        return {'estado': 'no'}
    estado = 'vencido' if not s.es_socio else 'si' if s.aprobado else 'pendiente'
    return {'estado': estado, 'desde': desde, 'hasta': hasta}


def ficha(inscripcion):
    """Lo que la mesa necesita controlar de una inscripcion."""
    p = inscripcion.persona
    edad = inscripcion.get_edad
    alertas = []
    pago_ok = inscripcion.confirm_pago
    if not pago_ok:
        falta = [f'{r.get_tipo_display()}: {r.get_estado_display().lower()}' + (f' ({r.motivo})' if r.motivo else '')
                 for r in inscripcion.requisitos.exclude(estado__in=['aprobado', 'no_corresponde'])]
        alertas.append('Inscripción NO aprobada. ' + ('Falta: ' + ' · '.join(falta) + '.' if falta
                                                      else 'Falta revisar pago, certificado y datos.'))
    # EMMAC (18/12/2026): manda el historial de la persona (lo que subio en su cuenta o en la inscripcion).
    # Si no tiene uno vigente el dia del evento, vale el archivo de la inscripcion salvo que se haya rechazado.
    # Para los eventos sirve cualquier certificado, salvo que el evento pida solo EMMAC (20/12/2026).
    from apps.socio.emmac import certificado_para
    evento = inscripcion.eventoRelacionado
    fecha = evento.fechaEvento
    pide_certificado = evento.pide_certificado != Eventos.CERTIFICADO_NO
    solo_emmac = evento.pide_certificado == Eventos.CERTIFICADO_EMMAC
    emmac = certificado_para(p, fecha, solo_emmac)
    if emmac is None:                       # ninguno vigente ese dia: el ultimo, para decir cuando vencio
        anteriores = p.emmacs.filter(rechazado_en__isnull=True)
        emmac = (anteriores.filter(tipo='emmac') if solo_emmac else anteriores).order_by('-registrado', '-id').first()
    emmac_ok = bool(emmac and emmac.vencimiento >= fecha)
    archivo_insc = _archivo_cargado(inscripcion.emmac_file, 'emmac_file')
    if archivo_insc:
        rechazados = set(p.emmacs.filter(rechazado_en__isnull=False).values_list('archivo', flat=True))
        archivo_insc = inscripcion.emmac_file.name not in rechazados
    certificado_ok = emmac_ok or (archivo_insc and emmac is None)
    if emmac_ok and emmac.archivo:
        certificado_url = emmac.archivo.url
    elif archivo_insc:
        certificado_url = inscripcion.emmac_file.url
    else:
        certificado_url = ''
    if not pide_certificado:
        certificado_ok = True
    elif not certificado_ok:
        if emmac and not emmac_ok:
            alertas.append(f'El {emmac.etiqueta} venció el {emmac.vencimiento:%d/%m/%Y}: tiene que subir uno nuevo.')
        else:
            alertas.append('Falta certificado médico / EMMAC.')
    elif emmac_ok and emmac.pendiente:
        alertas.append(f'{emmac.etiqueta} declarado por el atleta, todavía sin verificar.')
    ultimo_rechazo = p.emmacs.filter(rechazado_en__isnull=False).order_by('-rechazado_en').first()
    if pide_certificado and ultimo_rechazo and (not emmac or ultimo_rechazo.registrado > emmac.registrado):
        alertas.append(f'{ultimo_rechazo.etiqueta} rechazado: {ultimo_rechazo.motivo_rechazo}')
    menor = edad < 18
    if menor and not (inscripcion.responsable_tutor and inscripcion.telefono_responsable):
        alertas.append('Es menor y faltan datos del responsable.')
    acreditado_en = (timezone.localtime(inscripcion.acreditado_en, ZONA)
                     if inscripcion.acreditado_en else None)
    return {
        'i': inscripcion,
        'p': p,
        'edad': edad,
        'menor': menor,
        'pago_ok': pago_ok,
        'pide_certificado': pide_certificado,
        'certificado_ok': certificado_ok,
        'certificado_url': certificado_url,
        'emmac': emmac if emmac_ok else None,
        'dni_url': p.fotoDni.url if _archivo_cargado(p.fotoDni, 'foto Dni') else '',
        'comprobante_url': (inscripcion.comprobPago.url
                            if _archivo_cargado(inscripcion.comprobPago, 'media/pagos/sin_costo.jpg') else ''),
        'alertas': alertas,
        'federado': federado(p, fecha),
        'acreditado_en': acreditado_en,
        'temporada': temporada_atleta(p, inscripcion.eventoRelacionado),
    }


@login_required
@solo_acreditadores
def acreditacion_inicio(request):
    hoy = hoy_cordoba()
    ver_anteriores = request.user.is_staff and request.GET.get('anteriores') == '1'
    if ver_anteriores:
        eventos = Eventos.objects.filter(fechaEvento__lt=hoy)
    else:
        proxima = (Eventos.objects.filter(fechaEvento__gte=hoy).order_by('fechaEvento')
                   .values_list('fechaEvento', flat=True).first()) or hoy
        eventos = Eventos.objects.filter(fechaEvento__gte=hoy,
                                         fechaEvento__lte=max(proxima, hoy + timedelta(days=DIAS_DESPUES)))
    eventos = (eventos.select_related('tipo')
               .annotate(n_inscriptos=Count('inscripcion'),
                         n_aprobados=Count('inscripcion', filter=Q(inscripcion__confirm_pago=True)),
                         n_acreditados=Count('inscripcion', filter=Q(inscripcion__acreditacion=True)))
               .order_by('-fechaEvento' if ver_anteriores else 'fechaEvento', 'nombreEvento'))
    if ver_anteriores:
        eventos = eventos[:MAX_ANTERIORES]
    return render(request, 'inscripcion/acreditacion/inicio.html',
                  {'eventos': eventos, 'hoy': hoy, 'ver_anteriores': ver_anteriores, 'base_acreditacion': base_para(request.user)})


def _buscar(evento, q):
    base = (Inscripcion.objects.filter(eventoRelacionado=evento)
            .select_related('persona'))
    q = (q or '').strip()
    if not q:
        return base.none()
    leida = qr.inscripcion_del_qr(q)            # lector USB de QR
    if leida:
        return base.filter(pk=leida.pk)
    if q.isdigit():
        # DNI exacto o Nº de corredor exacto primero (lo normal en la mesa); si no hay, DNI parcial
        exactos = base.filter(Q(persona__dni=q) | Q(numero=int(q)))
        if exactos.exists():
            return exactos.order_by('persona__last_name')
        return base.filter(persona__dni__icontains=q).order_by('persona__last_name')
    filtro = Q()
    for palabra in q.split():
        filtro &= Q(persona__last_name__icontains=palabra) | Q(persona__first_name__icontains=palabra)
    return base.filter(filtro).order_by('persona__last_name', 'persona__first_name')


def _resumen(evento):
    filas = (Inscripcion.objects.filter(eventoRelacionado=evento)
             .values('modalidad')
             .annotate(total=Count('id'),
                       aprobados=Count('id', filter=Q(confirm_pago=True)),
                       acreditados=Count('id', filter=Q(acreditacion=True)))
             .order_by('modalidad'))
    filas = list(filas)
    total = {
        'total': sum(f['total'] for f in filas),
        'aprobados': sum(f['aprobados'] for f in filas),
        'acreditados': sum(f['acreditados'] for f in filas),
    }
    return filas, total


def _numero_repetido(inscripcion, numero):
    if not numero:
        return None
    return (Inscripcion.objects
            .filter(eventoRelacionado=inscripcion.eventoRelacionado, numero=numero)
            .exclude(pk=inscripcion.pk).select_related('persona').first())


def _avisar(request, tipo, texto):
    """Aviso que se muestra arriba de la pantalla (no se usa el sistema de mensajes de Django
    porque la plantilla base lo muestra como ventana emergente, y en la mesa molesta)."""
    request.session['acreditacion_aviso'] = {'tipo': tipo, 'texto': texto}


LISTAS = {
    'pendientes': ('Para acreditar', Q(confirm_pago=True, acreditacion=False)),
    'acreditados': ('Acreditados', Q(acreditacion=True)),
    'sinaprobar': ('Sin aprobar', Q(confirm_pago=False, acreditacion=False)),
    'todos': ('Todos', Q()),
}


def _listado(evento, ver, modalidad):
    """Listado completo del evento para el control visual en la mesa (ordenado por apellido)."""
    base = Inscripcion.objects.filter(eventoRelacionado=evento)
    if modalidad:
        base = base.filter(modalidad=modalidad)
    filtros = [{'clave': k, 'nombre': n, 'cantidad': base.filter(f).count()} for k, (n, f) in LISTAS.items()]
    filas = (base.filter(LISTAS[ver][1]).select_related('persona')
             .order_by('persona__last_name', 'persona__first_name'))
    return filtros, filas


def _url_volver(url_evento, datos, insc_pk=None):
    """Despues de acreditar, volver al listado (con el mismo filtro y en la misma fila) si se vino de ahi."""
    ver = datos.get('ver')
    if ver not in LISTAS:
        return url_evento
    params = {'ver': ver}
    if datos.get('mod'):
        params['mod'] = datos['mod']
    return f'{url_evento}?{urlencode(params)}' + (f'#i{insc_pk}' if insc_pk else '')


def _entero(valor):
    valor = (valor or '').strip()
    return int(valor) if valor.isdigit() else None


@login_required
@solo_acreditadores
def acreditacion_evento(request, pk):
    evento = get_object_or_404(Eventos.objects.select_related('tipo'), pk=pk)
    url_evento = reverse('acreditacion_evento', args=[evento.pk])

    if request.method == 'POST':
        insc = get_object_or_404(Inscripcion.objects.select_related('persona'),
                                 pk=request.POST.get('inscripcion'), eventoRelacionado=evento)
        nombre = f'{insc.persona.last_name}, {insc.persona.first_name}'
        accion = request.POST.get('accion')
        volver = f'{url_evento}?id={insc.pk}'
        if request.POST.get('ver') in LISTAS:
            volver += '&' + urlencode({k: request.POST[k] for k in ('ver', 'mod') if request.POST.get(k)})
        if accion == 'corregir':
            try:
                texto = corregir(insc, request.POST, request.user)
            except ErrorCorreccion as e:
                _avisar(request, 'error', f'No se guardó. {e}')
            else:
                _avisar(request, 'ok' if texto else 'aviso', texto or 'No había nada para cambiar.')
            return redirect(volver)
        if accion == 'acreditar' and not insc.confirm_pago:
            _avisar(request, 'error', f'La inscripción de {nombre} no está aprobada: primero hay que aprobarla.')
            return redirect(volver)
        if accion == 'acreditar':
            numero = _entero(request.POST.get('numero'))
            chip = _entero(request.POST.get('chip'))
            otro = _numero_repetido(insc, numero)
            if otro:
                _avisar(request, 'error', f'El Nº {numero} ya lo tiene {otro.persona.last_name}, '
                                        f'{otro.persona.first_name}. No se acreditó.')
                return redirect(volver)
            sticker = qr.leer_sticker(request.POST.get('sticker'))      # si el Nº se leyo del sticker
            error = sticker and sticker['numero'] == numero and qr.error_sticker(sticker, insc.eventoRelacionado)
            if error:
                _avisar(request, 'error', f'No se acreditó. {error}')
                return redirect(volver)
            insc.numero = numero or 0
            insc.numero_chip = chip or 0
            insc.juego_stickers = sticker['juego'] if sticker and sticker['numero'] == numero else ''
            insc.acreditacion = True
            insc.acreditado_en = timezone.now()
            insc.acreditado_por = request.user
            insc.save(update_fields=['numero', 'numero_chip', 'juego_stickers', 'acreditacion',
                                     'acreditado_en', 'acreditado_por'])
            _avisar(request, 'ok', f'✔ {nombre} acreditado/a' + (f' con el Nº {numero}.' if numero else '.'))
            return redirect(_url_volver(url_evento, request.POST, insc.pk))
        if accion == 'aprobar':
            # solo Alejandro (grupo Aprobador): aprueba juntos todos los requisitos que falten
            from apps.requisitos.permisos import aprueba_todo
            from apps.requisitos.servicio import ErrorRequisito, aprobar_todo
            if not aprueba_todo(request.user):
                _avisar(request, 'error', 'No tenés permiso para aprobar inscripciones.')
                return redirect(volver)
            try:
                aprobar_todo(insc, request.user)
            except ErrorRequisito as e:
                _avisar(request, 'error', f'No se aprobó. {e}')
                return redirect(volver)
            _avisar(request, 'ok', f'Inscripción de {nombre} aprobada. Ya se puede acreditar.')
            return redirect(volver)
        if accion == 'deshacer':
            insc.acreditacion = False
            insc.acreditado_en = None
            insc.acreditado_por = None
            insc.save(update_fields=['acreditacion', 'acreditado_en', 'acreditado_por'])
            _avisar(request, 'aviso', f'Se quitó la acreditación de {nombre}.')
            return redirect(volver)
        return redirect(url_evento)

    q = request.GET.get('q', '')
    ver = request.GET.get('ver', '')
    ver = ver if ver in LISTAS else ''
    mod = request.GET.get('mod', '')
    elegida = None
    resultados = []
    if request.GET.get('id'):
        elegida = (Inscripcion.objects.filter(eventoRelacionado=evento, pk=request.GET['id'])
                   .select_related('persona', 'acreditado_por').first())
    elif q:
        resultados = list(_buscar(evento, q)[:MAX_RESULTADOS + 1])
        if len(resultados) == 1:
            elegida = resultados[0]
            resultados = []

    filas, total = _resumen(evento)
    filtros, listado = (_listado(evento, ver, mod) if ver and not elegida else ([], []))
    contexto = {
        'ver': ver,
        'mod': mod,
        'filtros': filtros,
        'listado': listado,
        'modalidades': [f['modalidad'] for f in filas],
        'url_lista': _url_volver(url_evento, {'ver': ver, 'mod': mod}) if ver else '',
        'aviso': request.session.pop('acreditacion_aviso', None),
        'evento': evento,
        'q': q,
        'resultados': resultados[:MAX_RESULTADOS],
        'hay_mas': len(resultados) > MAX_RESULTADOS,
        'ficha': ficha(elegida) if elegida else None,
        'opciones': opciones(evento) if elegida else None,
        'cambios': elegida.cambios.select_related('usuario')[:10] if elegida else [],
        'resumen': filas,
        'total': total,
        'base_acreditacion': base_para(request.user),
    }
    return render(request, 'inscripcion/acreditacion/evento.html', contexto)


@login_required
@solo_acreditadores
@require_POST
def acreditacion_leer_qr(request, pk):
    """Lo que leyo la camara: {'ir': url de la ficha} o {'error': texto}."""
    evento = get_object_or_404(Eventos, pk=pk)
    texto = request.POST.get('texto', '')[:300]
    url = reverse('acreditacion_evento', args=[evento.pk])
    sticker = qr.leer_sticker(texto)
    if sticker:
        error = qr.error_sticker(sticker, evento)
        if error:
            return JsonResponse({'error': error})
        i = Inscripcion.objects.filter(eventoRelacionado=evento, numero=sticker['numero'], acreditacion=True).first()
        if i and i.juego_stickers not in ('', sticker['juego']):
            return JsonResponse({'error': f'El Nº {sticker["numero"]} se entregó con otro juego de stickers: '
                                          f'este es de otra tanda. Revisá los stickers del atleta.'})
        if i:
            return JsonResponse({'ir': f'{url}?id={i.pk}'})
        return JsonResponse({'error': f'Es el sticker del Nº {sticker["numero"]}, todavía sin entregar. Leé el QR del atleta.'})
    i = qr.inscripcion_del_qr(texto)
    if i is None:
        return JsonResponse({'error': 'Ese QR no es de una inscripción. Pedile el que recibió por email o buscalo por DNI.'})
    if i.eventoRelacionado_id != evento.pk:
        e = i.eventoRelacionado
        return JsonResponse({'error': f'{i.persona.first_name} {i.persona.last_name}: ese QR es de otro evento '
                                      f'({e.nombreEvento}, {e.fechaEvento:%d/%m/%Y}).'})
    return JsonResponse({'ir': f'{url}?id={i.pk}'})


def qr_abierto(request, token):
    """Alguien leyo el QR con la camara comun: si es de la mesa, va a la ficha; si no, una pagina sin datos."""
    i = qr.inscripcion_del_qr(f'/qr/{token}/')
    if i and puede_acreditar(request.user):
        return redirect(reverse('acreditacion_evento', args=[i.eventoRelacionado_id]) + f'?id={i.pk}')
    return render(request, 'inscripcion/qr_abierto.html', {'valido': bool(i)}, status=200 if i else 404)


def sticker_abierto(request, codigo):
    """Alguien leyo un sticker con la camara comun: solo el numero, sin decir de quien es."""
    s = qr.leer_sticker(f'/n/{codigo}/')
    return render(request, 'inscripcion/qr_abierto.html', {'valido': bool(s), 'numero': s and s['numero']}, status=200 if s else 404)
