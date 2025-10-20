# dashboard/urls.py

from django.urls import path
from . import views

urlpatterns = [
    path('welcome/', views.page_info, name='welcome'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('productos/', views.productos, name='productos'),
    path('productos/<str:categoria>/', views.productosCategoria, name='productosCategoria'),
    path('detalles_producto/<int:pk>/', views.productosDetails, name='detailsProducts'),
    path('ventaDetallada/<int:pk>/', views.ventaDetallada, name='venderDetallado'),

    path('configuracion/guardar/', views.guardar_configuracion, name='guardar_configuracion'),
    path('producto/guardar/', views.registrar_producto, name='crearProducto'),
    path('lotes/agregar/<int:producto_pk>/', views.agregar_lote, name='agregar_lote'),
    path(
        'lote/<int:pk>/estado/<str:nuevo_estado>/', 
        views.cambiar_estado_lote, 
        name='cambiar_estado_lote'
    ),

    # URL para manejar la edición del precio
    path('productos/editar-precio/<int:pk>/', views.editar_precio, name='editar_precio'),
    path('api/buscar-producto/', views.buscar_producto_dashboard_api, name='buscar_producto_dashboard_api'),
]