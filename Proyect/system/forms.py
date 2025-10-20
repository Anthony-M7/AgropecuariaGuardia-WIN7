from django import forms
from .models import Producto, Etiqueta

# Formulario principal para el modelo Producto
class ProductoForm(forms.ModelForm):
    # Campo M2M (ManyToManyField) para seleccionar etiquetas existentes
    etiquetas = forms.ModelMultipleChoiceField(
        queryset=Etiqueta.objects.all(),
        # APLICAMOS LA CLASE AL WIDGET AQUÍ, NO EN EL TEMPLATE
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}), 
        required=False,
        label="Etiquetas Existentes" 
    )
    
    # Campo para crear nuevas etiquetas (ya tiene 'form-control')
    nuevas_etiquetas = forms.CharField(
        required=False, 
        label="Crear Nuevas Etiquetas (separadas por comas)",
        widget=forms.TextInput(attrs={'class': 'form-control'})
    )
    
    class Meta:
        model = Producto
        exclude = () 
        fields = [
            'nombre', 'codigoBarras', 'codigoProducto', 'descripcion', 
            'area', 'proveedor_principal', 'unidad_medida', 'tasa_iva',
            'precio_venta', 'costo_promedio_referencia', 'stock_minimo', 
            'etiquetas', "peso_cantidad"
        ]
        widgets = {
            'descripcion': forms.Textarea(attrs={'rows': 3}),
        }