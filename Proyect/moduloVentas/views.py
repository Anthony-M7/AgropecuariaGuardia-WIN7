from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.views.decorators.http import require_POST, require_http_methods
from django.http import JsonResponse, HttpResponseBadRequest, HttpResponse
from decimal import Decimal
import json
from django.db.models import Q, F, IntegerField, OuterRef,  Sum, OuterRef, Subquery, DecimalField
from django.views.decorators.csrf import csrf_exempt
from django.db import transaction
from django.db.models.functions import Coalesce

# Asegúrate de que estas importaciones sean correctas para tu estructura de proyecto:
# from tu_app_de_configuracion.models import configuraciones_admin
from .models import *
from system.models import *
from clientes.models import *
from .forms import *
from weasyprint import HTML, CSS # Si usas Django-WeasyPrint o WeasyPrint puro
from django.template.loader import get_template
from django.utils import timezone
from django.utils.timezone import localtime

MONEDAS_DISPONIBLES = ['USD', 'BS', 'COP']
# --------------------------------------------------------------------------

# Función auxiliar para obtener las tasas desde la configuración
def get_current_exchange_rates():
    """
    Obtiene las tasas de cambio activas desde el modelo configuraciones_admin.
    Retorna un dict con las tasas BS y COP, asumiendo USD = 1.0.
    """
    try:
        # Asumo que solo hay un registro de configuración o tomas el más reciente/primero
        config = configuraciones_admin.objects.latest('id') 
        return {
            'USD': Decimal('1.0'),
            'BS': config.tasa_cambio_bs,
            'COP': config.tasa_cambio_cop, # COP es la moneda local en este ejemplo
        }
    except configuraciones_admin.DoesNotExist:
        # Fallback seguro en caso de que no haya configuraciones
        return {
            'USD': Decimal('1.0'),
            'BS': Decimal('1.0'),
            'COP': Decimal('1.0'),
        }




# Definición de estados de Lote (para filtrar correctamente)
ESTADO_AGOTADO = 'AGOTADO'
ESTADO_DISPONIBLE = 'DISPONIBLE'
ESTADO_VENCIDO = 'VENCIDO'

ESTADO_DISPONIBLE = 'DISPONIBLE'
ESTADO_INGRESADO = 'INGRESADO'

@login_required
def crearVenta(request):
    """
    Muestra el formulario de la caja registradora.
    Prepara la data inicial de moneda/tasas y lista de productos (solo lotes DISPONIBLES).
    """
    
    # 1. Obtener la configuración actual y tasas
    try:
        config = configuraciones_admin.objects.first()
        if not config:
            # Si no hay config, usamos valores predeterminados seguros
            tasas_data = {'BS': Decimal('0.0000'), 'COP': Decimal('0.0000'), 'USD': Decimal('1.0000'), 'moneda_default': 'USD'}
            config_moneda_default = 'USD'
        else:
            tasas_data = {
                'BS': config.tasa_cambio_bs,
                'COP': config.tasa_cambio_cop,
                'USD': Decimal('1.0000'), 
                'moneda_default': config.mostrar_precios, 
            }
            config_moneda_default = config.mostrar_precios
            
    except Exception as e:
        # Esto captura errores de modelo/conexión y usa defaults
        print(f"Error al cargar configuración: {e}")
        tasas_data = {'BS': Decimal('0.0000'), 'COP': Decimal('0.0000'), 'USD': Decimal('1.0000'), 'moneda_default': 'USD'}
        config_moneda_default = 'USD'

    # 2. Obtener la lista de productos y calcular el stock disponible
    # Solo listamos productos que tienen al menos 1 unidad en lotes DISPONIBLES.
    
    # Filtramos los Lotes que están DISPONIBLE y tienen stock > 0
    # Luego, agrupamos por producto para sumar el stock.
    productos_con_stock = Lote.objects.filter(
        estado_lote=ESTADO_DISPONIBLE,
        cantidad_actual__gt=0
    ).values('producto').annotate(
        stock_disponible=Sum('cantidad_actual')
    )
    
    # Extraemos los IDs de los productos con stock disponible
    productos_ids = [item['producto'] for item in productos_con_stock]
    stock_map = {item['producto']: item['stock_disponible'] for item in productos_con_stock}
    
    # Obtenemos los datos de Producto solo para aquellos que tienen stock en lotes DISPONIBLES
    productos_qs = Producto.objects.filter(id__in=productos_ids).values(
        'id', 'nombre', 'precio_venta', 'tasa_iva'
    )

    # 3. Formatear la lista de productos para el JSON (incluyendo el stock calculado)
    productos_list_data = []
    for producto in productos_qs:
        producto_data = {
            'id': producto['id'],
            'nombre': producto['nombre'],
            'precio_venta': str(producto['precio_venta']), # JSON no maneja Decimal, debe ser string
            'tasa_iva': str(producto['tasa_iva']),
            'stock_disponible': str(stock_map.get(producto['id'], 0)) # Añadimos el stock calculado
        }
        productos_list_data.append(producto_data)


    # 4. Preparar el contexto
    context = {
        # Convertimos Decimal a string para serializar a JSON
        'tasas_json': json.dumps({k: str(v) for k, v in tasas_data.items()}),
        'productos_json': json.dumps(productos_list_data), # Pasamos la lista con el stock
        'monedas_permitidas': ['USD', 'BS', 'COP'],
        'moneda_default': config_moneda_default,
        'estado_venta_default': 'PENDIENTE', # Para usar en la API si es necesario
    }
    
    return render(request, "ventas/crear_venta.html", context)


