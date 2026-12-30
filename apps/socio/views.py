from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.db import transaction
from django.shortcuts import render, redirect
from django.urls import reverse_lazy
from django.contrib.messages.views import SuccessMessageMixin  # for create and update
from django.views.generic import ListView, CreateView, UpdateView
from apps.socio.forms import SocioForm, PagosSocioForm, EditSocioForm
from apps.socio.models import *
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.mail import send_mail, mail_admins, EmailMultiAlternatives, EmailMessage
from django.conf import settings
from django.template.loader import render_to_string
from datetime import date
from apps.registro.correo import enviar_html
from apps.socio.situacion import situacion_de, inicio_nuevo_periodo, hoy_cordoba

DESTINATARIOS_ADMIN = ['triatloncba@gmail.com', 'triatloncba.infantojuvenil@gmail.com', 'admtriacba@gmail.com']

# Create views SOCIOS - ADMINISTRADOR #.


def error_404_view(request, exception):
    return render(request, 'base/pages-error-404.html', status=404)


class AsociadosList(ListView):
    model = Asociado
    template_name = 'administrador/lista_asociados.html'

    def form_valid(self, form):
        form.instance.persona = self.request.user
        return super().form_valid(form)


class AsociadoCertifList(ListView):
    model = Asociado
    template_name = 'socio/asociado_carnet.html'

    def form_valid(self, form):
        form.instance.persona = self.request.user
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super(AsociadoCertifList, self).get_context_data(**kwargs)
        sit = situacion_de(self.request.user)
        context['sit'] = sit
        context['asociado'] = sit.carnets
        context['requisitos'] = AsociadoRequisitos.objects.all()
        if sit.actual:
            ultimo = sit.actual
            context.update(datos_carnet(ultimo))
            context['asociado'] = sit.carnets
            context['carnet'] = ultimo
            context['renovacion'] = sit.renovacion
            context['tramite'] = requisitos_del_tramite(sit.carnets[-1])
            context['ahora'] = ahora_cordoba()
            context['ahora_ms'] = int(timezone.now().timestamp() * 1000)
            token = signing.dumps(ultimo.pk, salt=SALT_CARNET)
            context['url_verificacion'] = self.request.build_absolute_uri(reverse('verificar_carnet', args=[token]))
        return context


CAMPOS_RENOVACION = ('fecha_emision_emmac', 'numero_emmac', 'obra_social', 'con_entrenador', 'entrenador',
                     'responsable_tutor', 'relacion_legal', 'dni_responsable', 'mail_responsable',
                     'telefono_responsable')


def datos_para_renovar(anterior):
    """Datos del carnet anterior para precargar el formulario de renovacion."""
    if not anterior:
        return {}
    datos = {c: getattr(anterior, c) for c in CAMPOS_RENOVACION}
    datos['entrenador'] = anterior.entrenador_id
    if anterior.fecha_emision_emmac and anterior.fecha_emision_emmac.year == 2000:
        datos['fecha_emision_emmac'] = None     # "no presentado"
    return {k: v for k, v in datos.items() if v not in (None, '')}


def requisitos_del_tramite(a):
    """Los requisitos del alta o renovacion que todavia no se activo (vacio si no hay). Para el carnet."""
    from apps.requisitos.models import Requisito
    if a.estado or not a.get_vigente:
        return []
    return list(a.requisitos.exclude(estado=Requisito.NO_CORRESPONDE).order_by('pk'))


def costos_del_mes():
    """Las opciones que se ofrecen al asociarse o renovar: las de contado del mes en curso, con precio.
    Las de $0 son de Escuela, hoy inactiva (Mariano, 29/12/2026): cuando se active se le aplican los mismos criterios."""
    from apps.socio.condicion import MESES
    forma = f'Contado {MESES[hoy_cordoba().month - 1]}'
    return list(AsociadoCosto.objects.filter(formaPago__formaPago=forma, tipoSocio__isnull=False, precio__gt=0)
                .select_related('tipoSocio', 'formaPago').order_by('tipoSocio__tipoAsociado'))


