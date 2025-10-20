# system/utils.py (Ejemplo)
from decimal import Decimal

def aplicar_conversion_inversa(valor_display, moneda_display, configuracionStr):
    """
    Convierte un valor de precio desde la moneda de display (USD, BS o COP) 
    a la Moneda Base (COP).
    """
    try:
        tasa_bs_por_usd = Decimal(configuracionStr[0]) 
        tasa_cop_por_usd = Decimal(configuracionStr[2])
    except (IndexError, ValueError, TypeError, Decimal.InvalidOperation):
        raise ValueError("Configuración de tasas de cambio no válida.") 

    # 1. Si el valor ya está en COP, no se requiere conversión
    if moneda_display == 'COP':
        return valor_display

    # 2. Convertir de Moneda de Display a USD
    if moneda_display == 'USD':
        valor_en_usd = valor_display
    elif moneda_display == 'BS':
        # De BS a USD: BS / Tasa_BS_x_USD
        if tasa_bs_por_usd == Decimal('0.0000'):
            raise ZeroDivisionError("Tasa de cambio BS/USD no puede ser cero.")
        valor_en_usd = valor_display / tasa_bs_por_usd
    else:
        raise ValueError(f"Moneda de display '{moneda_display}' no soportada para conversión inversa.")
        
    # 3. Convertir de USD a COP (Moneda Base)
    # USD a COP: USD * Tasa_COP_x_USD
    valor_en_base_cop = valor_en_usd * tasa_cop_por_usd
    
    return valor_en_base_cop.quantize(Decimal('0.0001'))