@require_http_methods(["GET"])
def buscar_producto_api(request):
    """
    API OPTIMIZADA: Busca productos por nombre/ID, considerando stock RESERVADO (PENDIENTE)
    y ajustando el precio a la moneda de visualización configurada.
    """
    query = request.GET.get('q', '').lower().strip()
    
    if len(query) < 2:
        return JsonResponse([], safe=False)

    # 1. OBTENER CONFIGURACIÓN Y TASAS
    try:
        # Asegúrate de importar configuraciones_admin
        from system.models import configuraciones_admin 
        config = configuraciones_admin.objects.latest('id')
        MONEDA_DISPLAY = config.mostrar_precios
        TASA_COP_USD = config.tasa_cambio_cop # Valor de 1 USD en COP (ej: 4200)
        TASA_BS_USD = config.tasa_cambio_bs  # Valor de 1 USD en BS (ej: 17)
    except Exception:
        # Fallback si no hay configuración
        MONEDA_DISPLAY = 'COP'
        TASA_COP_USD = Decimal('1.0')
        TASA_BS_USD = Decimal('1.0')

    # 2. LÓGICA DE CONVERSIÓN EN EL ORM (Precio base es Producto.precio_venta en COP)
    if MONEDA_DISPLAY == 'COP':
        conversion_factor = Decimal('1.0')
    elif MONEDA_DISPLAY == 'USD':
        # COP a USD: 95000 COP / 4200 COP/USD
        conversion_factor = TASA_COP_USD
    elif MONEDA_DISPLAY == 'BS':
        # COP a BS: (95000 COP / 4200 COP/USD) * 17 BS/USD
        conversion_factor = TASA_BS_USD
    else:
        conversion_factor = Decimal('1.0')

    # 3. Cálculo de Stock y Precio Display (resto de la lógica sin cambios)
    reservado_qs = DetalleVenta.objects.filter(
        producto_id=OuterRef('pk'), 
        venta__estado='PENDIENTE' 
    ).values('producto_id').annotate(
        reservado_total=Sum('cantidad', output_field=IntegerField())
    ).values('reservado_total')
    
    productos_qs = Producto.objects.filter(
        Q(nombre__icontains=query) | Q(codigoBarras__iexact=query) 
    ).annotate(
        stock_total=Coalesce(Sum('lote__cantidad_actual', filter=Q(lote__estado_lote='DISPONIBLE')), 0, output_field=IntegerField()),
        cantidad_reservada=Coalesce(Subquery(reservado_qs, output_field=IntegerField()), 0, output_field=IntegerField())
    ).annotate(
        stock_disponible=F('stock_total') - F('cantidad_reservada'),
        
        # 💡 ANOTACIÓN CRÍTICA: Calcular el precio ajustado en la moneda de display
        precio_display=F('precio_venta') / conversion_factor
        
    ).filter(
        stock_disponible__gt=0 
    ).values(
        'id', 'nombre', 'precio_venta', 'tasa_iva', 'stock_disponible', 'precio_display' 
    ).distinct()[:10]

    # 4. Adaptar la salida para el frontend
    productos_list = []
    for p in productos_qs:
        productos_list.append({
            'id': p['id'],
            'nombre': p['nombre'],
            # 💡 ENVIAR EL PRECIO CONVERTIDO EN ESTE CAMPO
            'precio_venta': str(p['precio_display']), 
            
            'tasa_iva': p['tasa_iva'],
            'stock_disponible': p['stock_disponible'],
            'lote__cantidad_actual': p['stock_disponible']
        })

    return JsonResponse(productos_list, safe=False)


