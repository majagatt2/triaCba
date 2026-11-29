"""
Ingreso con Google y Microsoft (django-allauth).

allauth solo habla con Google/Microsoft. Que cuenta del portal corresponde lo decidimos aca,
por el email que esos servicios ya verificaron:

- La cuenta de Google/Microsoft ya estaba vinculada  -> entra directo (lo hace allauth).
- El email esta en UNA persona del portal             -> se vincula y entra.
- El email esta en VARIAS personas (padres que inscriben a sus hijos con su email)
                                                      -> elige con cual entrar.
- El email no esta en ninguna                         -> "ya tengo cuenta" (entra una vez con
                                                         usuario/CUIL y contraseña y queda vinculada)
                                                         o "soy nuevo" (registro con nombre y email
                                                         ya completos).

Nunca se crea una persona automaticamente: el portal necesita CUIL, DNI, fecha de nacimiento, etc.
"""
from allauth.account.adapter import DefaultAccountAdapter
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialLogin
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from apps.usuarios.models import Persona

SESION = 'social_pendiente'
BACKEND = 'apps.usuarios.backends.UsuarioEmailOCuilBackend'
NOMBRE_PROVEEDOR = {'google': 'Google', 'microsoft': 'Microsoft'}


def emails_confiables(sociallogin):
    """Emails que el proveedor garantiza que son de esa persona."""
    proveedor = sociallogin.account.provider
    emails = []
    for ea in sociallogin.email_addresses:
        # Google informa si el email esta verificado. Microsoft se usa solo con cuentas personales
        # (Outlook, Hotmail, Live: tenant "consumers"), cuyo email es la cuenta misma.
        if ea.verified or proveedor == 'microsoft':
            emails.append(ea.email.strip().lower())
    if not emails and proveedor == 'microsoft':
        dato = sociallogin.account.extra_data or {}
        email = dato.get('mail') or dato.get('userPrincipalName') or ''
        if '@' in email:
            emails.append(email.strip().lower())
    return sorted(set(emails))


def candidatos(emails):
    if not emails:
        return Persona.objects.none()
    from django.db.models import Q
    q = Q()
    for e in emails:
        q |= Q(email__iexact=e)
    return Persona.objects.filter(q, is_active=True).order_by('first_name', 'last_name')


def destino(request, sociallogin=None, por_defecto='index'):
    siguiente = (sociallogin.state.get('next') if sociallogin else None) or request.GET.get('next')
    if siguiente and url_has_allowed_host_and_scheme(siguiente, allowed_hosts={request.get_host()},
                                                     require_https=request.is_secure()):
        return siguiente
    return reverse(por_defecto)


def pendiente(request):
    datos = request.session.get(SESION)
    return SocialLogin.deserialize(datos) if datos else None


def vincular_y_entrar(request, sociallogin, persona):
    sociallogin.connect(request, persona)
    request.session.pop(SESION, None)
    login(request, persona, backend=BACKEND)
    messages.success(request, f'Listo: tu cuenta quedó vinculada con '
                              f'{NOMBRE_PROVEEDOR.get(sociallogin.account.provider, "esa cuenta")}. '
                              'La próxima vez entrás con un toque.')


class AdaptadorCuentas(DefaultAccountAdapter):
    def is_open_for_signup(self, request):
        return False   # las cuentas se crean con el formulario del portal (CUIL, DNI...)


class AdaptadorSocial(DefaultSocialAccountAdapter):
    def is_open_for_signup(self, request, sociallogin):
        return False

    def new_user(self, request, sociallogin):
        # La clave de Persona es el CUIL (texto). Vacio ('') allauth lo toma como "ya existe" si hay
        # alguna persona cargada con CUIL vacio; None = persona nueva, todavia sin guardar.
        user = super().new_user(request, sociallogin)
        user.cuil = None
        return user

    def pre_social_login(self, request, sociallogin):
        if sociallogin.is_existing:
            return   # ya vinculada: allauth la deja entrar
        emails = emails_confiables(sociallogin)
        personas = list(candidatos(emails)[:20])
        if len(personas) == 1:
            vincular_y_entrar(request, sociallogin, personas[0])
            raise ImmediateHttpResponse(redirect(destino(request, sociallogin)))
        request.session[SESION] = sociallogin.serialize()
        raise ImmediateHttpResponse(redirect('social_elegir' if personas else 'social_sin_cuenta'))


def elegir(request):
    """El mismo email esta en varias cuentas: elegir con cual entrar."""
    sociallogin = pendiente(request)
    if not sociallogin:
        return redirect('login')
    personas = list(candidatos(emails_confiables(sociallogin))[:20])
    if not personas:
        return redirect('social_sin_cuenta')
    if request.method == 'POST':
        elegida = next((p for p in personas if p.pk == request.POST.get('cuenta')), None)
        if elegida:
            vincular_y_entrar(request, sociallogin, elegida)
            return redirect(destino(request, sociallogin))
    return render(request, 'usuarios/social_elegir.html', {
        'personas': personas, 'proveedor': NOMBRE_PROVEEDOR.get(sociallogin.account.provider, '')})


def sin_cuenta(request):
    """El email de Google/Microsoft no esta en el portal: vincular una cuenta existente o registrarse."""
    sociallogin = pendiente(request)
    if not sociallogin:
        return redirect('login')
    return render(request, 'usuarios/social_sin_cuenta.html', {
        'email': ', '.join(emails_confiables(sociallogin)) or 'tu cuenta',
        'proveedor': NOMBRE_PROVEEDOR.get(sociallogin.account.provider, ''),
        'url_vincular': reverse('login') + '?next=' + reverse('social_vincular'),
    })


@login_required
def vincular(request):
    """Despues de entrar con usuario/CUIL y contraseña, se vincula la cuenta de Google/Microsoft pendiente."""
    sociallogin = pendiente(request)
    if sociallogin:
        vincular_y_entrar(request, sociallogin, request.user)
    return redirect(destino(request, sociallogin))


def datos_para_registro(request):
    """Nombre, apellido y email de Google/Microsoft para completar el formulario de registro."""
    sociallogin = pendiente(request)
    if not sociallogin:
        return {}
    u = sociallogin.user
    emails = emails_confiables(sociallogin)
    return {k: v for k, v in (('first_name', u.first_name), ('last_name', u.last_name),
                              ('email', emails[0] if emails else u.email)) if v}


def vincular_al_registrarse(request, persona):
    sociallogin = pendiente(request)
    if sociallogin:
        sociallogin.connect(request, persona)
        request.session.pop(SESION, None)
