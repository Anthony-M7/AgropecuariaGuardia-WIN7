from django.urls import path
from . import views

urlpatterns = [
    path('clientes/', views.lista_clientes, name='lista_clientes'),    
    path('clientes/detalle/<int:cliente_pk>/', views.detalle_cliente_modal_api, name='detalle_cliente_modal_api'),
    path('clientes/procesar-abono/', views.procesar_abono_api, name='procesar_abono_api'),
]