def seleccionar_lotes_para_venta(producto_pk, cantidad_requerida):
    lotes_disponibles = Lote.objects.filter(
        producto_id=producto_pk, 
        estado_lote=ESTADO_DISPONIBLE
    ).order_by('fecha_entrada') # FIFO: Los más antiguos primero

    cantidad_pendiente = cantidad_requerida
    lotes_seleccionados = []
    
    # 1. Verificar stock total
    stock_total = lotes_disponibles.aggregate(total=Sum('cantidad_actual'))['total'] or 0
    if cantidad_requerida > stock_total:
        raise ValueError(f"Stock insuficiente. Disponible: {stock_total}, Requerido: {cantidad_requerida}")

    # 2. Asignar las cantidades a los lotes (FIFO)
    for lote in lotes_disponibles:
        if cantidad_pendiente == 0:
            break
            
        cantidad_de_este_lote = min(cantidad_pendiente, lote.cantidad_actual)
        
        lotes_seleccionados.append({
            'lote_pk': lote.pk,
            'cantidad_aplicada': cantidad_de_este_lote
        })
        
        cantidad_pendiente -= cantidad_de_este_lote

    return lotes_seleccionados

@csrf_exempt 
@login_required
def procesar_venta_api(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            detalles_data = data.get('detalles', [])
            moneda_pago = data.get('moneda_pago')
            cliente_id = data.get('cliente_id')
            
            # PARÁMETROS DEL FRONTEND
            tipo_venta = data.get('tipo_venta', 'contado') 
            moneda_base_display = data.get('moneda_base_display') 

            if not detalles_data:
                return JsonResponse({"error": "El carrito está vacío."}, status=400)
            
            # BÚSQUEDA DEL CLIENTE Y TASAS
            cliente_obj = None
            if cliente_id:
                try:
                    cliente_obj = Cliente.objects.get(pk=cliente_id) 
                except Exception:
                    pass 

            tasas_actuales = get_current_exchange_rates() 

            subtotal_usd = Decimal('0.00')
            iva_total_usd = Decimal('0.00')
            
            tasa_cop_por_usd = tasas_actuales.get('COP', Decimal('0.0000'))
            tasa_bs_por_usd = tasas_actuales.get('BS', Decimal('0.0000'))
            
            if tasa_cop_por_usd <= 0:
                return JsonResponse({"error": "La Tasa de COP por USD es inválida o cero. Configure la tasa."}, status=400)


            detalles_para_guardar = []
            
            for item in detalles_data:
                producto = get_object_or_404(Producto, pk=item['producto_id']) 
                cantidad = Decimal(str(item['cantidad']))
                
                precio_base_cop = Decimal(str(producto.precio_venta))
                
                try:
                    lotes_asignados = seleccionar_lotes_para_venta(producto.pk, cantidad)
                except ValueError as e:
                    # Captura el error de stock insuficiente dentro de seleccionar_lotes_para_venta
                    return JsonResponse({"error": str(e)}, status=400)

                # OBTENER STOCK DISPONIBLE
                stock_disponible = Lote.objects.filter(
                    producto=producto, 
                    estado_lote=ESTADO_DISPONIBLE
                ).aggregate(total=Sum('cantidad_actual'))['total'] or 0

                if cantidad > stock_disponible:
                    return JsonResponse({"error": f"Stock insuficiente para {producto.nombre}. Max: {stock_disponible}"}, status=400)
                
                tasa_iva = Decimal(str(producto.tasa_iva)) / Decimal('100.0')
                
                subtotal_linea_usd = precio_base_cop * cantidad
                iva_linea_usd = subtotal_linea_usd * tasa_iva
                
                subtotal_usd += subtotal_linea_usd
                iva_total_usd += iva_linea_usd
                
                detalles_para_guardar.append({
                    'producto': producto,
                    'cantidad': cantidad,
                    # Precio en USD para el registro contable del detalle
                    'precio_base_pesos': precio_base_cop.quantize(Decimal('0.01')), 
                    'subtotal_linea_pesos': subtotal_linea_usd.quantize(Decimal('0.01')),
                    'iva_linea_pesos': iva_linea_usd.quantize(Decimal('0.01')),
                    'tasa_iva_aplicada': Decimal(str(producto.tasa_iva)).quantize(Decimal('0.01')),
                    'lotes_asignados': lotes_asignados
                })

            total_factura_usd = subtotal_usd + iva_total_usd
            
            # Tasa de la moneda de pago (USD -> Moneda Transacción). Ej: 1 USD = 17.0 BS
            tasa_pago = tasas_actuales.get(moneda_pago, Decimal('1.0'))
            
            # Total que se cobra al cliente = Total USD * Tasa de Pago
            total_factura_moneda = total_factura_usd

            # 3. CREACIÓN DE LA VENTA (Venta Model)
            venta = Venta.objects.create(
                vendedor=request.user.profile,
                cliente=cliente_obj,
                estado='PENDIENTE', 
                tipo_venta=tipo_venta, 
                moneda_transaccion=moneda_pago,
                
                # tasa_cambio_aplicada es USD -> Moneda Transacción (Tasa de Pago)
                tasa_cambio_aplicada=tasa_pago.quantize(Decimal('0.0001')), 
                tasa_bs_aplicada=tasa_bs_por_usd.quantize(Decimal('0.0001')),
                tasa_cop_aplicada=tasa_cop_por_usd.quantize(Decimal('0.0001')),
                
                # Totales siempre en USD para contabilidad interna
                subtotal_usd=subtotal_usd.quantize(Decimal('0.01')),
                iva_total_usd=iva_total_usd.quantize(Decimal('0.01')),
                total_factura_usd=total_factura_usd.quantize(Decimal('0.01')),
                
                # Total final en la moneda en que pagó el cliente
                total_factura_moneda=total_factura_moneda
            )

            # 3. CREACIÓN DE LOS DETALLES y SUB-DETALLES DE LOTE
            for detalle_data in detalles_para_guardar:
                lotes_asignados = detalle_data.pop('lotes_asignados', [])
                
                # Crea el DetalleVenta principal (asumo que DetalleVenta ya está importado)
                detalle_venta = DetalleVenta.objects.create(venta=venta, **detalle_data)
                
                # 💡 CREAR UN REGISTRO SECUNDARIO PARA EL LOTE ASIGNADO
                for asignacion in lotes_asignados:
                    
                    DetalleLoteVenta.objects.create(
                        detalle_venta=detalle_venta,
                        lote_id=asignacion['lote_pk'],
                        cantidad_usada=asignacion['cantidad_aplicada']
                    )

            return JsonResponse({
                "message": "Venta registrada como PENDIENTE de aprobación.", 
                "venta_id": venta.pk, 
                "total_factura": total_factura_moneda # Retorna el total en la moneda de pago
            }, status=201)

        except json.JSONDecodeError:
            return JsonResponse({"error": "Formato JSON inválido."}, status=400)
        except Exception as e:
            return JsonResponse({"error": f"Error interno: {str(e)}"}, status=500)
    
    return HttpResponse(status=405)



@login_required
def lista_ventas(request):
    """
    Muestra el listado de ventas con filtros, búsqueda y estadísticas de hoy.
    """
    # 1. Filtros Base y Optimización de Consulta
    ventas = Venta.objects.select_related('vendedor__user', 'cliente').order_by('-fecha_venta')
    
    # 2. Búsqueda por Número de Venta (PK)
    query = request.GET.get('q')
    if query:
        # La búsqueda se realiza por el PK (número de venta) o por nombre de vendedor/cliente
        if query.isdigit():
            # Si es un número, busca por PK
            ventas = ventas.filter(pk=query)
        else:
            # Si es texto, busca en vendedor (username) o cliente (nombres/apellidos/cédula)
            ventas = ventas.filter(
                Q(vendedor__user__username__icontains=query) |
                Q(cliente__nombres__icontains=query) |
                Q(cliente__apellidos__icontains=query) |
                Q(cliente__cedula__icontains=query)
            )

    # 3. Filtrado por Estado (si se envía el parámetro 'estado')
    estado_filtro = request.GET.get('estado')
    if estado_filtro and estado_filtro != 'todos':
        ventas = ventas.filter(estado=estado_filtro.upper()) # Asegura mayúsculas
        
    # 4. Filtrado por Tipo de Venta (si se envía el parámetro 'tipo')
    tipo_filtro = request.GET.get('tipo')
    if tipo_filtro and tipo_filtro != 'todos':
        ventas = ventas.filter(tipo_venta=tipo_filtro)
        
    now = localtime(timezone.now())
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)

    ventas_hoy = Venta.objects.filter(
        fecha_venta__gte=start_of_day,
        fecha_venta__lte=now
    )
    
    stats = {
        'total_ingresadas_hoy': ventas_hoy.count(),
        'aprobadas_hoy': ventas_hoy.filter(estado='APROBADA').count(),
        'pendientes_hoy': ventas_hoy.filter(estado='PENDIENTE').count(),
    }

    # 6. Priorizar PENDIENTES
    # Muestra las pendientes primero, luego las demás ordenadas por fecha.
    # Usamos order_by('-fecha_venta') al inicio, podemos usar sort() o una doble ordenación si es crucial.
    # Una forma de forzar las PENDIENTES al inicio es la siguiente, aunque es más compleja.
    # Simplificamos: nos aseguramos que las más recientes sigan arriba, pero el usuario puede filtrar por PENDIENTE.

    context = {
        'ventas': ventas,
        'es_gerente': is_manager(request.user),
        'stats': stats,
        'q_query': query if query else '',
        'estado_filtro': estado_filtro if estado_filtro else 'todos',
        'tipo_filtro': tipo_filtro if tipo_filtro else 'todos',
    }
    return render(request, 'ventas/lista_ventas.html', context)

