from django import views
from django.urls import path, include
from . import views
from apps.socio.views import *
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth.decorators import login_required
from django.views.generic import RedirectView
from apps.socio import views_condicion, views_emmac


urlpatterns = [

    
    path('socios/', AsociadosList.as_view(), name='socios'),
    path('asociarse/', login_required(AsociadoCreate.as_view()), name='asociarse'),
    path('editar_socio/<pk>/', login_required(AsociadoEditar.as_view()), name='editar_socio'),
    path('pagos/', login_required(AsociadoPagoCreate.as_view()), name='pagos'),
    path('leer-comprobante/', views.leer_comprobante, name='leer_comprobante'),
    path('mensaje/', login_required(views.mensaje), name='mensaje'),
    
    # la lista vieja ahora es el historico (cuota asociativa + escuela, solo los pagos propios)
    path('lista_pagos_socio/', RedirectView.as_view(pattern_name='historico_pagos'), name='lista_pagos_socio'),
    path('historico_pagos/', login_required(views.historico_pagos), name='historico_pagos'),
    
    path('verificar/<str:token>/', views.verificar_carnet, name='verificar_carnet'),
    path('condicion/', views_condicion.pedir, name='cambiar_condicion'),
    path('carnet/', login_required(AsociadoCertifList.as_view()), name='carnet'),
    # EMMAC: historial del atleta y revision del staff (18/12/2026)
    path('emmac/', views_emmac.mis_emmac, name='mis_emmac'),
    path('emmac/a-verificar/', views_emmac.a_verificar, name='emmac_a_verificar'),
    path('emmac/<int:pk>/revisar/', views_emmac.revisar, name='emmac_revisar'),
    
   

    
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL,
                          document_root=settings.MEDIA_ROOT)

handler404 = "apps.socio.views.error_404_view"
