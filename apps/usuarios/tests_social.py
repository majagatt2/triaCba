from datetime import date
from urllib.parse import parse_qs, urlparse

from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.usuarios.models import Persona
from apps.usuarios.social import SESION, AdaptadorSocial

PROVEEDORES = {
    'google': {'APPS': [{'client_id': 'id-prueba', 'secret': 'secreto'}], 'SCOPE': ['profile', 'email']},
    'microsoft': {'APPS': [{'client_id': 'id-ms', 'secret': 'secreto', 'settings': {'tenant': 'consumers'}}]},
}


def persona(n, email, **extra):
    return Persona.objects.create_user(
        cuil=f'2033344455{n}', username=f'p{n}', password='clave-1234', dni=f'3300000{n}', first_name=f'Nombre{n}',
        last_name=f'Apellido{n}', email=email, domicilio='-', ciudad='Cba', telefono='351',
        fechaNacimiento=date(1990, 1, 1), **extra)


def social(email, proveedor='google', verificado=True, uid='g-1'):
    u = Persona(first_name='Ana', last_name='Gómez', email=email)
    cuenta = SocialAccount(provider=proveedor, uid=uid, extra_data={'email': email})
    from allauth.socialaccount.adapter import get_adapter
    prov = get_adapter().get_provider(RequestFactory().get('/'), proveedor)
    return SocialLogin(user=u, account=cuenta, provider=prov,
                       email_addresses=[EmailAddress(email=email, verified=verificado)])


