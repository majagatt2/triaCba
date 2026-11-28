from django.urls import path

from . import views

urlpatterns = [
    path('', views.tablero, name='tesoreria_tablero'),
    path('movimientos/', views.movimientos, name='tesoreria_movimientos'),
    path('movimientos/nuevo/', views.movimiento_form, name='tesoreria_movimiento_nuevo'),
    path('movimientos/<int:pk>/', views.movimiento_form, name='tesoreria_movimiento_editar'),
    path('movimientos/<int:pk>/borrar/', views.movimiento_borrar, name='tesoreria_movimiento_borrar'),
    path('transferencias/nueva/', views.transferencia_form, name='tesoreria_transferencia_nueva'),
    path('transferencias/<int:pk>/anular/', views.transferencia_anular, name='tesoreria_transferencia_anular'),
    path('cajas/<int:pk>/', views.caja, name='tesoreria_caja'),
    path('importar/', views.importar_planilla, name='tesoreria_importar'),
]
