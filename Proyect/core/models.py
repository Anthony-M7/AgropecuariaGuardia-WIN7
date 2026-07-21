# core/models.py

from django.db import models
from django.contrib.auth.models import User
from django.conf import settings # ¡Importante!
from django.core.files.storage import FileSystemStorage

class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    
    telefono = models.CharField(max_length=20, blank=True)
    nivel_usuario = models.CharField(choices=[("admin", "Admin"), ("usuario", "Usuario"), ("invitado", "Invitado")], blank=True, max_length=50)
    cargo = models.CharField(choices=[("gerente", "Gerente"), ("supervisor", "Supervisor"), ("empleado", "Empleado")], blank=True, max_length=50)
    fecha_contratacion = models.DateField(null=True, blank=True)
    estado = models.CharField(choices=[("activo", "Activo"), ("inactivo", "Inactivo"), ("suspendido", "Suspendido")], blank=True, max_length=50)

    def __str__(self):
        return self.user.username