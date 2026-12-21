from django.urls import reverse_lazy
from django.http import HttpResponse, HttpResponseRedirect
from apps.inscripcion.models import EventoCosto, Inscripcion, ModalidadEventos
from apps.inscripcion.forms import InscripcionForm, EventosForm, PersonaForm
from apps.inscripcion.models import hoy_cordoba
from apps.socio.emmac import EMMAC_CUMPLE_DESDE
from apps.inscripcion.models import Eventos, EventoDistancia, EventoModalidade, EventoCategoria
from apps.usuarios.models import Persona
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.messages.views import SuccessMessageMixin #for create and update
from django.contrib import messages #just for delete
from django.views.generic import ListView, CreateView
from django.contrib.auth.mixins import LoginRequiredMixin
from apps.socio.models import Asociado
from django.contrib.auth.hashers import make_password
import uuid
import secrets
from django.core.mail import EmailMessage
from django.conf import settings
from django.template.loader import render_to_string
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
import logging
from django.db import transaction
from apps.registro.correo import enviar_html
from apps.requisitos.servicio import asegurar as asegurar_requisitos

logger = logging.getLogger(__name__)

def edad_al(fecha_nacimiento, fecha):
    """Edad que tiene la persona en una fecha (la del evento)."""
    if not fecha_nacimiento or not fecha:
        return None
    return fecha.year - fecha_nacimiento.year - ((fecha.month, fecha.day) < (fecha_nacimiento.month, fecha_nacimiento.day))


def categoria_no_corresponde(form, request, evento, fecha_nacimiento, sexo):
    """Controla que la categoria elegida corresponda a la edad (a la fecha de calculo del evento) y sexo.
    Si no corresponde, agrega el error al formulario y devuelve True."""
    categoria = (form.cleaned_data.get('categoria') or '') if hasattr(form, 'cleaned_data') else ''
    if not evento or not categoria:
        return False
    modalidad = ModalidadEventos.objects.filter(evento=evento, id=request.POST.get('eventoRelacionado') or 0).first()
    if modalidad is None:
        return False
    edad = edad_al(fecha_nacimiento, evento.fecha_calculo_edad)
    if categoria in {c.categoria for c in modalidad.categorias_para(edad, sexo)}:
        return False
    aptas = modalidad.categorias_para(edad, sexo)
    detalle = f' ({edad} años al {evento.fecha_calculo_edad:%d/%m/%Y})' if edad is not None else ''
    if aptas:
        form.add_error('categoria', f'La categoría "{categoria}" no corresponde a tu edad{detalle}. Elegí otra de la lista.')
    else:
        form.add_error('categoria', f'No encontramos una categoría para tu edad{detalle}. '
                                    'Revisá las bases y condiciones del evento o consultá a la Asociación.')
    return True


def pago_no_corresponde(form, request, evento):
    """Controla que la forma de pago (costo) elegida sea de este evento y de la modalidad elegida."""
    costo_id = (form.cleaned_data.get('formaPago') or '') if hasattr(form, 'cleaned_data') else ''
    if not evento or not str(costo_id).isdigit():
        return False
    costo = EventoCosto.objects.filter(id=costo_id, evento=evento).prefetch_related('modalidades').first()
    modalidad_id = request.POST.get('eventoRelacionado') or ''
    if costo is None:
        form.add_error('formaPago', 'Elegí una forma de pago de la lista.')
        return True
    if modalidad_id.isdigit() and not costo.aplica_a(modalidad_id):
        form.add_error('formaPago', f'La forma de pago "{costo.formaPago}" no corresponde a la modalidad elegida. Elegí otra de la lista.')
        return True
    return False