@login_required
def detalle_venta(request, venta_id):
    """Muestra el detalle de una venta, incluyendo conversiones históricas."""
    venta = get_object_or_404(Venta.objects.select_related('vendedor__user', 'cliente'), pk=venta_id)
    detalles = venta.detalles.select_related('producto')
    
    # Lógica de eliminación (si eres gerente y el estado no es APROBADA)
    es_gerente = request.user.profile.cargo == 'gerente'
    
    if request.method == 'POST':
        # Asumiendo que esta es la lógica para eliminar (la vista debe ser /ventas/eliminar/<pk>/)
        if es_gerente and venta.estado != 'APROBADA':
            venta.delete()
            # Asume que tienes un sistema de mensajes flash
            # messages.success(request, f"Venta #{pk} eliminada exitosamente.")
            return redirect('ventas:lista_ventas') # Redirige a la lista de ventas
        # Si no es gerente o ya está aprobada, ignorar POST o mostrar error.
        # messages.error(request, "No tienes permiso para eliminar esta venta o ya está aprobada.")
        return redirect('ventas:detalle_venta', pk=venta_id)
        
    # --- Lógica de Conversión de Monedas ---
    
    # 1. Definir las tasas históricas
    # La tasa de USD siempre es 1.00
    tasas_historicas = {
        'USD': venta.tasa_cop_aplicada, 
        'BS': venta.tasa_bs_aplicada,
        'COP': Decimal('1.0'),
    }
    
    # 2. Calcular los totales convertidos para el selector
    totales_convertidos = {}
    
    for moneda in MONEDAS_DISPONIBLES:
        tasa = tasas_historicas.get(moneda, Decimal('0.0000'))

        total_convertido = venta.total_factura_usd / tasa
        
        # Lógica para mostrar la tasa en el mensaje histórico
        tasa_display = f"{tasa.quantize(Decimal('0.0001'))}"

        totales_convertidos[moneda] = {
            'total': total_convertido.quantize(Decimal('0.01')),
            'tasa': tasa_display,
            'es_original': moneda == venta.moneda_transaccion,
        }

    # 3. Crear el mensaje de tasa histórica para la alerta azul
    if venta.moneda_transaccion == 'COP':
        mensaje_tasa_historica = "Esta venta fue calculada en USD (Moneda Base). Las tasas de BS y COP mostradas son solo referenciales históricas."
    if venta.moneda_transaccion == 'USD':
        tasa_original = totales_convertidos[venta.moneda_transaccion]['tasa']
        mensaje_tasa_historica = (
            f"El total fue procesado originalmente en **{venta.moneda_transaccion}** "
            f"usando la Tasa Histórica: **1 USD = {tasa_original} COP**."
        )
    if venta.moneda_transaccion == 'BS':
        tasa_original = totales_convertidos[venta.moneda_transaccion]['tasa']
        mensaje_tasa_historica = (
            f"El total fue procesado originalmente en **{venta.moneda_transaccion}** "
            f"usando la Tasa Histórica: ** 1 Bs = {tasa_original} COP **."
        )

    context = {
        'venta': venta,
        'detalles': detalles,
        'es_gerente': es_gerente,
        'totales_convertidos': totales_convertidos,
        'mensaje_tasa_historica': mensaje_tasa_historica,
    }
    
    return render(request, 'ventas/detalle_venta.html', context)