def completar_pago(pago):
    """Tipo, forma y monto a abonar salen de la opcion elegida (no del navegador); el importe se lee del comprobante."""
    from apps.socio.lector_comprobante import leer
    o = pago.opcionElegida
    if o:
        pago.tipoAsociadoPago, pago.formaPago, pago.montoDebeAbonar = str(o.tipoSocio)[:40], str(o.formaPago)[:40], o.precio
    if pago.comprobPago:
        pago.monto_leido = leer(pago.comprobPago)['monto']


def controlar_pedido(form, form2, persona):
    """Lo que se le exige a la condicion elegida, antes de guardar el pedido (ver apps/requisitos/asociados.py)."""
    from apps.socio.condicion import SIN_ENTRENADOR
    from apps.socio.emmac import certificado_para
    if not form2.cleaned_data.get('opcionElegida'):
        form2.add_error('opcionElegida', 'Elegí el tipo de asociado y la forma de pago.')
        return
    opcion = form2.cleaned_data['opcionElegida']
    if opcion not in costos_del_mes():
        form2.add_error('opcionElegida', 'Esa opción ya no está vigente. Volvé a elegir el tipo de asociado.')
        return
    if not form2.cleaned_data.get('montoAbonado'):
        form2.add_error('montoAbonado', 'Escribí el importe que pagaste.')
    d = form.cleaned_data
    if form2.cleaned_data['opcionElegida'].tipoSocio.acceso_kempes:
        if d['entrenador'].pk == SIN_ENTRENADOR:
            form.add_error('entrenador', 'Para tener acceso al Kempes elegí tu entrenador.')
        desde = max(hoy_cordoba(), inicio_nuevo_periodo(persona, form2.cleaned_data['fechaPago']))
        if not certificado_para(persona, desde, solo_emmac=True):
            if not d.get('emmac_file'):
                form.add_error('emmac_file', 'Para tener acceso al Kempes necesitás un EMMAC vigente: adjuntá la foto.')
            if not d.get('fecha_emision_emmac'):
                form.add_error('fecha_emision_emmac', 'Poné la fecha de emisión que figura en el EMMAC.')
    if d.get('fecha_emision_emmac') and d['fecha_emision_emmac'] > hoy_cordoba():
        form.add_error('fecha_emision_emmac', 'La fecha de emisión no puede ser posterior a hoy.')
    if persona.get_edad < 18:
        for campo in ('responsable_tutor', 'dni_responsable', 'telefono_responsable'):
            if not d.get(campo):
                form.add_error(campo, 'Sos menor de 18 años: completá este dato del adulto responsable.')


