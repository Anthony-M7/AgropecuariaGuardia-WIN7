from django.db import models

# Create your models here.
# models.py (aplicación ventas)

# Definición de Choices para el Estado del CRÉDITO
ESTADO_CREDITO_CHOICES = [
    ('PENDIENTE', 'Pendiente de Pago'),
    ('PAGADO', 'Totalmente Cancelado'),
    ('MORA', 'En Mora'),
]

class SaldoVentaCredito(models.Model):
    """Rastrea el saldo pendiente y el estado de pago de una venta a crédito."""
    venta = models.OneToOneField(
        'moduloVentas.Venta', 
        on_delete=models.CASCADE, 
        related_name='saldo_credito',
        limit_choices_to={'tipo_venta': 'credito'} # Solo ventas a crédito
    )
    saldo_pendiente_moneda = models.DecimalField(
        max_digits=18, 
        decimal_places=2,
        default=0.00,
        verbose_name="Saldo Pendiente"
    )
    estado_pago = models.CharField(
        max_length=15,
        choices=ESTADO_CREDITO_CHOICES,
        default='PENDIENTE',
        verbose_name="Estado del Crédito"
    )
    
    class Meta:
        verbose_name = "Saldo de Crédito"
        verbose_name_plural = "Saldos de Crédito"
        
    def __str__(self):
        return f"Crédito #{self.venta.pk} | Saldo: {self.saldo_pendiente_moneda}"
    
class AbonoCredito(models.Model):
    venta = models.ForeignKey(
        'moduloVentas.Venta', 
        on_delete=models.CASCADE, 
        related_name='abonos'
    )
    cliente = models.ForeignKey(
        'moduloVentas.Cliente', 
        on_delete=models.CASCADE, 
        related_name='abonos_realizados'
    )
    monto_abonado = models.DecimalField(
        max_digits=18, 
        decimal_places=2,
        verbose_name="Monto Abonado"
    )
    fecha_abono = models.DateTimeField(
        auto_now_add=True
    )
    
    class Meta:
        verbose_name = "Abono a Crédito"
        verbose_name_plural = "Abonos a Crédito"

    def __str__(self):
        return f"Abono de {self.monto_abonado} COP a Venta #{self.venta.pk}"