
from django import forms
from .models import Cliente

class ClientForm(forms.ModelForm):
    """
    Formulario básico para la creación de un objeto Client.
    """
    class Meta:
        model = Cliente
        fields = ['nombres', 'apellidos', 'cedula', 'telefono']
        widgets = {
            'nombres': forms.TextInput(attrs={'class': 'form-control'}),
            'apellidos': forms.TextInput(attrs={'class': 'form-control'}),
            'cedula': forms.TextInput(attrs={'class': 'form-control'}),
            'telefono': forms.TextInput(attrs={'class': 'form-control'}),
        }
