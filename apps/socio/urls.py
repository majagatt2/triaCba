from django import views
from django.urls import path, include
from . import views
from apps.socio.views import *
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth.decorators import login_required
from django.views.generic import RedirectView


urlpatterns = [

    
    path('socios/', AsociadosList.as_view(), name='socios'),
    path('asociarse/', login_required(AsociadoCreate.as_view()), name='asociarse'),
    path('editar_socio/<pk>/', login_required(AsociadoEditar.as_view()), name='editar_socio'),
    path('pagos/', login_required(AsociadoPagoCreate.as_view()), name='pagos'),
    path('mensaje/', login_required(views.mensaje), name='mensaje'),
    
    # la lista vieja ahora es el historico (cuota asociativa + escuela, solo los pagos propios)
    path('lista_pagos_socio/', RedirectView.as_view(pattern_name='historico_pagos'), name='lista_pagos_socio'),
    path('historico_pagos/', login_required(views.historico_pagos), name='historico_pagos'),
    
    path('verificar/<str:token>/', views.verificar_carnet, name='verificar_carnet'),
    path('carnet/', login_required(AsociadoCertifList.as_view()), name='carnet'),
    
   

    
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL,
                          document_root=settings.MEDIA_ROOT)

handler404 = "apps.socio.views.error_404_view"
