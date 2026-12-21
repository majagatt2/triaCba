from django.urls import path

from apps.requisitos import views, views_carga

urlpatterns = [
    path('', views.escritorio, name='aprobaciones'),
    path('inscripcion/<int:pk>/', views.ficha, name='aprobaciones_ficha'),
    path('requisito/<int:pk>/revisar/', views.revisar, name='requisito_revisar'),
    path('esperando/', views.esperando, name='aprobaciones_esperando'),
    path('certificados/', views.corregir_certificado, name='aprobaciones_certificados'),
    path('carga/', views_carga.lista, name='carga_inicial'),
    path('carga/<int:pk>/', views_carga.ficha, name='carga_inicial_ficha'),
    path('reenviar/<str:token>/', views.reenviar, name='requisito_reenviar'),
]
