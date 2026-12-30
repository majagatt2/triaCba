from django.urls import path
from django import views
from django.conf import settings
from django.conf.urls.static import static
#from apps.inscripcion.views import *
from apps.inscripcion.views import EventosListDetalles, EventosList, EventosPublicoList,InscripcionEventoUsuarioList,InscripcionEventoCreate, InscripcionEventoList,InscripcionEventoListPublico, listPruebas, InscripcionPublicoEventoCreate, inscripcion_recibida, cuil_registrado
from django.contrib.auth.decorators import login_required
from apps.inscripcion.views_acreditacion import acreditacion_inicio, acreditacion_evento, acreditacion_leer_qr
from apps.inscripcion.views_stickers import stickers_inicio, stickers_pdf, stickers_impresa, stickers_eliminar
from apps.inscripcion import views_resultados as vr


urlpatterns = [

    path('pruebas/', listPruebas,name='pruebas'),

    path('eventos/', login_required(EventosList.as_view()), name='eventos'),

    path('eventos_publico/', EventosPublicoList.as_view(), name='eventos_publico'),

    path('inscribirme/<pk>', login_required(InscripcionEventoCreate.as_view()), name='inscribirme'),

    path('inscripcion_publico/<pk>', InscripcionPublicoEventoCreate.as_view(), name='inscripcion_publico'),

    path('lista_inscriptos/<pk>',InscripcionEventoListPublico.as_view(), name='lista_inscriptos'),

    path('cuil_registrado/', cuil_registrado, name='cuil_registrado'),
    path('inscripcion_recibida/<int:pk>/', inscripcion_recibida, name='inscripcion_recibida'),

    path('mis_inscripciones/', login_required(InscripcionEventoList.as_view()), name='mis_inscripciones'),
    path('eventos_detalles/<parametro>', EventosListDetalles.as_view(), name='eventos_detalles'),

    # mesa de acreditacion del evento (staff o grupo Acreditador)
    path('acreditacion/', acreditacion_inicio, name='acreditacion'),
    path('acreditacion/<int:pk>/', acreditacion_evento, name='acreditacion_evento'),
    path('acreditacion/<int:pk>/leer_qr/', acreditacion_leer_qr, name='acreditacion_leer_qr'),
    path('acreditacion/stickers/', stickers_inicio, name='acreditacion_stickers'),
    path('acreditacion/stickers/<int:pk>/pdf/', stickers_pdf, name='acreditacion_stickers_pdf'),
    path('acreditacion/stickers/<int:pk>/impresa/', stickers_impresa, name='acreditacion_stickers_impresa'),
    path('acreditacion/stickers/<int:pk>/eliminar/', stickers_eliminar, name='acreditacion_stickers_eliminar'),

    # cronometraje: Excel para Time Control, resultados de la carrera y "Mis carreras"
    path('timecontrol/<int:pk>/excel/', vr.exportar_timecontrol, name='exportar_timecontrol'),
    path('resultados/evento/<int:pk>/', vr.resultados_evento, name='resultados_evento'),
    path('resultados/revisar/<int:pk>/', vr.resultados_revisar, name='resultados_revisar'),
    path('mis_carreras/', vr.mis_carreras, name='mis_carreras'),
    path('carreras/', vr.carreras, name='carreras'),

]


urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