def faltan_datos_menor(form):
    """Para menores de 18: los datos del adulto responsable son obligatorios. Marca los que faltan."""
    datos = form.cleaned_data
    faltan = False
    if not (datos.get('responsable_tutor') or '').strip():
        form.add_error('responsable_tutor', 'Completá el nombre y apellido de tu madre, padre o tutor.'); faltan = True
    if datos.get('relacion_legal') in (None, '', '1'):
        form.add_error('relacion_legal', 'Elegí qué relación tiene con vos.'); faltan = True
    elif datos.get('relacion_legal') == '4' and not (datos.get('relacion') or '').strip():
        form.add_error('relacion', 'Contanos qué relación tiene con vos (elegiste "Otro").'); faltan = True
    if not datos.get('dni_responsable'):
        form.add_error('dni_responsable', 'Completá el DNI del adulto responsable.'); faltan = True
    if not (datos.get('telefono_responsable') or '').strip():
        form.add_error('telefono_responsable', 'Completá un teléfono del adulto responsable.'); faltan = True
    return faltan


def guardar_emmac_inscripcion(persona, nuevo, form):
    """El EMMAC de la inscripcion pasa al historial del atleta (18/12/2026).
    - Si subio uno: queda en "Mis certificados medicos", declarado por el atleta y a verificar.
    - Si no subio porque ya tenia uno vigente: la inscripcion apunta a ese archivo (para el Admin y la mesa)."""
    from apps.socio import emmac as srv_emmac
    datos = getattr(form, 'cleaned_data', {}) or {}
    if datos.get('emmac_file') and datos.get('emmac_emision') and datos.get('emmac_vencimiento'):
        return srv_emmac.subir_atleta(persona, nuevo.emmac_file.name, datos['emmac_emision'], datos['emmac_vencimiento'],
                                      tipo=datos['emmac_tipo'], nombre_tipo=datos.get('emmac_nombre_tipo') or '',
                                      detalle_origen=f'Inscripción: {nuevo.eventoRelacionado}')
    vigente = getattr(form, 'emmac_vigente', None)
    if vigente and vigente.archivo:
        nuevo.emmac_file = vigente.archivo.name
        nuevo.save(update_fields=['emmac_file'])
    return vigente


DESTINATARIOS_ADMIN = ['triatloncba@gmail.com', 'triatloncba.infantojuvenil@gmail.com', 'admtriacba@gmail.com']


def enviar_emails_inscripcion(persona, nuevo, password=None):
    """Envia el aviso a la asociacion y la confirmacion al atleta.

    La inscripcion ya esta guardada cuando se llama: si Gmail falla, se registra el error
    y se devuelve False, pero el atleta NO ve una pagina de error.
    """
    datos = {
        'persona': persona, 'username': persona.username, 'email': persona.email,
        'eventoRelacionado': nuevo.eventoRelacionado, 'distancia': nuevo.distancia,
        'categoria': nuevo.categoria, 'bici': nuevo.bici, 'nombreEquipoPosta': nuevo.nombreEquipoPosta,
        'montoDebeAbonar': nuevo.montoDebeAbonar, 'montoAbonado': nuevo.montoAbonado,
        'fechaPago': nuevo.fechaPago, 'comentario': nuevo.comentario, 'obra_social': nuevo.obra_social,
        'responsable_tutor': nuevo.responsable_tutor, 'relacion_legal': nuevo.relacion_legal,
        'dni_responsable': nuevo.dni_responsable, 'mail_responsable': nuevo.mail_responsable,
        'telefono_responsable': nuevo.telefono_responsable,
        'password': password,
    }
    # enviar_html registra en el log si Gmail falla; la inscripcion ya quedo guardada
    ok_admin = enviar_html(f"ALERTA NUEVO INSCRIPTO:  {persona} - {nuevo.eventoRelacionado}",
                           'email/alerta_admin_nuevoinscripto.html', datos,
                           [settings.EMAIL_HOST_USER] + DESTINATARIOS_ADMIN)
    ok = enviar_html(f"Gracias {persona} por inscribirte en {nuevo.eventoRelacionado}",
                     'email/bienvenida_inscripto.html', datos, [persona.email])
    ok = ok and ok_admin
    return ok


# Create views EVENTOS - USUARIO------------------------------

