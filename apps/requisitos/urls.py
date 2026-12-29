from django.urls import path

from apps.requisitos import views, views_asociados, views_carga, views_pago
from apps.socio import views_condicion

urlpatterns = [
    path('', views.escritorio, name='aprobaciones'),
    path('inscripcion/<int:pk>/', views.ficha, name='aprobaciones_ficha'),
    path('requisito/<int:pk>/revisar/', views.revisar, name='requisito_revisar'),
    path('pago/<int:pk>/', views_pago.corregir_pago, name='inscripcion_pago'),
    path('asociados/', views_asociados.lista, name='aprobaciones_asociados'),
    path('asociados/<int:pk>/', views_asociados.ficha, name='aprobaciones_asociado'),
    path('condicion/', views_condicion.lista, name='aprobaciones_condiciones'),
    path('condicion/<int:pk>/', views_condicion.revisar, name='aprobaciones_condicion'),
    path('esperando/', views.esperando, name='aprobaciones_esperando'),
    path('certificados/', views.corregir_certificado, name='aprobaciones_certificados'),
    path('carga/', views_carga.lista, name='carga_inicial'),
    path('carga/<int:pk>/', views_carga.ficha, name='carga_inicial_ficha'),
    path('reenviar/<str:token>/', views.reenviar, name='requisito_reenviar'),
]
