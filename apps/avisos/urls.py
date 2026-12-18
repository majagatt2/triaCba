from django.urls import path

from apps.avisos import views

urlpatterns = [
    path('', views.mis_avisos, name='mis_avisos'),
    path('<int:pk>/', views.abrir, name='abrir_aviso'),
    path('leer-todos/', views.leer_todos, name='leer_avisos'),
    path('contador/', views.contador, name='avisos_contador'),
]