def error_404_view(request, exception):
    return render(request, 'base/pages-error-404.html')


def listPruebas(request):
    eventos = Eventos.objects.all()

    return render(request, 'inscripcion/list_pruebas.html', {'eventos': eventos})



class InscripcionEventoList(ListView):
    model = Inscripcion
    template_name = 'inscripcion/lista_pagos_Eventos.html'

    def get_queryset(self):
        # Antes traia TODAS las inscripciones y filtraba en el template (miles de consultas).
        return (Inscripcion.objects.filter(persona=self.request.user)
                .select_related('persona', 'eventoRelacionado__tipo')
                .prefetch_related('requisitos')
                .order_by('-eventoRelacionado__fechaEvento', '-id'))

    def form_valid(self, form):
        form.instance.persona = self.request.user
        return super().form_valid(form)


class InscripcionEventoListPublico(ListView):
    model = Inscripcion
    template_name = 'inscripcion/lista_inscriptos_publico.html'
    ordering = ['persona', ]

    def get_queryset(self):
        return (Inscripcion.objects.filter(eventoRelacionado=self.kwargs.get('pk'))
                .select_related('persona', 'eventoRelacionado__tipo').order_by('persona'))

    def get_context_data(self, **kwargs):
        context = super(InscripcionEventoListPublico,
                        self).get_context_data(**kwargs)
        parameter = self.kwargs.get('pk', None)
        context['evento'] = Eventos.objects.filter(id=parameter)
        context['inscriptos'] = Inscripcion.objects.filter(
            eventoRelacionado=parameter)
        return context




class InscripcionEventoCreate(LoginRequiredMixin, SuccessMessageMixin,CreateView):
    model = Inscripcion
    template_name = 'inscripcion/form_inscripcion.html'
    form_class = InscripcionForm
    success_url = reverse_lazy('mis_inscripciones')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        from apps.socio.emmac import certificado_para
        evento = Eventos.objects.filter(id=self.kwargs.get('pk')).first()
        fecha = evento.fechaEvento if evento else hoy_cordoba()
        kwargs['evento'] = evento
        kwargs['emmac_vigente'] = certificado_para(
            self.request.user, max(fecha, hoy_cordoba()),
            solo_emmac=bool(evento and evento.pide_certificado == Eventos.CERTIFICADO_EMMAC))
        return kwargs

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        evento = Eventos.objects.filter(id=self.kwargs.get('pk')).first()
        edad = edad_al(self.request.user.fechaNacimiento, evento.fechaEvento if evento else None)
        if edad is not None and edad < 18:  # el navegador ya avisa si faltan los datos del responsable
            for campo in ('responsable_tutor', 'relacion_legal', 'dni_responsable', 'telefono_responsable'):
                form.fields[campo].widget.attrs['required'] = True
        return form

    def get_context_data(self, **kwargs):
        context = super(InscripcionEventoCreate, self).get_context_data(**kwargs)
        filtro = self.kwargs.get('pk', None)
        context['eventos'] = Eventos.objects.filter(id=filtro)
        context['costos'] = EventoCosto.objects.filter(evento=filtro).select_related('formaPago').prefetch_related('modalidades')
        context['modalidad_evento']= ModalidadEventos.objects.filter(evento=filtro)
        asociados = Asociado.objects.filter(persona=self.request.user)
        lista = []
        for asociado in asociados:
            lista.append(asociado)
        context['asociado'] = lista
        evento = Eventos.objects.filter(id=filtro).first()
        edad = edad_al(self.request.user.fechaNacimiento, evento.fechaEvento if evento else None)
        context['es_menor'] = edad is not None and edad < 18
        from apps.socio.views_emmac import datos_js
        context.update(datos_js(self.request.user))
        context['emmac_vigente'] = getattr(context.get('form'), 'emmac_vigente', None)
        # context['distancia'] = EventoDistancia.objects.all()
        # context['categoria'] = EventoCategoria.objects.all()
        return context


    def form_valid(self, form, **kwargs):
        form.instance.persona = self.request.user
        persona = form.instance.persona
        filtro = self.kwargs.get('pk', None)
        eventos = []
        for e in Eventos.objects.filter(id=filtro):
            eventos.append(e)
        form.instance.eventoRelacionado = eventos[0]

        edad = edad_al(persona.fechaNacimiento, eventos[0].fechaEvento)
        if edad is not None and edad < 18 and faltan_datos_menor(form):
            return self.form_invalid(form)
        if categoria_no_corresponde(form, self.request, eventos[0], persona.fechaNacimiento, persona.sexo):
            return self.form_invalid(form)
        if pago_no_corresponde(form, self.request, eventos[0]):
            return self.form_invalid(form)

        nuevo = form.save(commit=False)
        with transaction.atomic():
            nuevo.save()
            guardar_emmac_inscripcion(persona, nuevo, form)
            asegurar_requisitos(nuevo)

        self.request.session['email_inscripcion_ok'] = enviar_emails_inscripcion(persona, nuevo)
        self.object = nuevo
        return redirect('inscripcion_recibida', pk=nuevo.pk)






