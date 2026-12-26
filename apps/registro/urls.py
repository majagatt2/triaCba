from . import views
from apps.registro.views import bienvenida, ir_index2, adminWeb
from django import views
from django.urls import path
from apps.registro import views_anexo, views_config, views_hoy
from apps.registro.views import PersonasList,SociosList,SociosListAsamblea,AsociadoPagosList,AsociadoPagosEscuelaList,AsociadoPagosEscuelaList_mensual,AsociadoCtaCteList,AsociadosPublicoList,AsociadosEscuelaList,EventosList,InscriptosList,InscriptosPublicoList,EntrenadoresList,ResumenViews,ResumenViewsEscuela,SeguroListAsociados,SeguroListEntrenadores,SeguroListInscriptos,KempesList,AgenciaList
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth.decorators import login_required
from django.views.generic import TemplateView
from apps.registro.views_vencimientos import AsociadosAVencer



urlpatterns = [

    path('index',login_required(bienvenida), name='index'),
    path('ayuda/', login_required(TemplateView.as_view(template_name='registro/ayuda.html')), name='ayuda'),
    path('asociados_a_vencer/', login_required(AsociadosAVencer.as_view()), name='asociados_a_vencer'),

    path('adminWeb', login_required(adminWeb), name='adminWeb'),

    path('hoy/', views_hoy.hoy, name='hoy'),
    path('para_terceros/', views_config.para_terceros, name='para_terceros'),
    path('configuracion/', views_config.configuracion, name='configuracion'),
    path('configuracion/modulo/<slug:clave>/', views_config.modulo_cambiar, name='modulo_cambiar'),
    path('emails_automaticos/', views_hoy.emails_automaticos, name='emails_automaticos'),
    path('personas/buscar/', views_hoy.buscar, name='persona_buscar'),
    path('persona/<str:cuil>/', views_hoy.ficha, name='persona_ficha'),
    path('persona/<str:cuil>/nota/', views_hoy.nota, name='persona_nota'),
    path('nota/<int:pk>/borrar/', views_hoy.nota_borrar, name='persona_nota_borrar'),

    path('ir_index2', login_required(ir_index2), name='index2'),

    path('lista_personas/', login_required(PersonasList.as_view()), name = 'lista_personas'),

    path('lista_asociado', SociosList.as_view(), name='lista_asociados'),

    path('lista_asociado_asamblea', SociosListAsamblea.as_view(), name='lista_asociados_asamblea'),

    path('lista_pagos_socios/', login_required(AsociadoPagosList.as_view()),name='lista_pagos_socios'),

    path('lista_pagos_escuelaAdmin/', login_required(AsociadoPagosEscuelaList.as_view()),name='lista_pagos_escuelaAdmin'),

    path('lista_pagos_escuelaAdmin_mensual/', login_required(AsociadoPagosEscuelaList_mensual.as_view()),
         name='lista_pagos_escuelaAdmin_mensual'),

    path('cta_cte_socios/', login_required(AsociadoCtaCteList.as_view()),
         name='cta_cte_socios'),

    path('lista_escuela/', login_required(AsociadosEscuelaList.as_view()), name='lista_escuela'),

    path('lista_eventos/', login_required(EventosList.as_view()), name='lista_eventos'),

    path('lista_inscriptos_admin/<pk>', login_required(InscriptosList.as_view()), name='lista_inscriptos_admin'),

    path('lista_inscriptos_publico/', InscriptosPublicoList.as_view(),
         name='lista_inscriptos_publico'),

    path('lista_asociados_publico/', AsociadosPublicoList.as_view(),
         name='lista_asociados_publico'),

    path('lista_entrenadores/', login_required(EntrenadoresList.as_view()), name='lista_entrenadores'),

    path('resumen/', login_required(ResumenViews.as_view()), name='resumen'),

    path('estad_escuela/', login_required(ResumenViewsEscuela.as_view()), name='estad_escuela'),

    path('seguro_asociados/', SeguroListAsociados.as_view(), name='seguro_asociados'),

    path('seguro_entrenadores/', SeguroListEntrenadores.as_view(),name='seguro_entrenadores'),

    path('seguro_inscriptos/', SeguroListInscriptos.as_view(),name='seguro_inscriptos'),

    path('lista_kempes/', KempesList.as_view(),
         name='lista_kempes'),
    path('lista_agencia/', AgenciaList.as_view(),
         name='lista_agencia'),
    path('anexo_agencia/', views_anexo.anexo_agencia, name='anexo_agencia'),






]

urlpatterns += static(settings.MEDIA_URL, document_root= settings.MEDIA_ROOT)