class AsociadoCreate(LoginRequiredMixin, SuccessMessageMixin, CreateView):
    model = Asociado
    template_name = 'socio/form_asociarse.html'
    form_class = SocioForm
    second_form = PagosSocioForm
    success_url = reverse_lazy('index')
    success_message = "¡Gracias por asociarte! Verificá tu estado en tu carnet"

    def get_context_data(self, **kwargs):
        context = super(AsociadoCreate, self).get_context_data(**kwargs)
        sit = situacion_de(self.request.user)
        anterior = sit.carnets[-1] if sit.carnets else None
        # Renovacion: el formulario viene con los datos del año anterior (antes habia que cargar todo de nuevo)
        context['form'] = self.form_class(initial=datos_para_renovar(anterior))
        context['form2'] = self.second_form()
        from apps.socio.emmac import certificado_para
        context['emmac_vigente'] = certificado_para(self.request.user, hoy_cordoba(), solo_emmac=True)
        context['sit'] = sit
        context['anterior'] = anterior
        if anterior:
            context['inicio_si_paga_hoy'] = inicio_nuevo_periodo(self.request.user, hoy_cordoba())
        context['entrenadores'] = EntrenadoresKempe.objects.all().order_by('nombre')
        context['tipos'] = AsociadoTipo.objects.all()

        context['costos'] = costos_del_mes()
        return context

    def dispatch(self, request, *args, **kwargs):
        """Con un pedido en revision no se carga otro: se corrige ese desde el carnet."""
        if request.user.is_authenticated and self.en_revision():
            messages.info(request, 'Ya recibimos tu pedido y lo estamos revisando. Acá ves cómo va cada requisito.')
            return redirect('carnet')
        return super().dispatch(request, *args, **kwargs)

    def en_revision(self):
        from apps.requisitos.asociados import en_tramite
        ultimo = Asociado.objects.filter(persona=self.request.user).select_related('tipoAsociado').order_by('id').last()
        return en_tramite(ultimo) and ultimo.get_vigente

    def post(self, request, *args, **kwargs ):
        self.object = None                            # con self.get_object, un error en el formulario terminaba en error 500
        form = SocioForm(request.POST, request.FILES)
        form2 = PagosSocioForm(request.POST, request.FILES, persona=request.user, exigir_monto=False)

        if form.is_valid() and form2.is_valid():
            controlar_pedido(form, form2, request.user)
        if form.is_valid() and form2.is_valid():
            form.instance.persona = self.request.user
            if form.instance.fecha_emision_emmac == None:
                form.instance.fecha_emision_emmac = '2000-01-01'
            persona = form.instance.persona
            nuevo = form.save(commit=False)


            pago = form2.save(commit=False)
            pago.personaAsociada = persona
            completar_pago(pago)                      # lee el comprobante: fuera de la transaccion, puede tardar unos segundos
            nuevo.tipoAsociado = pago.opcionElegida.tipoSocio
            anterior = Asociado.objects.filter(persona=persona).order_by('id').last()
            if anterior and not request.FILES.get('emmac_file') and anterior.emmac_file:
                nuevo.emmac_file = anterior.emmac_file      # renovacion: si no sube otro, queda el EMMAC que ya tenia
            # renueva antes de vencer: el periodo nuevo empieza el dia siguiente al vencimiento; si no, el dia del pago
            nuevo.inicio = inicio_nuevo_periodo(persona, pago.fechaPago)
            nuevo._usuario_emmac = request.user       # queda en el historial del EMMAC
            if nuevo.tipoAsociado.acceso_kempes:
                nuevo.con_entrenador = '1'
            from apps.requisitos.asociados import asegurar
            with transaction.atomic():
                Persona.objects.select_for_update().get(pk=persona.pk)      # dos envios seguidos: el segundo espera
                if self.en_revision():
                    return redirect('carnet')
                nuevo.save()
                self.object = nuevo
                pago.save()
                asegurar(nuevo, cuota=pago)           # lo que hay que aprobar para que se active

            datos = {
                'persona': persona,
                'fecha': nuevo.fecha,
                'tipoAsociado': nuevo.tipoAsociado,
                'fecha_emision_emmac': nuevo.fecha_emision_emmac,
                'numero_emmac': nuevo.numero_emmac,
                'con_entrenador': nuevo.con_entrenador,
                'entrenador': nuevo.entrenador,
                'responsable_tutor': nuevo.responsable_tutor,
                'montoDebeAbonar': pago.montoDebeAbonar,
                'montoAbonado': pago.montoAbonado,
                'fechaPago': pago.fechaPago,
                'comentario': pago.comentario,
            }
            # si Gmail falla, el socio y el pago ya quedaron guardados: se registra en el log y se sigue
            enviar_html(f"ALERTA NUEVO ASOCIADO:  {persona}", 'email/alerta_admin_nuevoasociado.html', datos,
                        [settings.EMAIL_HOST_USER] + DESTINATARIOS_ADMIN)
            enviar_html(f"Bienvenido/a {persona}", 'email/bienvenida_asociado.html', datos, [persona.email])

        else:
            contexto = self.get_context_data()
            contexto.update({'form': form, 'form2': form2})
            return render(request, 'socio/form_asociarse.html', contexto)
            #return super(AsociadoCreate, self).post(request, *args, **kwargs)

        return redirect(self.get_success_url())



class AsociadoEditar(LoginRequiredMixin, SuccessMessageMixin, UpdateView):
    model = Asociado

    template_name = 'socio/asociado_editar.html'
    form_class = EditSocioForm
    success_url = reverse_lazy('carnet')
    success_message = "La información se modificó con éxito"

    def form_valid(self, form):
        form.instance.asociado = self.request.user
        form.instance._usuario_emmac = self.request.user     # queda en el historial del EMMAC
        return super().form_valid(form)