class InscripcionPublicoEventoCreate(SuccessMessageMixin, CreateView):
    model = Persona
    template_name = 'inscripcion/form_inscripcion_publico.html'
    form_class = PersonaForm
    second_form = InscripcionForm
    success_url = reverse_lazy('eventos')
    success_message = "Gracias por inscribirte, ahora te redireccionamos a tu cuenta!"

    def get_context_data(self, **kwargs):
        context = super(InscripcionPublicoEventoCreate,self).get_context_data(**kwargs)
        filtro = self.kwargs.get('pk', None)
        context['eventos'] = Eventos.objects.filter(id=filtro)
        context['costos'] = EventoCosto.objects.filter(evento=filtro).select_related('formaPago').prefetch_related('modalidades')
        context['modalidad_evento']= ModalidadEventos.objects.filter(evento=filtro)
        if 'form' not in context:
            context['form'] = self.form_class()
        if 'form2' not in context:
            evento = Eventos.objects.filter(id=filtro).first()
            context['form2'] = self.second_form(evento=evento)
        context['evento_id'] = filtro
        context['emmac_cumple_desde'] = EMMAC_CUMPLE_DESDE.isoformat()

        return context


    def post(self, request, *args, **kwargs ):
        self.object = self.get_object
        form = PersonaForm(request.POST, request.FILES)
        filtro = self.kwargs.get('pk', None)
        evento = Eventos.objects.filter(id=filtro).first()
        form2 = InscripcionForm(request.POST, request.FILES, evento=evento)
        validos = form.is_valid() and form2.is_valid()
        edad = edad_al(form.cleaned_data.get('fechaNacimiento') if hasattr(form, 'cleaned_data') else None,
                       evento.fechaEvento if evento else None)
        menor = edad is not None and edad < 18
        if validos and menor and faltan_datos_menor(form2):
            validos = False
        if validos and categoria_no_corresponde(form2, request, evento, form.cleaned_data.get('fechaNacimiento'),
                                                form.cleaned_data.get('sexo')):
            validos = False
        if validos and pago_no_corresponde(form2, request, evento):
            validos = False

        if validos:
            persona = form.save(commit=False)
            nuevo = form2.save(commit=False)
            raw_password = secrets.token_urlsafe(8)  # una clave distinta por atleta
            persona.password = make_password(raw_password)
            persona.username = uuid.uuid4().hex[:9]
            cuil = persona.cuil
            dni = cuil[2:-1]
            persona.dni = dni
            if nuevo.montoAbonado == None:
                nuevo.montoAbonado = 0

            filtro = self.kwargs.get('pk', None)
            eventos = []
            for e in Eventos.objects.filter(id=filtro):
                eventos.append(e)
            nuevo.eventoRelacionado = eventos[0]

            with transaction.atomic():       # la cuenta, la inscripcion y sus requisitos: todo o nada
                persona.save()
                nuevo.persona = persona
                nuevo.save()
                guardar_emmac_inscripcion(persona, nuevo, form2)
                asegurar_requisitos(nuevo)

            email_ok = enviar_emails_inscripcion(persona, nuevo, password=raw_password)

            user = authenticate(self.request, username=persona.username, password=raw_password)

            if user is not None:
                login(self.request,user)


            self.request.session['email_inscripcion_ok'] = email_ok
            return redirect('inscripcion_recibida', pk=nuevo.pk)

        else:
            filtro = self.kwargs.get('pk', None)

            eventos = Eventos.objects.filter(id=filtro)
            costos = EventoCosto.objects.filter(evento=filtro).select_related('formaPago').prefetch_related('modalidades')
            modalidad_evento = ModalidadEventos.objects.filter(evento=filtro)
            # Si el CUIL ya tiene cuenta, se le ofrece ingresar y seguir desde su cuenta
            cuil_existente = any(e.code == 'unique' for e in form.errors.as_data().get('cuil', []))
            context =  {'form': form, 'form2':form2,'eventos':eventos,'costos':costos,'modalidad_evento':modalidad_evento,
                        'evento_id': filtro, 'cuil_existente': cuil_existente, 'menor_detectado': menor,
                        'emmac_cumple_desde': EMMAC_CUMPLE_DESDE.isoformat()}
            return render(request, self.template_name, context)
            #print(form.errors)
            #return super(InscripcionPublicoEventoCreate, self).post(request, *args, **kwargs)

        return redirect(self.get_success_url())


