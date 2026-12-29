"""
Inicio del staff y ficha de la persona (22/12/2026, triacba/flujo-de-trabajo.md).

- /registro/hoy/                   lo que hay para hacer, segun los permisos de cada uno; cada numero lleva a la pantalla
- /registro/personas/buscar/?q=    buscador de personas
- /registro/persona/<cuil>/        todo lo de una persona en un solo lugar (?panel=1: solo el contenido, para el costado)

La ficha es para consultar: aprobar, rechazar o corregir se sigue haciendo en su pantalla.
"""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.avisos.models import EmailEnviado, NotaPersona
from apps.inscripcion.models import Eventos, Inscripcion, hoy_cordoba
from apps.requisitos import asociados as altas
from apps.requisitos import servicio as req
from apps.requisitos.models import Requisito
from apps.requisitos.permisos import aprueba_algo, aprueba_todo, hora_de_cordoba, tipos_que_aprueba
from apps.usuarios.models import Persona

DIAS_EVENTOS = 60
LISTOS = {'condiciones': 'cambios de condición', 'inscripciones': 'inscripciones', 'certificados': 'certificados', 'esperando': 'correcciones de los atletas', 'altas': 'altas de asociados',
          'vencen': 'renovaciones del mes', 'sin_unir': 'ingresos', 'no_aparecen': 'pagos informados', 'nacion': 'Banco Nación',
          'cola': 'emails masivos', 'fallados': 'emails automáticos'}


def _tesoreria(user, cargar=False):
    """Como tesoreria.views.puede_ver / puede_cargar, sin una consulta por cada vez que se pregunta."""
    from apps.requisitos.permisos import grupos_de
    from apps.tesoreria.views import GRUPO_CARGA, GRUPO_LECTURA
    grupos = {GRUPO_CARGA} if cargar else {GRUPO_CARGA, GRUPO_LECTURA}
    return user.is_authenticated and (user.is_staff or bool(grupos & grupos_de(user)))


def puede_ver_ficha(user):
    return user.is_authenticated and (user.is_staff or aprueba_algo(user) or _tesoreria(user))


def ve_salud(user):
    """Los certificados medicos son datos de salud: quien aprueba solo pagos (Guada) no los ve, aunque sea staff."""
    return aprueba_todo(user) or (user.is_staff and not aprueba_algo(user))


solo_ficha = user_passes_test(puede_ver_ficha)


# ------------------------------------------------------------------------------------------------ hoy

def _tarea(clave, numero, titulo, enlace, detalle='', icono='bi-dot', urgente=False):
    return {'clave': clave, 'n': numero, 'titulo': titulo, 'enlace': enlace, 'detalle': detalle, 'icono': icono, 'urgente': urgente,
            'ventana': enlace.startswith(reverse('admin:index'))}      # el Admin se abre encima, para no salir de Hoy


def _plural(n, uno, varios):
    return uno if n == 1 else varios


def _aprobaciones(user):
    tipos = tipos_que_aprueba(user)
    if not tipos:
        return []
    e = req.estadisticas(tipos)
    detalle = ' · '.join(f'{t["nombre"]}: {t["cantidad"]}' for t in e['por_tipo'] if t['cantidad'])
    if e['reenviados']:
        detalle += f' · {e["reenviados"]} {_plural(e["reenviados"], "reenviada", "reenviadas")} por el atleta'
    t = [_tarea('inscripciones', e['inscripciones'], 'Inscripciones para revisar', reverse('aprobaciones'), detalle, 'bi-clipboard-check-fill')]
    en_cola = list(altas.cola(tipos))
    n_esperando = altas.esperando(tipos).values('asociado').distinct().count()
    t.append(_tarea('altas', len(en_cola), 'Altas y renovaciones de asociados para aprobar', reverse('aprobaciones_asociados'),
                    ', '.join(str(a.persona) for a in en_cola[:3]) + ('…' if len(en_cola) > 3 else '')
                    + (f' · {n_esperando} esperando que corrijan' if n_esperando else ''), 'bi-person-plus-fill'))
    if Requisito.CERTIFICADO in tipos:
        t.append(_tarea('certificados', req.certificados_sueltos().count(), 'Certificados a verificar', reverse('emmac_a_verificar'),
                        'Los que subieron desde su cuenta', 'bi-file-earmark-medical-fill'))
        from apps.socio.condicion import a_revisar as cambios
        t.append(_tarea('condiciones', cambios().count(), 'Cambios de condición asociativa', reverse('aprobaciones_condiciones'),
                        '', 'bi-arrow-left-right'))
    dias = e['esperando_dias']
    t.append(_tarea('esperando', e['esperando'], 'Esperando que el atleta corrija', reverse('aprobaciones_esperando'),
                    f'El más viejo, hace {dias} {_plural(dias, "día", "días")}' if dias else '', 'bi-hourglass-split'))
    return t