@login_required
def generar_factura_pdf(request, venta_pk):
    """
    Genera el documento PDF de la factura para una venta específica.
    Compatible con WeasyPrint 53.3 (para Python 3.8 portable).
    """
    venta = get_object_or_404(Venta, pk=venta_pk)
    detalles = DetalleVenta.objects.filter(venta=venta).select_related('producto')

    moneda_transaccion = venta.moneda_transaccion
    tasas = {
        "USD": venta.tasa_cop_aplicada,
        "BS": venta.tasa_bs_aplicada
    }

    if moneda_transaccion != "COP":
        venta.total_convertido = venta.total_factura_moneda / tasas.get(moneda_transaccion, 1)
        venta.iva_convertido = venta.iva_total_usd / tasas.get(moneda_transaccion, 1)
        tasa_aplicada = tasas.get(moneda_transaccion, "N/A")
    else:
        venta.total_convertido = venta.total_factura_moneda
        venta.iva_convertido = venta.iva_total_usd
        tasa_aplicada = "N/A (Moneda Local)"

    context = {
        'venta': venta,
        'detalles': detalles,
        'cliente': venta.cliente,
        'vendedor': venta.vendedor,
        'total_final': venta.total_convertido,
        'iva_final': venta.iva_convertido,
        'subtotal_final': venta.total_convertido - venta.iva_convertido,
        'tasa_aplicada': tasa_aplicada,
    }

    # Renderizamos la plantilla HTML
    template = get_template('ventas/factura_pdf.html')
    html_content = template.render(context)

    # Creamos la respuesta HTTP como PDF
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="factura_V{venta_pk}.pdf"'

    # Generamos el PDF (compatible con WeasyPrint 53.3)
    HTML(string=html_content, base_url=request.build_absolute_uri()).write_pdf(
        response,
        stylesheets=[CSS(string='@page { size: A4; margin: 2cm; }')]
    )

    return response


