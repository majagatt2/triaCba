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
from django.views.generic import TemplateView

from apps.registro import views_app



urlpatterns = [
    path('admin/', admin.site.urls),

    path('escuela/', include('apps.escuela.urls')),
    path('registro/', include('apps.registro.urls')),
    path('asociado/', include('apps.socio.urls')),
    path('inscripcion/', include('apps.inscripcion.urls')),
    path('resultados/', views_resultados.resultados_publico, name='resultados_publico'),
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
    path('ckeditor', include('ckeditor_uploader.urls')),


]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler404 = "apps.socio.views.error_404_view"
