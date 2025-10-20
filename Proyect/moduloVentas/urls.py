from django.urls import path
from . import views

# Asegúrate de usar un app_name para evitar conflictos de nombres con otras aplicaciones
app_name = 'ventas'

urlpatterns = [
    # 1. URL para mostrar el formulario/interfaz POS de creación de venta
    path('buscar_producto/', views.buscar_producto_api, name='buscar_producto_api'),
    path('crear/', views.crearVenta, name='crear_venta'),
    
    # 2. URL para manejar el envío de datos AJAX y procesar la transacción
    # Esta es la URL que usamos en el fetch del JavaScript: /ventas/procesar/
    path('api/procesar/', views.procesar_venta_api, name='procesar_venta_api'),
    path('api/venta/<int:venta_id>/aprobar/', views.aprobar_venta, name='aprobar_venta'),
    path('api/venta/<int:venta_id>/denegar/', views.denegar_venta, name='denegar_venta'),

    path('detalles_venta/<int:venta_id>/', views.detalle_venta, name='detalle_venta'),
    path('lista_ventas/', views.lista_ventas, name='lista_ventas'),
    
    path('api/registrar_cliente/', views.client_create_api, name='registrar_cliente_api'),
    path('api/buscar_clientes/', views.client_list_and_search, name='buscar_cliente_api'),
    
    path('factura/pdf/<int:venta_pk>/', views.generar_factura_pdf, name='generar_factura_pdf'),
    path('talonario/pdf/', views.generar_talonario_pdf, name='generar_talonario_pdf'),
    
    # Si tienes otras vistas como listas o reportes, irían aquí:
    # path('lista/', views.lista_ventas_view, name='lista_ventas'),
]