# ======================================================
# ✅ GENERAR TALONARIO PDF
# ======================================================

@login_required
def generar_talonario_pdf(request):
    """
    Genera un PDF con el listado de productos agrupados por Área de Almacén,
    mostrando el precio de venta directo (en COP).
    Compatible con WeasyPrint 53.3.
    """
    moneda_display = 'COP'
    simbolo_moneda = 'COP'

    productos_qs = Producto.objects.filter(precio_venta__isnull=False).annotate(
        stock_total=Coalesce(
            Sum(
                'lote__cantidad_actual',
                filter=Q(lote__estado_lote__in=[ESTADO_DISPONIBLE, ESTADO_INGRESADO])
            ),
            Decimal('0.00'),
            output_field=DecimalField()
        )
    ).order_by('area__nombre', 'nombre')

    areas = AreaAlmacen.objects.prefetch_related(
        models.Prefetch('producto_set', queryset=productos_qs, to_attr='productos_en_area')
    ).all().order_by('nombre')

    context = {
        'areas': areas,
        'fecha_generacion': timezone.now(),
        'simbolo_moneda': simbolo_moneda,
        'moneda': moneda_display,
        'logo_path': settings.STATIC_URL + 'img/logo_empresa.png',
    }

    template = get_template('inventario/talonario_pdf.html')
    html_content = template.render(context)

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="Talonario_Precios_{timezone.now().strftime("%Y%m%d")}.pdf"'

    HTML(string=html_content, base_url=request.build_absolute_uri()).write_pdf(
        response,
        stylesheets=[CSS(string='@page { size: A4; margin: 1.5cm; }')]
    )

    return response


