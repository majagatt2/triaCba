"""
Carga inicial (provisoria, pedida por Mariano el 20/12/2026): los atletas de los eventos ya corridos desde el 17/10/2026, sin
repetir, para mirar el certificado que presentaron, ponerle la emision y dejarlo verificado.

- /aprobaciones/carga/            lista con el avance
- /aprobaciones/carga/<inscripcion>/ el certificado al lado de los datos, "Verificar y seguir"

No manda emails ni avisos. El certificado queda en el historial con la fecha en que se presento: asi uno viejo
no pasa adelante de un EMMAC cargado despues.
"""
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse

from apps.inscripcion.models import Eventos, Inscripcion, hoy_cordoba
from apps.requisitos.permisos import hora_de_cordoba, solo_aprobador_general, tipos_que_aprueba
from apps.requisitos.servicio import archivo_real
from apps.requisitos.views import _pestanias, _vista_archivo
from apps.socio import emmac as srv
from apps.socio.forms import validar_certificado
from apps.socio.models import Emmac
from apps.socio.views_emmac import datos_js

# Mariano, 22/12/2026: todos los eventos de la temporada ya corridos, desde el 17/10/2026 inclusive.
DESDE = date(2026, 10, 17)


def ultimos_eventos():
    return list(Eventos.objects.filter(fechaEvento__gte=DESDE, fechaEvento__lte=hoy_cordoba(), inscripcion__isnull=False)
                .distinct().order_by('-fechaEvento', '-pk'))


def proximos_eventos():
    return list(Eventos.objects.filter(fechaEvento__gt=hoy_cordoba(), inscripcion__isnull=False)
                .distinct().order_by('fechaEvento', 'pk'))


def _grupo(datos):
    """('proximos', eventos) o ('', los tres ultimos)."""
    if datos.get('grupo') == 'proximos':
        return 'proximos', proximos_eventos()
    return '', ultimos_eventos()


def atletas(eventos):
    """Una fila por atleta (id = su inscripcion mas nueva: la clave de Persona es el CUIL y no va en la
    direccion): sus archivos (el mas nuevo primero) y si ya esta resuelto."""
    hoy = hoy_cordoba()
    filas = {}
    for i in (Inscripcion.objects.filter(eventoRelacionado__in=eventos).select_related('persona', 'eventoRelacionado')
              .prefetch_related('persona__emmacs').order_by('-eventoRelacionado__fechaEvento', '-pk')):
        f = filas.setdefault(i.persona_id, {'id': i.pk, 'p': i.persona, 'inscripciones': [], 'archivos': []})
        f['inscripciones'].append(i)
        archivo = archivo_real(i.emmac_file)
        if archivo and archivo.name not in [a.emmac_file.name for a in f['archivos']]:
            f['archivos'].append(i)
    for f in filas.values():
        nombres = {i.emmac_file.name for i in f['archivos']}
        verificados = [e for e in f['p'].emmacs.all() if e.verificado and not e.rechazado
                       and (e.vencimiento >= hoy or (e.archivo and e.archivo.name in nombres))]
        f['verificado'] = max(verificados, key=lambda e: e.vencimiento, default=None)
        f['estado'] = 'listo' if f['verificado'] else ('pendiente' if f['archivos'] else 'sin_archivo')
    return sorted(filas.values(), key=lambda f: ((f['p'].last_name or '').lower(), (f['p'].first_name or '').lower(),
                                                 f['p'].pk))


def _siguiente(filas, pk):
    """El proximo pendiente despues de este en la lista (al terminar, vuelve al primero)."""
    n = next((k for k, f in enumerate(filas) if f['id'] == pk), -1)
    return next((f for f in filas[n + 1:] + filas[:max(n, 0)] if f['estado'] == 'pendiente'), None)


@hora_de_cordoba
@login_required
@solo_aprobador_general
def lista(request):
    grupo, eventos = _grupo(request.GET)
    filas = atletas(eventos)
    cuenta = {c: sum(1 for f in filas if f['estado'] == c) for c in ('pendiente', 'listo', 'sin_archivo')}
    ver = request.GET.get('ver') if request.GET.get('ver') in cuenta else ''
    return render(request, 'requisitos/carga_lista.html', {
        'grupo': grupo, 'q_grupo': '?grupo=proximos' if grupo else '',
        'eventos': eventos, 'filas': [f for f in filas if not ver or f['estado'] == ver], 'ver': ver, 'cuenta': cuenta,
        'total': len(filas), 'primero': next((f for f in filas if f['estado'] == 'pendiente'), None),
        **_pestanias('carga', tipos_que_aprueba(request.user))})


def _fecha(texto):
    try:
        return date.fromisoformat(texto or '')
    except ValueError:
        return None


