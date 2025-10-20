from django.shortcuts import render
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import render, redirect
from django.urls import reverse
from django.db import transaction
from .forms import *
from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.db.models import Sum, F
from datetime import date
from system.views import aplicar_conversion_precios
from system.models import configuraciones_admin
from moduloVentas.models import Venta
from django.contrib import messages

# Crea una vista de inicio de sesión que usa la plantilla predeterminada de Django
class CustomLoginView(LoginView):
    template_name = 'core/login.html' # Ruta a tu plantilla de login personalizada
    redirect_authenticated_user = True

# Crea una vista de cierre de sesión que redirige a la página principal
class CustomLogoutView(LogoutView):
    next_page = '/' # Redirige a la página principal después de cerrar sesión

def custom_user_create_update(request, pk=None):
    # 1. Determinar si estamos creando o editando
    is_editing = pk is not None
    user_instance = None
    profile_instance = None
    
    if is_editing:
        # Si estamos editando, cargamos las instancias
        user_instance = get_object_or_404(User, pk=pk)
        profile_instance = get_object_or_404(Profile, user=user_instance)

    # 2. Inicializar los formularios con datos POST o instancias existentes
    user_form = UserForm(
        request.POST or None, 
        instance=user_instance,
        # Si estamos editando, excluye la contraseña para evitar que se pida vacío
        exclude_password_if_editing=is_editing 
    )
    
    # Nota: ProfileForm debe manejar los archivos (request.FILES)
    profile_form = ProfileForm(
        request.POST or None, 
        request.FILES or None, 
        instance=profile_instance
    )

    if request.method == 'POST':
        if user_form.is_valid() and profile_form.is_valid():
            with transaction.atomic():
                # 3. Guardar el usuario
                user = user_form.save(commit=False)
                
                # Manejo de la contraseña solo si es un nuevo usuario o si se proporcionó una nueva
                if not is_editing or user_form.cleaned_data.get('password'):
                    user.set_password(user_form.cleaned_data['password'])
                
                user.save()

                # 4. Guardar el perfil y asociarlo
                profile = profile_form.save(commit=False)
                profile.user = user
                profile.save()
            
            # 5. Mensajes y Redirección
            action = "actualizado" if is_editing else "creado"
            messages.success(request, f"Usuario {user.username} {action} exitosamente.")
            
            # Redirigir al detalle del usuario, al listado o al login
            return redirect('usuario_detail', pk=user.profile.pk) 
        else:
            messages.error(request, "Por favor, corrige los errores en el formulario.")
    
    # 6. Contexto
    context = {
        'user_form': user_form,
        'profile_form': profile_form,
        'is_editing': is_editing,
        'title': f'Editar Usuario: {user_instance.username}' if is_editing else 'Registrar Nuevo Usuario'
    }
    return render(request, 'registration/custom_add_user.html', context)

def handler404(request, exception):
    return render(request, 'errors/404.html', status=404)

def handler500(request):
    return render(request, 'errors/500.html', status=500)






@login_required
def usuariosList(request):
    """
    Lista todos los perfiles de usuario.
    """
    # Usamos select_related para obtener la información del User en la misma consulta
    perfiles = Profile.objects.select_related('user').all().order_by('user__username')
    
    context = {
        "perfiles": perfiles
    }
    return render(request, "usuarios/usuarios_list.html", context)

@login_required
def usuarioDetail(request, pk):
    perfil = get_object_or_404(Profile.objects.select_related('user'), pk=pk)
    
    # --- Lógica de DÍAS TRABAJADOS (Mantenida) ---
    dias_trabajados = None
    hoy = date.today()
    if perfil.fecha_contratacion:
        try:
            diferencia = hoy - perfil.fecha_contratacion
            dias_trabajados = diferencia.days
        except Exception:
            dias_trabajados = 0
            
    # --- Lógica de CONFIGURACIÓN Y MONEDA (Mantenida) ---
    configuracion_moneda = [0, 'USD', 0] # Default fallback
    moneda_simulada = "$" # Default fallback
    try:
        config = configuraciones_admin.objects.first() 
        if config:
            configuracion_moneda = [
                config.tasa_cambio_bs, 
                config.mostrar_precios,
                config.tasa_cambio_cop
            ]
            # Asignar la moneda de referencia para mostrarla en el template
            if config.mostrar_precios == 'BS':
                moneda_simulada = "Bs"
            elif config.mostrar_precios == 'COP':
                moneda_simulada = "COP $"
            else:
                moneda_simulada = "$" # USD
        # ... ( manejo de errores omitido por brevedad ) ...
    except Exception:
        pass # Usar valores de fallback

    ventas_aprobadas = Venta.objects.filter(
        vendedor=perfil, 
        estado__in=['APROBADA', 'COMPLETADA'] # Ajusta los estados según tu modelo
    )
    
    # Suma el monto total de las ventas aprobadas
    ventas_totales_usd = ventas_aprobadas.aggregate(total=Sum('total_factura_usd'))['total'] or 0.00
    
    # Convertir el total a la moneda de visualización (simulada)
    ventas_totales_data = aplicar_conversion_precios(ventas_totales_usd, configuracion_moneda)
    ventas_totales_simuladas = ventas_totales_data['salario_display_formatted']

    # 2. Últimas Ventas (Preview)
    # Obtener las 5 ventas más recientes, ordenadas por fecha descendente
    ultimas_ventas_qs = ventas_aprobadas.order_by('-fecha_venta')[:5]
    
    ultimas_ventas_list = []
    for venta in ultimas_ventas_qs:
        # Convertir el monto de cada venta a la moneda simulada
        monto_convertido = aplicar_conversion_precios(venta.total_factura_usd, configuracion_moneda)
        
        ultimas_ventas_list.append({
            'fecha': venta.fecha_venta, 
            'monto': monto_convertido['salario_display_formatted'], # Monto convertido
            'cliente': venta.cliente.nombres if venta.cliente else 'Público General', # Asume que Venta tiene un campo 'cliente'
        })
    
    # ==========================================================
    
    context = {
        "perfil": perfil,
        # Variables de Ventas Reales
        "ventas_totales": ventas_totales_simuladas,
        "ultimas_ventas": ultimas_ventas_list,
        "moneda_simulada": moneda_simulada, # Pasar la moneda para el template
        
        "hoy": hoy,
        "dias_trabajados": dias_trabajados,
    }
    return render(request, "usuarios/usuario_detail.html", context)

