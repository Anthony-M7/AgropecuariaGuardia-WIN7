from django.urls import path
from .views import *
from django.contrib.auth import views as auth_views

urlpatterns = [
    # Rutas de autenticación
    path('', CustomLoginView.as_view(), name='login'),
    path('logout/', CustomLogoutView.as_view(), name='logout'),

    # Rutas personalizadas para la recuperación de contraseña
    path('password_reset/',
        auth_views.PasswordResetView.as_view(),
        name='password_reset'),
    path('password_reset/done/',
        auth_views.PasswordResetDoneView.as_view(),
        name='password_reset_done'),
    path('reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(),
        name='password_reset_confirm'),
    path('reset/done/',
        auth_views.PasswordResetCompleteView.as_view(),
        name='password_reset_complete'),

    path('register/', custom_user_create_update, name='custom_user_add'),
    path('usuarios/editar/<int:pk>/', custom_user_create_update, name='usuario_update'),

    path('usuarios/', usuariosList, name='usuarios_list'),
    path('usuarios/<int:pk>/', usuarioDetail, name='usuario_detail'),
]