# --- Lógica para el Gerente (Aprobar/Denegar Venta) ---
# Función simple para verificar si el usuario es un 'gerente'
def is_manager(user):
    # Ajusta esta función a la lógica de roles de tu sistema
    return user.is_superuser or user.profile.cargo == 'gerente' 


@login_required
@user_passes_test(is_manager)
@transaction.atomic # CRÍTICO: Garantiza que el stock y el saldo se afecten correctamente o se reviertan.
def aprobar_venta(request, venta_id):
    """
    Aprueba una venta pendiente, afecta el stock utilizando las referencias
    de los DetalleLoteVenta previamente asignadas y, si es a crédito, 
    inicializa el saldo pendiente.
    """
    venta = get_object_or_404(Venta, pk=venta_id)

    if venta.estado != 'PENDIENTE':
        return JsonResponse({"error": f"La venta ya está {venta.estado}."}, status=400)
    
    lotes_a_actualizar = []
    
    try:
        # 1. AFECTACIÓN DE STOCK (USANDO REFERENCIAS PRE-ASIGNADAS)
        # -----------------------------------------------------------
        # Nota: El related_name de DetalleVenta a Venta es 'detalles'
        for detalle_venta in venta.detalles.select_related('producto'): 
            
            # El related_name del ForeignKey de DetalleLoteVenta a DetalleVenta es 'lotes_usados'
            for detalle_lote in detalle_venta.lotes_usados.select_related('lote'):
                
                lote = detalle_lote.lote 
                cantidad_a_restar = detalle_lote.cantidad_usada
                
                # Validación de contingencia
                if cantidad_a_restar > lote.cantidad_actual:
                    raise Exception(f"Error de stock: El lote {lote.pk} del producto {lote.producto.nombre} "
                                    f"solo tiene {lote.cantidad_actual} disponible, pero se requieren {cantidad_a_restar}.")
                
                # Restar la cantidad y verificar si se agota
                lote.cantidad_actual -= cantidad_a_restar
                if lote.cantidad_actual <= 0:
                    lote.estado_lote = ESTADO_AGOTADO 
                
                lotes_a_actualizar.append(lote)

        # 2. GUARDAR LOTES Y ACTUALIZAR ESTADO DE VENTA
        # -----------------------------------------------------------
        for lote in lotes_a_actualizar:
            lote.save()
            
        venta.estado = 'APROBADA'
        venta.save()
        
        # 3. 💡 INICIALIZACIÓN DEL SALDO DE CRÉDITO (NUEVA LÓGICA)
        # -----------------------------------------------------------
        if venta.tipo_venta == 'credito':
            # Verificamos si el saldo ya existe (doble chequeo)
            if not hasattr(venta, 'saldo_credito'): 
                
                saldo_inicial = venta.total_factura_moneda
                
                # Inicializamos el saldo pendiente en el nuevo modelo
                # Asumo que SaldoVentaCredito y AbonoCredito están importados
                SaldoVentaCredito.objects.create(
                    venta=venta,
                    saldo_pendiente_moneda=saldo_inicial,
                    estado_pago='PENDIENTE' # Estado inicial de pago
                )
        
        # 4. RESPUESTA EXITOSA
        return JsonResponse({"message": "Venta aprobada y stock actualizado correctamente."}, status=200)

    except Exception as e:
        # La excepción revierte el descuento de stock y la inicialización del saldo
        return JsonResponse({"error": f"Error al procesar el inventario: {str(e)}"}, status=400)