def _asociados(hoy):
    from apps.registro.views_vencimientos import vencimientos_del_mes
    viejos = [a for a in altas.sin_circuito() if a.get_vencimiento >= hoy]        # cargados antes de los requisitos
    vencen = [f for f in vencimientos_del_mes(hoy.replace(day=1)) if not f['renovo'] and f['vence'] >= hoy]
    t = [_tarea('sin_circuito', len(viejos), 'Pedidos viejos de asociados sin activar', reverse('admin:socio_asociado_changelist') + '?estado__exact=0&o=-2',
                ', '.join(str(a.persona) for a in viejos[:3]) + ('…' if len(viejos) > 3 else ''), 'bi-person-plus-fill')] if viejos else []
    return t + [_tarea('vencen', len(vencen), 'Asociados que vencen este mes y no renovaron', reverse('asociados_a_vencer') + '?ver=pendientes',
                   '', 'bi-calendar-x-fill')]


def _plata(hoy):
    from apps.tesoreria import conciliacion as con
    from apps.tesoreria.models import ExtractoBanco
    t = [_tarea('sin_unir', len(con.ingresos_sin_asignar()), 'Ingresos sin unir con un pago', reverse('tesoreria_conciliar'), '', 'bi-link-45deg'),
         _tarea('no_aparecen', len(con.no_encontrados()), 'Pagos informados que no aparecen', reverse('tesoreria_conciliar') + '?ver=faltan',
                'De inscriptos a eventos por venir', 'bi-question-circle-fill')]
    ultimo = ExtractoBanco.objects.filter(cuenta__nombre='Banco Nación').order_by('-hasta').first()      # Bancor se mueve poco
    if ultimo:
        dias = (hoy - ultimo.hasta).days - 1               # lo de hoy el banco lo completa mañana
        t.append(_tarea('nacion', max(dias, 0), 'Días sin subir el Banco Nación', reverse('tesoreria_nacion'), f'Cargado hasta el {ultimo.hasta:%d/%m}',
                        'bi-bank', urgente=dias > 3))
    return t


def _emails(user):
    from apps.emails.models import EnvioEmail
    desde = timezone.now() - timedelta(days=3)
    fallados = EmailEnviado.objects.filter(ok=False, creado__gte=desde)
    f = fallados.first()
    t = [_tarea('cola', EnvioEmail.objects.filter(estado=EnvioEmail.PENDIENTE).count(), 'Emails masivos en cola', reverse('desk_email'),
                   'Salen de a tandas, solos', 'bi-envelope-paper-fill')]
    if ve_salud(user):                          # el registro muestra los motivos de rechazo
        t.append(_tarea('fallados', fallados.count(), 'Emails automáticos que no salieron', reverse('emails_automaticos') + '?ver=error',
                        f'{f.para}: {f.asunto}'[:90] if f else '', 'bi-envelope-x-fill', urgente=True))
    return t


def _eventos(hoy):
    qs = (Eventos.objects.filter(fechaEvento__gte=hoy, fechaEvento__lte=hoy + timedelta(days=DIAS_EVENTOS))
          .annotate(inscriptos=Count('inscripcion'), aprobadas=Count('inscripcion', filter=Q(inscripcion__confirm_pago=True)))
          .order_by('fechaEvento', 'nombreEvento'))
    return [{'e': e, 'dias': (e.fechaEvento - hoy).days, 'pendientes': e.inscriptos - e.aprobadas,
             'sin_lugar': e.inscriptos and not e.acreditacion_cuando} for e in qs]


@hora_de_cordoba
@login_required
def hoy(request):
    user, dia = request.user, hoy_cordoba()
    grupos = []
    if aprueba_algo(user):
        grupos.append(('Inscripciones', _aprobaciones(user)))
    if user.is_staff:
        grupos.append(('Asociados', _asociados(dia)))
    if _tesoreria(user, cargar=True):
        grupos.append(('Tesorería', _plata(dia)))
    if user.is_staff:
        grupos.append(('Emails', _emails(user)))
    listos = [{**t, 'titulo': LISTOS[t['clave']]} for _, ts in grupos for t in ts if not t['n']]
    grupos = [(nombre, [t for t in ts if t['n']]) for nombre, ts in grupos]
    return render(request, 'registro/hoy.html', {
        'dia': dia, 'grupos': [g for g in grupos if g[1]], 'listos': listos, 'puede_buscar': puede_ver_ficha(user),
        'eventos': _eventos(dia) if user.is_staff or aprueba_algo(user) else [], 'dias_eventos': DIAS_EVENTOS})


# ------------------------------------------------------------------------------------------------ persona

@login_required
@solo_ficha
def buscar(request):
    q = ' '.join(request.GET.get('q', '').split())
    personas = []
    if len(q) >= 2:
        filtro = Q()
        for palabra in q.split():
            solo_numeros = palabra.replace('.', '').replace('-', '')
            uno = Q(last_name__icontains=palabra) | Q(first_name__icontains=palabra) | Q(email__icontains=palabra)
            if solo_numeros.isdigit():
                uno |= Q(dni__icontains=solo_numeros) | Q(cuil__icontains=solo_numeros)
            filtro &= uno
        personas = list(Persona.objects.exclude(username='admin').filter(filtro).order_by('last_name', 'first_name')[:51])
        if len(personas) == 1:
            return redirect('persona_ficha', personas[0].pk)
    return render(request, 'registro/persona_buscar.html', {'q': q, 'personas': personas[:50], 'hay_mas': len(personas) > 50})


