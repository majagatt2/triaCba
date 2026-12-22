"""triaCba URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import path, include
from apps.inscripcion import views_resultados
from apps.inscripcion import views_acreditacion
from django.http import HttpResponse
from django.templatetags.static import static as static_url
from django.views.generic import RedirectView, TemplateView

from apps.registro import views_app



ROBOTS = 'User-agent: *\nAllow: /resultados/\nDisallow: /\n'   # el portal es privado salvo resultados


def robots_txt(request):
    return HttpResponse(ROBOTS, content_type='text/plain')


class IconoView(RedirectView):
    """/favicon.ico y /apple-touch-icon*.png: los piden los navegadores solos (antes daban 404 en el log)."""
    archivo = ''

    def get_redirect_url(self, *args, **kwargs):
        return static_url(self.archivo)


urlpatterns = [
    # la raiz no tenia pagina (404 en el log): va al inicio, que pide ingresar si no hay sesion
    path('', RedirectView.as_view(pattern_name='index', permanent=False), name='raiz'),
    path('robots.txt', robots_txt),
    path('favicon.ico', IconoView.as_view(archivo='registro/img/favicon2.png')),
    path('apple-touch-icon.png', IconoView.as_view(archivo='registro/app/apple-touch-icon.png')),
    path('apple-touch-icon-precomposed.png', IconoView.as_view(archivo='registro/app/apple-touch-icon.png')),
    path('admin/', admin.site.urls),

    path('escuela/', include('apps.escuela.urls')),
    path('registro/', include('apps.registro.urls')),
    path('asociado/', include('apps.socio.urls')),
    path('inscripcion/', include('apps.inscripcion.urls')),
    path('resultados/', views_resultados.resultados_publico, name='resultados_publico'),
    path('qr/<str:token>/', views_acreditacion.qr_abierto, name='qr_abierto'),
    path('n/<str:codigo>/', views_acreditacion.sticker_abierto, name='sticker_abierto'),
    path('', include('apps.usuarios.urls')),
    path('cuentas/', include('apps.usuarios.urls_social')),
    path('manifest.webmanifest', views_app.manifest, name='app_manifest'),
    path('sw.js', views_app.service_worker, name='app_sw'),
    path('offline/', views_app.offline, name='app_offline'),
    path('app/', views_app.instalar, name='app_instalar'),
    path('privacidad/', TemplateView.as_view(template_name='privacidad.html'), name='privacidad'),
    #path('accounts/', include('django.contrib.auth.urls')),
    path('emails/', include('apps.emails.urls')),
    path('tesoreria/', include('apps.tesoreria.urls')),
    path('avisos/', include('apps.avisos.urls')),
    path('aprobaciones/', include('apps.requisitos.urls')),
    path('ckeditor', include('ckeditor_uploader.urls')),


]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler404 = "apps.socio.views.error_404_view"
