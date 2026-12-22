from django.urls import path

from . import catalogos, views, views_conciliar

urlpatterns = [
    path('', views.tablero, name='tesoreria_tablero'),
    path('movimientos/', views.movimientos, name='tesoreria_movimientos'),
    path('movimientos/nuevo/', views.movimiento_form, name='tesoreria_movimiento_nuevo'),
    path('movimientos/<int:pk>/', views.movimiento_form, name='tesoreria_movimiento_editar'),
    path('movimientos/<int:pk>/borrar/', views.movimiento_borrar, name='tesoreria_movimiento_borrar'),
    path('transferencias/nueva/', views.transferencia_form, name='tesoreria_transferencia_nueva'),
    path('transferencias/<int:pk>/anular/', views.transferencia_anular, name='tesoreria_transferencia_anular'),
    path('cajas/<int:pk>/', views.caja, name='tesoreria_caja'),
    path('catalogos/<slug:tipo>/', catalogos.catalogo, name='tesoreria_catalogo'),
    path('catalogos/<slug:tipo>/<int:pk>/', catalogos.catalogo, name='tesoreria_catalogo_editar'),
    path('catalogos/<slug:tipo>/<int:pk>/activar/', catalogos.catalogo_activar, name='tesoreria_catalogo_activar'),
    path('nacion/', views_conciliar.nacion, name='tesoreria_nacion'),
    path('conciliar/', views_conciliar.conciliar, name='tesoreria_conciliar'),
    path('conciliar/<int:pk>/unir/', views_conciliar.unir, name='tesoreria_unir'),
    path('conciliar/pago/<slug:clave>/', views_conciliar.buscar_ingreso, name='tesoreria_buscar_ingreso'),
    path('conciliar/ingreso/<int:pk>/', views_conciliar.buscar_pago, name='tesoreria_buscar_pago'),
    path('conciliar/separar/<int:pk>/', views_conciliar.separar, name='tesoreria_separar'),
    path('importar/', views.importar_planilla, name='tesoreria_importar'),
    path('movimientos/asignar/', views.asignar, name='tesoreria_asignar'),
    path('mercadopago/actualizar/', views.mp_actualizar, name='tesoreria_mp_actualizar'),
    path('movimientos/<int:pk>/a-caja/', views.convertir_en_entrega, name='tesoreria_movimiento_a_caja'),
]
