# central_proyect/urls.py

from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('core.urls')),
    path('', include('system.urls')),
    path('ventas/', include('moduloVentas.urls', namespace='ventas')), 
    path('client/', include('clientes.urls')), 
    path('estadisticas/', include('estadisticas.urls')), 
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

handler404 = 'core.views.handler404'
handler500 = 'core.views.handler500'