@login_required
@user_passes_test(is_manager)
def denegar_venta(request, venta_id):
    """
    Deniega una venta pendiente, eliminándola sin afectar el stock.
    """
    venta = get_object_or_404(Venta, pk=venta_id)
    
    # CRÍTICO: La denegación no debe afectar el inventario, solo borrar la referencia
    # a la reserva (DetalleLoteVenta) y la venta.
    
    if venta.estado != 'PENDIENTE':
        return JsonResponse({"error": f"Solo se pueden denegar ventas en estado PENDIENTE. Estado actual: {venta.estado}"}, status=400)
        
    # La eliminación en cascada (CASCADE) debe borrar:
    # 1. Venta
    # 2. DetalleVenta (relacionado a Venta)
    # 3. DetalleLoteVenta (relacionado a DetalleVenta)
    venta.delete()
    
    return JsonResponse({"message": "Venta denegada y eliminada correctamente. El stock no fue afectado."}, status=200)



# Clientes
def client_list_and_search(request):
    if request.method == 'GET':
        # Buscamos por el parámetro 'id' (asumiendo que es la identificación única)
        search_id = request.GET.get('cedula')
        
        if not search_id:
            # Petición mal formada si falta el parámetro 'id'
            return JsonResponse({'error': 'Parámetro de búsqueda "id" requerido.'}, status=400)

        try:
            # Intentamos encontrar un cliente por el campo 'identification' o 'cedula'
            # Usaremos 'identification' ya que es el nombre del campo en el modelo original
            client = Cliente.objects.get(cedula=int(search_id))
            
            # Cliente encontrado: Devolvemos los datos del cliente con estado 200 OK
            response_data = {
                'status': 'found',
                'message': 'Cliente encontrado.',
                'client': {
                    'id': client.pk,
                    'nombres': client.nombres,
                    'apellidos': client.apellidos,
                    'cedula': client.cedula,
                    'telefono': client.telefono,
                }
            }
            return JsonResponse(response_data, status=200)

        except Cliente.DoesNotExist:
            # Cliente NO encontrado: Devolvemos estado 404 Not Found
            response_data = {
                'status': 'not_found',
                'message': f'Cliente con ID "{search_id}" no encontrado. Por favor, créelo.',
            }
            return JsonResponse(response_data, status=404)
        
    # Si no es GET, devolvemos un error de método no permitido
    return JsonResponse({'error': 'Solo se permite el método GET para la búsqueda.'}, status=405)

# --- API DE CREACIÓN (Manejo de POST) ---
def client_create_api(request):

    if request.method == 'POST':
        try:
            # Intentar cargar el cuerpo de la petición como JSON
            data = json.loads(request.body)
        except json.JSONDecodeError:
            return HttpResponseBadRequest(JsonResponse({'error': 'Cuerpo de petición no es un JSON válido'}, status=400))
        
        # Inicializar el formulario con los datos JSON
        form = ClientForm(data)
        
        if form.is_valid():
            # Guardar el nuevo cliente en la base de datos
            client = form.save()
            
            # Devolver el objeto creado en formato JSON (status 201 Creado)
            response_data = {
                'message': 'Cliente creado exitosamente.',
                'status': 'found',
                'client': {
                'id': client.pk,
                'nombres': client.nombres,
                'apellidos': client.apellidos,
                'cedula': client.cedula,
                'telefono': client.telefono,
                }
            }
            return JsonResponse(response_data, status=201)
        else:
            # Devolver errores de validación del formulario
            return JsonResponse({'errors': form.errors}, status=400)
    
    # Si no es POST, no se permite la operación
    return JsonResponse({'error': 'Solo se permite el método POST para la creación.'}, status=405)