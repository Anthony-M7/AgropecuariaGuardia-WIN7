from django.urls import path
from . import views

urlpatterns = [
    path('contabilidad/', views.reportes_contables, name='reportes_contables'),
    path('contabilidad/pdf/', views.generar_reporte_pdf, name='generar_reporte_pdf'),
]