# system/templatetags/math_filters.py

from django import template
from decimal import Decimal

# Instanciar la librería de tags
register = template.Library()

@register.filter
def sub(value, arg):
    """
    Resta el argumento (arg) del valor (value).
    Uso: {{ value|sub:arg }}
    """
    try:
        # Intentar convertir ambos a Decimal para precisión financiera
        val = Decimal(str(value))
        arg_val = Decimal(str(arg))
        return val - arg_val
    except:
        # Si la conversión falla (ej. valor es None), devolvemos el valor original
        return value