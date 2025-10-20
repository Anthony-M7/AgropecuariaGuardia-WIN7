# Nuevos modelos (App: ventas)

from django.db import models
from django.conf import settings
from decimal import Decimal

# Importar modelos del otro módulo
from system.models import Producto, Lote 

# Definición de Choices para el Estado de la Venta
ESTADO_VENTA_CHOICES = [
    ('PENDIENTE', 'Pendiente de Aprobación'),
    ('APROBADA', 'Aprobada (Stock Afectado)'),
    ('DENEGADA', 'Denegada (Venta Cancelada)'),
]


class Cliente(models.Model):
    """Modelo para registrar la información de los clientes."""
    cedula = models.CharField(
        max_length=20, 
        unique=True, 
        verbose_name="Cédula/R.I.F."
    )
    nombres = models.CharField(max_length=100)
    apellidos = models.CharField(max_length=100)
    telefono = models.CharField(
        max_length=20, 
        blank=True, 
        null=True
    )
    fecha_registro = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Cliente"
        verbose_name_plural = "Clientes"
        ordering = ['apellidos', 'nombres']

    def __str__(self):
        return f"{self.nombres} {self.apellidos} ({self.cedula})"
    
    def get_full_name(self):
        return f"{self.nombres} {self.apellidos}"
    
class Venta(models.Model):
    """Cabecera de la factura o transacción de venta."""
    # Relaciones y Tracking
    vendedor = models.ForeignKey(
        "core.profile", 
        on_delete=models.PROTECT,
        verbose_name="Cajero/Vendedor"
    )
    fecha_venta = models.DateTimeField(auto_now_add=True)
    
    cliente = models.ForeignKey(
        Cliente, 
        on_delete=models.PROTECT, # No eliminamos el cliente si tiene ventas
        related_name='ventas',
        null=True,
        blank=True,
        default=13
    )
    estado = models.CharField(
        max_length=15,
        choices=ESTADO_VENTA_CHOICES,
        default='PENDIENTE',
        help_text="Estado actual del flujo de aprobación de la venta."
    )
    tipo_venta = models.TextField(blank=True, choices=[("contado", "Contado"), ("credito", "Crédito")])
    
    # Información de Moneda de la Transacción
    moneda_transaccion = models.CharField(
        max_length=5,
        help_text="Moneda en la que el cliente pagó (USD, BS, COP)."
    )
    
    # 💡 CAMBIO 2: Tasas de cambio capturadas al momento
    tasa_cambio_aplicada = models.DecimalField(
        max_digits=10, 
        decimal_places=4, 
        help_text="Tasa de cambio USD -> Moneda Transacción, aplicada en el momento de la venta."
    )
    tasa_bs_aplicada = models.DecimalField(
        max_digits=10, 
        decimal_places=4, 
        default=Decimal('0.0000'), 
        help_text="Tasa de BS por USD al momento de la venta."
    )
    tasa_cop_aplicada = models.DecimalField(
        max_digits=10, 
        decimal_places=4, 
        default=Decimal('0.0000'), 
        help_text="Tasa de COP por USD al momento de la venta."
    )
    
    # Totales Base (siempre en USD para contabilidad interna)
    subtotal_usd = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    iva_total_usd = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    total_factura_usd = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    
    # Total Final en la Moneda de Transacción (para la factura final)
    total_factura_moneda = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    
    def __str__(self):
        return f"Venta #{self.pk} - {self.estado} | Total: {self.total_factura_moneda} {self.moneda_transaccion}"

    class Meta:
        verbose_name = "Venta"
        verbose_name_plural = "Ventas"

class DetalleVenta(models.Model):
    """Detalles de los productos vendidos en una transacción."""
    venta = models.ForeignKey(Venta, related_name='detalles', on_delete=models.CASCADE)
    producto = models.ForeignKey('system.Producto', on_delete=models.PROTECT) 
    
    # Cantidad y Precio Base
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    precio_base_pesos = models.DecimalField(max_digits=10, decimal_places=2, help_text="Precio de venta unitario en pesos.") 
    
    # Desglose (para la persistencia del cálculo exacto en Pesos)
    subtotal_linea_pesos = models.DecimalField(max_digits=10, decimal_places=2)
    iva_linea_pesos = models.DecimalField(max_digits=10, decimal_places=2)
    tasa_iva_aplicada = models.DecimalField(max_digits=4, decimal_places=2) 
    
    def __str__(self):
        return f"{self.cantidad} x {self.producto.nombre} (Venta #{self.venta.pk})"
    
    class Meta:
        verbose_name = "Detalle de Venta"
        verbose_name_plural = "Detalles de Venta"

class DetalleLoteVenta(models.Model):
    """
    Registra el lote específico y la cantidad de ese lote que fue asignada a una línea de venta.
    """
    detalle_venta = models.ForeignKey(
        DetalleVenta, 
        on_delete=models.CASCADE,
        related_name='lotes_usados'
    )
    lote = models.ForeignKey(
        'system.Lote', 
        on_delete=models.PROTECT # Protege el lote de ser borrado si está en una venta pendiente/aprobada
    )
    cantidad_usada = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text="Cantidad de este lote específico asignada a la venta."
    )
    # Otros campos si son necesarios (Ej: precio_costo_lote)

    def __str__(self):
        return f"Venta {self.detalle_venta.venta.pk} | Lote {self.lote.pk} | Cantidad: {self.cantidad_usada}"