@transaction.atomic
def _guardar(insc, usuario, tipo, nombre, emision, vence, nota=''):
    """Si ese archivo ya esta en el historial lo corrige; si no, lo agrega. En los dos casos queda verificado."""
    archivo = insc.emmac_file.name
    from apps.requisitos.servicio import con_nota
    motivo = con_nota('Carga inicial: revisado contra el certificado', nota)
    e = insc.persona.emmacs.filter(archivo=archivo).order_by('-registrado', '-pk').first()
    if e is None:
        e = srv.registrar(insc.persona, vence, usuario=usuario, origen=Emmac.ORIGEN_ATLETA, fecha_emision=emision,
                          fuente=Emmac.FUENTE_MANUAL if tipo == Emmac.TIPO_EMMAC else Emmac.FUENTE_ANIO,
                          archivo=archivo, tipo=tipo, nombre_tipo=nombre, motivo=motivo, registrado=insc.creado,
                          detalle_origen=f'Inscripción: {insc.eventoRelacionado}'[:80])
    else:
        srv.actualizar(e, usuario=usuario, motivo=motivo, fecha_emision=emision)
    srv.verificar(e, usuario, motivo=motivo, vencimiento=vence, tipo=tipo, nombre_tipo=nombre, avisar=False)


@hora_de_cordoba
@login_required
@solo_aprobador_general
def ficha(request, pk):
    grupo, eventos = _grupo(request.GET)
    q_grupo = '?grupo=proximos' if grupo else ''
    filas = atletas(eventos)
    fila = next((f for f in filas if f['id'] == pk), None)
    if fila is None:
        return redirect('carga_inicial')
    siguiente = _siguiente(filas, pk)
    elegido = request.POST.get('inscripcion') or request.GET.get('archivo')
    insc = next((i for i in fila['archivos'] if str(i.pk) == elegido), fila['archivos'][0] if fila['archivos'] else None)
    e = next((c for c in fila['p'].emmacs.all() if insc and c.archivo and c.archivo.name == insc.emmac_file.name), None)
    datos = {'tipo': e.tipo if e else Emmac.TIPO_EMMAC, 'nombre_tipo': e.nombre_tipo if e else '',
             'emision': e.fecha_emision if e else None, 'vencimiento': e.vencimiento if e else None}
    errores = {}
    aqui = reverse('carga_inicial_ficha', args=[pk]) + q_grupo
    if request.method == 'POST' and insc and request.POST.get('accion') == 'quitar':
        if e and e.verificado:
            try:
                srv.quitar_verificacion(e, request.user, request.POST.get('motivo'))
                messages.success(request, 'Se quitó la verificación: el certificado vuelve a quedar pendiente.')
            except ValueError:
                messages.error(request, 'Para quitar la verificación hace falta escribir el motivo.')
        return redirect(aqui)
    if request.method == 'POST' and insc:
        datos = {'tipo': request.POST.get('tipo') if request.POST.get('tipo') in dict(Emmac.TIPOS) else Emmac.TIPO_EMMAC,
                 'nombre_tipo': (request.POST.get('nombre_tipo') or '').strip()[:60],
                 'emision': _fecha(request.POST.get('emision')), 'vencimiento': _fecha(request.POST.get('vencimiento'))}
        # un certificado que hoy ya vencio tambien se carga: queda en el historial
        errores = validar_certificado(datos, hoy_cordoba(), vencido_ok=True)
        if not errores:
            ya = bool(e and e.verificado)
            _guardar(insc, request.user, datos['tipo'], datos['nombre_tipo'], datos['emision'], datos['vencimiento'],
                     request.POST.get('nota'))
            if ya:                                   # era una correccion: se queda en la ficha
                messages.success(request, 'Corrección guardada. Sigue verificado.')
                return redirect(aqui)
            if siguiente:
                return redirect(reverse('carga_inicial_ficha', args=[siguiente['id']]) + q_grupo)
            messages.success(request, 'Listo: no quedan certificados pendientes en estos eventos.')
            return redirect(reverse('carga_inicial') + q_grupo)
    return render(request, 'requisitos/carga_ficha.html', {
        'cert': e, 'ultima': srv.ultima_verificacion(e) if e and e.verificado else None,
        'grupo': grupo, 'q_grupo': q_grupo, 'f': fila, 'p': fila['p'], 'insc': insc, 'archivo': _vista_archivo(insc.emmac_file) if insc else None,
        'datos': datos, 'errores': errores, 'siguiente': siguiente, 'tipos_certificado': Emmac.TIPOS,
        'pendientes': sum(1 for x in filas if x['estado'] == 'pendiente'),
        **datos_js(fila['p']), **_pestanias('carga', tipos_que_aprueba(request.user))})