@override_settings(SECURE_SSL_REDIRECT=False, SOCIALACCOUNT_PROVIDERS=PROVEEDORES,
                   STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class IngresoSocialTests(TestCase):

    def pedido(self):
        r = RequestFactory().get('/cuentas/google/login/callback/')
        SessionMiddleware(lambda x: None).process_request(r)
        MessageMiddleware(lambda x: None).process_request(r)
        r.session.save()
        return r

    def correr(self, sl):
        r = self.pedido()
        with self.assertRaises(ImmediateHttpResponse) as e:
            AdaptadorSocial().pre_social_login(r, sl)
        return r, e.exception.response

    def test_un_email_una_cuenta_entra_y_queda_vinculada(self):
        p = persona(1, 'ana@gmail.com')
        r, resp = self.correr(social('ANA@gmail.com'))
        self.assertEqual(resp.url, reverse('index'))
        self.assertEqual(r.session['_auth_user_id'], p.pk)
        self.assertTrue(SocialAccount.objects.filter(user=p, provider='google', uid='g-1').exists())

    def test_email_no_verificado_de_google_no_vincula(self):
        persona(1, 'ana@gmail.com')
        r, resp = self.correr(social('ana@gmail.com', verificado=False))
        self.assertEqual(resp.url, reverse('social_sin_cuenta'))
        self.assertFalse(SocialAccount.objects.exists())

    def test_microsoft_personal_se_toma_como_verificado(self):
        p = persona(1, 'ana@hotmail.com')
        r, resp = self.correr(social('ana@hotmail.com', proveedor='microsoft', verificado=False, uid='ms-1'))
        self.assertEqual(r.session['_auth_user_id'], p.pk)

    def test_varias_cuentas_con_el_mismo_email_elige(self):
        madre, hijo = persona(1, 'flia@gmail.com'), persona(2, 'flia@gmail.com')
        persona(3, 'otro@gmail.com')
        sl = social('flia@gmail.com')
        _, resp = self.correr(sl)
        self.assertEqual(resp.url, reverse('social_elegir'))
        s = self.client.session
        s[SESION] = sl.serialize()
        s.save()
        r = self.client.get(reverse('social_elegir'))
        self.assertContains(r, 'Nombre1')
        self.assertContains(r, 'Nombre2')
        self.assertNotContains(r, 'Nombre3')
        # no se puede elegir una cuenta que no tiene ese email
        self.client.post(reverse('social_elegir'), {'cuenta': '20333444553'})
        self.assertFalse(SocialAccount.objects.exists())
        r = self.client.post(reverse('social_elegir'), {'cuenta': hijo.pk})
        self.assertRedirects(r, reverse('index'), fetch_redirect_response=False)
        self.assertEqual(self.client.session['_auth_user_id'], hijo.pk)
        self.assertEqual(SocialAccount.objects.get().user, hijo)

    def test_sin_cuenta_vincula_despues_de_entrar_con_clave(self):
        p = persona(1, 'otro@empresa.com')
        sl = social('ana@gmail.com')
        _, resp = self.correr(sl)
        self.assertEqual(resp.url, reverse('social_sin_cuenta'))
        s = self.client.session
        s[SESION] = sl.serialize()
        s.save()
        r = self.client.get(reverse('social_sin_cuenta'))
        self.assertContains(r, 'ana@gmail.com')
        self.client.post(reverse('login'), {'username': p.cuil, 'password': 'clave-1234'})
        self.client.get(reverse('social_vincular'))
        self.assertEqual(SocialAccount.objects.get().user, p)
        self.assertNotIn(SESION, self.client.session)

    def test_registro_viene_completo_y_vincula(self):
        s = self.client.session
        s[SESION] = social('nueva@gmail.com').serialize()
        s.save()
        r = self.client.get(reverse('registro_usuarios'))
        self.assertContains(r, 'value="nueva@gmail.com"')
        self.assertContains(r, 'value="Ana"')
        self.assertContains(r, 'registrando con tu cuenta de <b>Google</b>')
        from apps.usuarios.social import vincular_al_registrarse
        p = persona(5, 'nueva@gmail.com')
        r = self.pedido()
        r.session[SESION] = s[SESION]
        vincular_al_registrarse(r, p)
        self.assertEqual(SocialAccount.objects.get().user, p)

    def test_ya_vinculada_entra_aunque_cambie_el_email(self):
        p = persona(1, 'viejo@gmail.com')
        SocialAccount.objects.create(user=p, provider='google', uid='g-1')
        sl = social('nuevo@gmail.com')
        sl.lookup()
        self.assertTrue(sl.is_existing)
        AdaptadorSocial().pre_social_login(self.pedido(), sl)   # no intercepta: allauth lo deja entrar

    def test_callback_completo_con_persona_de_cuil_vacio_en_la_base(self):
        # En produccion hay una persona con CUIL vacio: el ingreso no puede romperse por eso
        Persona.objects.create(cuil='', username='vacio', dni='0', first_name='X', last_name='Y', email='x@x.com',
                               domicilio='-', ciudad='-', telefono='-', fechaNacimiento=date(1990, 1, 1))
        p = persona(1, 'ana@gmail.com')
        from unittest import mock
        from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
        from allauth.socialaccount.providers.oauth2.client import OAuth2Client
        r = self.client.post('/cuentas/google/login/')
        estado = parse_qs(urlparse(r.url).query)['state'][0]
        datos = {'sub': 'g-123', 'email': 'ana@gmail.com', 'email_verified': True,
                 'given_name': 'Ana', 'family_name': 'Gómez', 'name': 'Ana Gómez'}
        with mock.patch.object(OAuth2Client, 'get_access_token', return_value={'access_token': 't', 'id_token': 'x'}), \
             mock.patch.object(GoogleOAuth2Adapter, 'complete_login') as cl:
            from allauth.socialaccount.adapter import get_adapter
            prov = get_adapter().get_provider(RequestFactory().get('/'), 'google')
            cl.side_effect = lambda request, app, token, **kw: prov.sociallogin_from_response(request, datos)
            r = self.client.get('/cuentas/google/login/callback/', {'state': estado, 'code': 'abc'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], p.pk)
        self.assertEqual(SocialAccount.objects.get().user, p)

    def test_botones_y_redireccion_a_google(self):
        r = self.client.get(reverse('login'))
        self.assertContains(r, 'Continuar con Google')
        self.assertContains(r, 'Continuar con Microsoft')
        self.assertContains(r, 'Usá la cuenta de Google o Microsoft con el')
        r = self.client.post('/cuentas/google/login/')
        self.assertEqual(r.status_code, 302)
        destino = urlparse(r.url)
        self.assertEqual(destino.netloc, 'accounts.google.com')
        q = parse_qs(destino.query)
        self.assertEqual(q['client_id'], ['id-prueba'])
        self.assertTrue(q['redirect_uri'][0].endswith('/cuentas/google/login/callback/'))
        r = self.client.post('/cuentas/microsoft/login/')
        self.assertIn('login.microsoftonline.com/consumers/', r.url)

    @override_settings(SOCIALACCOUNT_PROVIDERS={'google': PROVEEDORES['google']})
    def test_solo_google_la_nota_nombra_solo_google(self):
        r = self.client.get(reverse('login'))
        self.assertContains(r, 'Usá la cuenta de Google con el')
        self.assertNotContains(r, 'Continuar con Microsoft')

    @override_settings(SOCIALACCOUNT_PROVIDERS={})
    def test_sin_credenciales_no_hay_botones(self):
        self.assertNotContains(self.client.get(reverse('login')), 'Continuar con')

    def test_no_se_puede_crear_cuenta_por_allauth(self):
        r = self.client.get('/cuentas/signup/')
        self.assertRedirects(r, reverse('registro_usuarios'), fetch_redirect_response=False)


@override_settings(SECURE_SSL_REDIRECT=False, STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class PrivacidadTests(TestCase):
    def test_pagina_publica(self):
        r = self.client.get('/privacidad/')
        self.assertContains(r, 'Política de privacidad')
        self.assertContains(r, 'No vendemos ni cedemos')
        self.assertContains(self.client.get(reverse('login')), 'href="/privacidad/"')