class AsociadoPagoCreate(LoginRequiredMixin, SuccessMessageMixin, CreateView):
    model = AsociadoPagos
    template_name = 'socio/form_pago_socios.html'
    form_class = PagosSocioForm
    success_url = reverse_lazy('historico_pagos')
    success_message = "Hemos registrado tu pago! Lo estamos procesando"

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), 'persona': self.request.user}

    def form_valid(self, form):
        form.instance.personaAsociada = self.request.user
        persona = form.instance.personaAsociada
        from apps.socio.lector_comprobante import leer
        form.instance.monto_leido = leer(form.instance.comprobPago)['monto']

        enviar_html(f"ALERTA PAGO CUOTA ASOCIADO:  {persona}", 'email/alerta_admin_PagoAsociado.html', {
            'persona': persona,
            'cuota': form.instance.formaPago,
            'fechaPago': form.instance.fechaPago,
            'montoAbonado': form.instance.montoAbonado,
            'comentario': form.instance.comentario,
        }, [settings.EMAIL_HOST_USER] + DESTINATARIOS_ADMIN)




        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super(AsociadoPagoCreate,
                        self).get_context_data(**kwargs)
        asociados = Asociado.objects.filter(persona=self.request.user).order_by('id')
        lista = []
        for asociado in asociados:
            lista.append(asociado)
        context['asociado'] = lista
        context['tipos'] = AsociadoTipo.objects.all()
        formas_pago = ['Cuota/s Adeudada/s', 'Compras Varias']     # el cambio de condicion tiene su pantalla (views_condicion)
        costos = []
        fecha = date.today()
        mes_actual = fecha.month
        for c in AsociadoCosto.objects.all():
            if c.formaPago.formaPago == formas_pago[0]:
                    costos.append(c)
            if c.formaPago.formaPago == formas_pago[1]:
                    costos.append(c)

        context['costos'] = costos
        return context



class AsociadoPagosList(ListView):
    model = AsociadoPagos
    template_name = 'socio/lista_pagos_socio.html'


    def form_valid(self, form):
        form.instance.personaAsociada = self.request.user
        return super().form_valid(form)


def respuesta_lectura(archivo):
    """JSON con lo que se leyo del comprobante, para completar el formulario. Vacio si no hay archivo o pesa mas de 2 MB."""
    from django.http import JsonResponse
    from apps.socio.lector_comprobante import leer
    if not archivo or archivo.size > 2 * 1024 * 1024:
        return JsonResponse({})
    d = leer(archivo)
    return JsonResponse({'monto': d['monto'], 'fecha': d['fecha'].isoformat() if d['fecha'] else None})


@login_required
@require_POST
def leer_comprobante(request):
    return respuesta_lectura(request.FILES.get('archivo'))


def mensaje(request):
    return render(request, 'socio/mensaje_pago.html')


# ---------- Carnet digital ----------

from django.core import signing
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from zoneinfo import ZoneInfo

ZONA_CORDOBA = ZoneInfo('America/Argentina/Cordoba')
SALT_CARNET = 'carnet-federado'


def _dni_con_puntos(dni):
    digitos = ''.join(c for c in str(dni or '') if c.isdigit())
    if not digitos:
        return ''
    return f"{int(digitos):,}".replace(',', '.')