def _datos(persona, user):
    from apps.emails.models import EnvioEmail
    from apps.socio.models import AsociadoPagos
    from apps.socio.situacion import situacion_de
    inscripciones = list(Inscripcion.objects.filter(persona=persona, eventoRelacionado__isnull=False).select_related('eventoRelacionado')
                         .prefetch_related('requisitos', 'pagos_aplicados__movimiento__cuenta').order_by('-eventoRelacionado__fechaEvento', '-pk'))
    tipos, hoy_ = tipos_que_aprueba(user), hoy_cordoba()
    salud = ve_salud(user)
    for i in inscripciones:
        i.falta = [r for r in i.requisitos.all() if r.estado not in (Requisito.APROBADO, Requisito.NO_CORRESPONDE)
                   and (salud or r.tipo == Requisito.PAGO)]
        i.por_venir = i.eventoRelacionado.fechaEvento >= hoy_
        i.en_aprobaciones = bool(tipos and i.requisitos.all())
        i.en_cuenta = list(i.pagos_aplicados.all())
    d = {'p': persona, 'sit': situacion_de(persona), 'inscripciones': inscripciones[:8], 'otras': inscripciones[8:],
         'cuotas': AsociadoPagos.objects.filter(personaAsociada=persona).prefetch_related('pagos_aplicados__movimiento__cuenta').order_by('-fechaPago')[:6],
         've_salud': salud, 'emails': EmailEnviado.objects.filter(persona=persona)[:10], 'notas': persona.notas_internas.select_related('autor'),
         'masivos': (EnvioEmail.objects.filter(email__iexact=persona.email, estado=EnvioEmail.ENVIADO).select_related('newsletter')
                     .order_by('-enviado_en')[:5] if persona.email else []),
         'avisos': persona.avisos.all()[:6], 'telefono': ''.join(c for c in persona.telefono or '' if c.isdigit())}
    from apps.requisitos.views_pago import puede_corregir_pago
    d['corrige_pago'] = puede_corregir_pago(user)
    ultimo = d['sit'].carnets[-1] if d['sit'].carnets else None
    d['alta'] = ultimo if tipos and ultimo and ultimo.requisitos.exists() else None
    if salud:
        d['certificados'] = persona.emmacs.all()[:6]
    else:                                                # el motivo de un rechazo puede hablar del certificado
        d['avisos'] = persona.avisos.exclude(tipo__in=('emmac_rechazado', 'emmac_verificado', 'requisito_rechazado'))[:6]
    dni = getattr(persona.fotoDni, 'name', '') or ''
    d['dni_url'] = persona.fotoDni.url if dni and dni != 'foto Dni' else ''
    foto = getattr(persona.fotoPerfil, 'name', '') or ''
    d['foto_url'] = persona.fotoPerfil.url if foto and 'Default_1234' not in foto else ''
    return d


@hora_de_cordoba
@login_required
@solo_ficha
def ficha(request, cuil):
    persona = get_object_or_404(Persona, pk=cuil)
    panel = request.GET.get('panel') == '1'
    return render(request, 'registro/_persona.html' if panel else 'registro/persona.html', {**_datos(persona, request.user), 'panel': panel})


@login_required
@solo_ficha
@require_POST
def nota(request, cuil):
    persona = get_object_or_404(Persona, pk=cuil)
    texto = ' '.join(request.POST.get('texto', '').split())
    if texto:
        NotaPersona.objects.create(persona=persona, texto=texto[:500], autor=request.user)
    return redirect(reverse('persona_ficha', args=[cuil]) + ('?panel=1' if request.POST.get('panel') else ''))


@login_required
@solo_ficha
@require_POST
def nota_borrar(request, pk):
    """Cada uno borra las suyas; el staff, cualquiera."""
    n = get_object_or_404(NotaPersona, pk=pk)
    if n.autor_id == request.user.pk or request.user.is_staff:
        n.delete()
    else:
        messages.error(request, 'Esa nota la escribió otra persona.')
    return redirect(reverse('persona_ficha', args=[n.persona_id]) + ('?panel=1' if request.POST.get('panel') else ''))


@hora_de_cordoba
@login_required
@user_passes_test(ve_salud)
def emails_automaticos(request):
    """Registro de los emails que manda el portal solo: rechazos, recordatorios, bienvenida, QR."""
    from django.core.paginator import Paginator
    ver, q = request.GET.get('ver', ''), request.GET.get('q', '').strip()
    qs = EmailEnviado.objects.select_related('persona')
    if ver == 'error':
        qs = qs.filter(ok=False)
    if q:
        qs = qs.filter(Q(para__icontains=q) | Q(asunto__icontains=q) | Q(persona__last_name__icontains=q))
    return render(request, 'registro/emails_automaticos.html', {
        'pagina': Paginator(qs, 50).get_page(request.GET.get('pagina')), 'ver': ver, 'q': q, 'errores': EmailEnviado.objects.filter(ok=False).count()})
