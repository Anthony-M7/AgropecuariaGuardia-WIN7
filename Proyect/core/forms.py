from django.contrib.auth.models import User
from core.models import Profile
from django import forms

# Crea un formulario para el modelo de Usuario
class UserForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ['username', 'email', 'password', 'first_name', 'last_name']
        widgets = {
            'password': forms.PasswordInput()
        }

    def __init__(self, *args, **kwargs):
        # Usamos un argumento customizado para saber si estamos editando
        self.exclude_password_if_editing = kwargs.pop('exclude_password_if_editing', False) 
        super().__init__(*args, **kwargs)
        
        # Si estamos editando, hacemos que la contraseña no sea requerida
        if self.instance and self.instance.pk and self.exclude_password_if_editing:
            self.fields['password'].required = False
            self.fields['password'].widget.attrs['placeholder'] = 'Dejar en blanco para no cambiar'

# Crea un formulario para el modelo de Perfil
class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ['telefono', 'nivel_usuario', 'cargo', 'fecha_contratacion', 'estado']

    fecha_contratacion = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))