def datos_carnet(asociado):
    """Todo lo que muestra el carnet (y la pagina de verificacion) sobre un asociado."""
    hoy = date.today()
    vencimiento = asociado.get_vencimiento
    vigente = vencimiento >= hoy
    emmac_presentado = bool(asociado.emmac_actual) or (bool(asociado.fecha_emision_emmac) and not asociado.get_emmac_no_presentado)
    emmac_ok = emmac_presentado and asociado.get_sit_emmac
    # Activo = periodo vigente y EMMAC vigente; con el EMMAC vencido el carnet no habilita
    if not vigente:
        estado, estado_texto = 'vencido', 'Vencido'
    elif not asociado.estado:
        estado, estado_texto = 'pendiente', 'Pendiente de activación'
    elif not emmac_ok:
        estado, estado_texto = 'inactivo', 'Inactivo: EMMAC vencido' if emmac_presentado else 'Inactivo: sin EMMAC'
    else:
        estado, estado_texto = 'vigente', 'Activo'
    persona = asociado.persona
    foto = ''
    if persona.fotoPerfil and 'Default_1234' not in persona.fotoPerfil.name:
        foto = persona.fotoPerfil.url
    return {
        'asociado': asociado,
        'persona': persona,
        'foto': foto,
        'iniciales': ((persona.first_name or ' ')[0] + (persona.last_name or ' ')[0]).strip().upper(),
        'dni': _dni_con_puntos(persona.dni),
        'estado': estado,
        'estado_texto': estado_texto,
        'vencimiento': vencimiento,
        'emmac_ok': emmac_ok,
        'emmac_presentado': emmac_presentado,
        'emmac_vencimiento': asociado.get_vencimiento_emmac if emmac_presentado else None,
    }


def ahora_cordoba():
    return timezone.localtime(timezone.now(), ZONA_CORDOBA)


def verificar_carnet(request, token):
    """Pagina publica que abre el QR del carnet: muestra la situacion REAL al momento de escanear."""
    try:
        asociado_id = signing.loads(token, salt=SALT_CARNET)
    except signing.BadSignature:
        return render(request, 'socio/verificar_carnet.html', {'invalido': True, 'ahora': ahora_cordoba()}, status=404)
    asociado = get_object_or_404(Asociado.objects.select_related('persona', 'tipoAsociado', 'entrenador'), pk=asociado_id)
    # si la persona se volvio a asociar, vale el registro mas nuevo
    actual = situacion_de(asociado.persona).actual if asociado.persona else None
    contexto = datos_carnet(actual or asociado)
    contexto['ahora'] = ahora_cordoba()
    respuesta = render(request, 'socio/verificar_carnet.html', contexto)
    respuesta['X-Robots-Tag'] = 'noindex, nofollow'
    respuesta['Cache-Control'] = 'no-store'
    return respuesta


# ---------- Historico de pagos del atleta ----------

def historico_pagos(request):
    """Pagos de la cuota asociativa y de la Escuela de la persona, juntos y los mas recientes primero.
    Antes eran dos listas que traian los pagos de TODOS los socios y filtraban en la pagina
    (lentas y con riesgo de mostrar datos ajenos)."""
    from apps.escuela.models import EscuelaPagos
    persona = request.user
    filas = []
    for p in AsociadoPagos.objects.filter(personaAsociada=persona).select_related('opcionElegida__tipoSocio'):
        tipo = (p.opcionElegida.tipoSocio if p.opcionElegida else None) or p.tipoAsociadoPago or ''
        filas.append({'pago': p, 'clase': 'asociado', 'concepto': 'Cuota asociativa',
                      'detalle': ' · '.join(str(x) for x in (tipo, p.formaPago) if x)})
    for p in EscuelaPagos.objects.filter(asociado__persona=persona).select_related('opcionElegida'):
        filas.append({'pago': p, 'clase': 'escuela', 'concepto': 'Escuela',
                      'detalle': ' · '.join(str(x) for x in (p.formaPago, p.opcionElegida) if x)})
    filas.sort(key=lambda f: (f['pago'].fechaPago, f['pago'].pk), reverse=True)
    for f in filas:
        p = f['pago']
        f['diferencia'] = (p.montoDebeAbonar or 0) - (p.montoAbonado or 0) if p.montoDebeAbonar else 0
        nombre = getattr(p.comprobPago, 'name', '') or ''
        f['comprobante'] = p.comprobPago.url if nombre and nombre != 'comprobante de Pago' else ''
    sit = situacion_de(persona)
    return render(request, 'socio/historico_pagos.html', {
        'filas': filas, 'sit': sit,
        'total_aprobado': sum(f['pago'].montoAbonado or 0 for f in filas if f['pago'].confirm_pago),
        'pendientes': sum(1 for f in filas if not f['pago'].confirm_pago),
    })
