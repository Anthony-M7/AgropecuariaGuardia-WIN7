# app_name/context_processors.py

from .models import configuraciones_admin 
from decimal import Decimal

# Define un objeto Decimal para forzar la precisión de 2 decimales
TWO_PLACES = Decimal('0.00')

def global_config(request):
    """
    Inyecta el objeto de configuración único y la lista de factores en el contexto de la plantilla,
    asegurando que las tasas sean cadenas con precisión de 2 decimales.
    """
    try:
        config_obj = configuraciones_admin.objects.first()
        if not config_obj:
            config_obj = configuraciones_admin.objects.create(
                tasa_cambio_cop=Decimal('3900.00'), 
                tasa_cambio_bs=Decimal('160.00'), 
                mostrar_precios='USD'
            )
            
        # 💡 CORRECCIÓN: Usar .quantize() para forzar la precisión de 2 decimales
        # y luego str() para convertirlo a una cadena limpia.
        configuracionStr = [
            # Tasa BS (Factor 0)
            str(config_obj.tasa_cambio_bs.quantize(TWO_PLACES)), 
            
            # Moneda Display (Factor 1)
            config_obj.mostrar_precios,
            
            # Tasa COP (Factor 2)
            str(config_obj.tasa_cambio_cop.quantize(TWO_PLACES)),
        ]

    except Exception as e:
        # Fallback
        config_obj = None
        configuracionStr = [None, 'USD', None] 

    return {
        'configuracion_obj': config_obj,
        'configuracionStr': configuracionStr,
    }