from django.shortcuts import render, get_object_or_404
from django.db.models import Sum, Case, When, F, DecimalField, Q
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.db import transaction
import json
from decimal import Decimal
from .models import *
from moduloVentas.models import Venta, Cliente
from django.db.models.functions import Coalesce  
from system.models import configuraciones_admin

# Create your views here.
# views.py (aplicación ventas)

@login_required
def lista_clientes(request):

    query = request.GET.get('q')

    clientes_con_credito = Cliente.objects.filter(
        ventas__tipo_venta='credito', # Filtramos ventas que son a crédito
    ).annotate(
        saldo_total_pendiente=Sum('ventas__saldo_credito__saldo_pendiente_moneda'),
    ).filter(
        saldo_total_pendiente__gt=Decimal('0.00')
    ).distinct().order_by('nombres')

    if query:
        clientes_con_credito = clientes_con_credito.filter(
            Q(nombres__icontains=query) |
            Q(cedula__icontains=query)
        )

    cuenta_total = clientes_con_credito.count()
    deuda_total = clientes_con_credito.aggregate(Sum('saldo_total_pendiente'))['saldo_total_pendiente__sum'] or Decimal('0.00')

    context = {
        'clientes': clientes_con_credito,
        'cuenta_total': cuenta_total,
        'deuda_total': deuda_total,
    }
    return render(request, 'clientes/clientes.html', context)


@login_required
def detalle_cliente_modal_api(request, cliente_pk):

    config = configuraciones_admin.objects.first()
    tasaBs = config.tasa_cambio_bs
    tasaCop = config.tasa_cambio_cop

    tasas = {
        "USD": tasaCop,
        "BS": tasaBs
    }

    cliente = get_object_or_404(Cliente, pk=cliente_pk)
    
    # 1. Anotamos el TOTAL PAGADO (suma de todos los abonos a la venta)
    ventas_credito = Venta.objects.filter(
        cliente=cliente,
        tipo_venta='credito',
        estado='APROBADA',
        saldo_credito__estado_pago='PENDIENTE' # Solo las que aún se deben
    ).annotate(
        # 💡 NUEVA ANOTACIÓN: Suma el monto_abonado de todos los abonos asociados a esta venta
        total_pagado=Coalesce(
            Sum('abonos__monto_abonado'), 
            Decimal('0.00'), 
            output_field=DecimalField()
        )
    ).order_by('fecha_venta').values(
        'pk', 
        'fecha_venta', 
        'total_factura_moneda',
        'moneda_transaccion', # 💡 Añadido para consistencia
        saldo_pendiente_monto=F('saldo_credito__saldo_pendiente_moneda'),
        total_abonado=F('total_pagado') # Usamos el alias de la anotación
    )
    
    ventas_list = list(ventas_credito)
    
    saldo_total = sum(v['saldo_pendiente_monto'] for v in ventas_list)
    moneda_ref = 'COP'

    data = {
        'cliente': {
            'nombres': cliente.nombres,
            'apellidos': cliente.apellidos,
            'cedula': cliente.cedula,
            'telefono': cliente.telefono,
            'pk': cliente.pk
        },
        'ventas': [
            {
                'pk': v['pk'],
                'fecha': v['fecha_venta'].strftime("%d/%m/%Y"),
                'total_factura': float(v['total_factura_moneda']),
                'total_abonado': float(v['total_abonado']), # 💡 NUEVO CAMPO
                'saldo': float(v['saldo_pendiente_monto']), 
                'moneda': "COP"
            } 
            for v in ventas_list
        ],
        'saldo_total_pendiente': float(saldo_total),
        'moneda_referencia': moneda_ref
    }
    
    return JsonResponse(data)

@login_required
@transaction.atomic
def procesar_abono_api(request):

    config = configuraciones_admin.objects.first()
    tasaBs = config.tasa_cambio_bs
    tasaCop = config.tasa_cambio_cop

    tasas = {
        "USD": tasaCop,
        "BS": tasaBs
    }

    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            cliente_pk = data.get('cliente_pk')
            monto_abono = Decimal(str(data.get('monto_abono', 0)))
            moneda_abono = data.get('moneda_abono')

            if moneda_abono != 'COP':
                monto_abono = monto_abono * tasas.get(moneda_abono)

            if monto_abono <= 0:
                return JsonResponse({"error": "El monto del abono debe ser positivo."}, status=400)

            cliente = get_object_or_404(Cliente, pk=cliente_pk)
            monto_pendiente = monto_abono
            
            # Obtener ventas a crédito pendientes, uniendo con SaldoVentaCredito
            ventas_a_abonar = Venta.objects.filter(
                cliente=cliente,
                tipo_venta='credito',
                estado='APROBADA',
                # Filtramos por el estado PENDIENTE en el saldo_credito
                saldo_credito__estado_pago='PENDIENTE', 
                saldo_credito__saldo_pendiente_moneda__gt=0
            ).select_related('saldo_credito').order_by('fecha_venta') # 💡 Optimización

            # 1. Aplicar el abono a las ventas más antiguas
            for venta in ventas_a_abonar:
                if monto_pendiente <= 0:
                    break

                saldo_credito = venta.saldo_credito # 💡 Acceso a la instancia OneToOneField
                
                # El abono a esta venta es el mínimo entre lo que queda por abonar y el saldo de la venta
                cantidad_aplicada = min(monto_pendiente, saldo_credito.saldo_pendiente_moneda)

                # 2. Actualizar el saldo pendiente
                saldo_credito.saldo_pendiente_moneda -= cantidad_aplicada
                
                # 3. Registrar el abono total
                AbonoCredito.objects.create(
                    venta=venta,
                    cliente=cliente,
                    monto_abonado=cantidad_aplicada.quantize(Decimal('0.01'))
                )

                # 4. Actualizar el estado de pago si la deuda se cancela
                if saldo_credito.saldo_pendiente_moneda <= Decimal('0.00'):
                    saldo_credito.estado_pago = 'PAGADO' # 💡 CAMBIO CRÍTICO: Usar el campo de la tabla SaldoVentaCredito
                    venta.tipo_venta = "contado"
                    venta.save() # Guardar el cambio en la venta
                
                saldo_credito.save() # Guardamos la instancia de SaldoVentaCredito
                monto_pendiente -= cantidad_aplicada
            
            if monto_pendiente > 0:
                return JsonResponse({"message": f"Abono procesado. Monto sobrante ({monto_pendiente.quantize(Decimal('0.01'))}) no se aplicó.", "sobrante": float(monto_pendiente)}, status=200)

            return JsonResponse({"message": "Abono aplicado exitosamente. Saldo actualizado."}, status=200)

        except json.JSONDecodeError:
            return JsonResponse({"error": "Formato JSON inválido."}, status=400)
        except Exception as e:
            return JsonResponse({"error": f"Error al procesar el abono: {str(e)}"}, status=500)
    
    return JsonResponse({"error": "Método no permitido."}, status=405)