class InscripcionEventoUsuarioList(ListView):
    model = Inscripcion
    template_name = 'inscripcion/lista_pagos_eventos.html'

    def form_valid(self, form):
        form.instance.persona = self.request.user
        return super().form_valid(form)

class EventosList(ListView):
    model = Eventos
    template_name = 'inscripcion/eventos.html'

    def get_queryset(self):
        return Eventos.para_listado()

    def form_valid(self, form):
        form.instance.persona = self.request.user
        return super().form_valid(form)


class EventosPublicoList(ListView):
    model = Eventos
    template_name = 'inscripcion/eventos_publico.html'

    def get_queryset(self):
        return Eventos.para_listado()



class EventosListDetalles(ListView):
    model = Eventos
    template_name = 'inscripcion/detalle_evento.html'


    def get_context_data(self, **kwargs):
        context = super(EventosListDetalles, self).get_context_data(**kwargs)
        parametro = self.kwargs.get('parametro', None)
        context['eventos'] = Eventos.objects.filter(id=parametro)

        modalidad = []
        for e in ModalidadEventos.objects.filter(evento=parametro):
            modalidad.append(e.modalidad)

        distancias = []
        for e in ModalidadEventos.objects.filter(evento=parametro):
            for d in e.distancia_disponible.all():
                if d not in distancias:
                    distancias.append(d)

        context['modalidad'] = modalidad
        context['distancias'] = distancias

        return context

    def form_valid(self, form):
        form.instance.persona = self.request.user
        return super().form_valid(form)




@login_required
def inscripcion_recibida(request, pk):
    """Pantalla clara de 'tu inscripcion quedo registrada' (no depende de carteles externos)."""
    inscripcion = get_object_or_404(
        Inscripcion.objects.select_related('eventoRelacionado__tipo', 'persona'),
        pk=pk, persona=request.user)
    email_ok = request.session.pop('email_inscripcion_ok', True)
    return render(request, 'inscripcion/inscripcion_recibida.html',
                  {'inscripcion': inscripcion, 'email_ok': email_ok})


def cuil_registrado(request):
    """Para el formulario sin cuenta: dice si un CUIL ya tiene cuenta, asi se le ofrece ingresar."""
    from django.http import JsonResponse
    digitos = ''.join(c for c in request.GET.get('cuil', '') if c.isdigit())
    existe = len(digitos) == 11 and Persona.objects.filter(cuil=digitos).exists()
    return JsonResponse({'existe': existe})
