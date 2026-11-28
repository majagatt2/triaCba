from . import views
from apps.escuela.views import EscuelaPagosList, EscuelaPagoCreate
from django.urls import path
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth.decorators import login_required
from django.views.generic import RedirectView


urlpatterns = [

   
    # la lista vieja traia los pagos de todos: ahora va al historico de pagos del atleta
    path('lista_pagos_escuela/', RedirectView.as_view(pattern_name='historico_pagos'),
         name='lista_pagos_escuela'),
    
    path('pagos_escuela/', login_required(EscuelaPagoCreate.as_view()), name='pagos_escuela'),

   



]

urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
