# dashboard/views.py

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.db.models import Sum, F, Count, Q, Prefetch, DecimalField, OuterRef, Subquery, IntegerField
from django.utils import timezone
from django.utils.timezone import localtime
from django.contrib import messages
from django.db import transaction
from .forms import ProductoForm
from decimal import Decimal, InvalidOperation
from .models import *
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
# from django.db.models.query import QuerySet 
from datetime import date, timedelta # Necesario para manejar la fecha de vencimiento
from django.views.decorators.http import require_POST
from django.db.models.functions import Coalesce, TruncDay
from moduloVentas.models import Venta, DetalleVenta
from decimal import Decimal
from .context_processors import global_config
from .utils import aplicar_conversion_inversa
import json
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

def aplicar_conversion_precios(productos_data, configuracionStr):
    try:
        moneda_referencia = configuracionStr[1] 
        tasa_bs_por_usd = Decimal(configuracionStr[0]) # BS por USD
        tasa_cop_por_usd = Decimal(configuracionStr[2]) # COP por USD
    except (IndexError, ValueError, TypeError, Decimal.InvalidOperation):
        print("Advertencia: Configuración de precios no válida.")
        return productos_data 

    factor_conversion = Decimal('1.0')

    if moneda_referencia == 'USD':
        factor_conversion = tasa_cop_por_usd
    elif moneda_referencia == 'BS':
        if tasa_bs_por_usd == Decimal('0.0000'):
            factor_conversion = tasa_cop_por_usd
            moneda_referencia = 'USD'
        else:
            factor_conversion =  tasa_bs_por_usd
    elif moneda_referencia == 'COP':
        pass
        
    # --- 3. Definir la lógica de conversión y formato ---
    def convertir_producto(producto):
        
        es_escalar = not hasattr(producto, 'precio_venta')
        
        # 💡 Optimización: Identificamos el valor base.
        valor_base = producto.precio_venta if not es_escalar and hasattr(producto, 'precio_venta') else producto
        
        # Manejo de None
        if valor_base is None:
            formatted_output = {
                'precio_display': None,
                'precio_display_formatted': 'N/A',
                'moneda_referencia': moneda_referencia
            }
            if es_escalar:
                # Renombramos claves para escalares (ej. salario)
                formatted_output['salario_display'] = formatted_output.pop('precio_display')
                formatted_output['salario_display_formatted'] = formatted_output.pop('precio_display_formatted')
                return formatted_output
            else:
                producto.precio_display = None
                producto.precio_display_formatted = 'N/A'
                return producto
                
        # Si NO es None, continuamos con el procesamiento
        if es_escalar:
            valor_a_procesar = valor_base
            # Creamos un objeto mock con los valores para evitar errores de Attribute/pk
            class MockOutput: pass
            mock = MockOutput()
            mock.precio_venta = valor_a_procesar # Usamos esta clave para la conversión
            mock.pk = 'ESCALAR'
            producto = mock
        
        try:
            # a) Calculamos el valor convertido (Decimal)
            # Valor_en_COP / Factor_Ajustado = Valor_en_Referencia
            precio_converted = producto.precio_venta / factor_conversion 
            
            # Redondeo para evitar números excesivamente largos en el formato
            producto.precio_display = precio_converted.quantize(Decimal('0.01')) 

            # b) Formateo a string con separadores LA/ES (Punto para miles, Coma para decimales)
            # Aseguramos el redondeo para el string
            precio_str = f"{producto.precio_display:.2f}"
            
            if '.' in precio_str:
                parte_entera, parte_decimal = precio_str.split('.')
            else:
                parte_entera = precio_str
                parte_decimal = '00' 
                
            formatted_entera = format(int(parte_entera), ',').replace(',', '.')
            producto.precio_display_formatted = f"{formatted_entera},{parte_decimal}"
            
        except Exception as e:
            # Fallback en caso de error de cálculo o formato
            print(f"Error al calcular y formatear precio para producto {getattr(producto, 'pk', 'escalar')}: {e}")
            producto.precio_display = valor_base # Usamos el valor base (en COP)
            producto.precio_display_formatted = f"{valor_base:.2f}".replace('.', ',')
            
        # Si era un valor escalar, devolvemos el resultado en formato diccionario
        if es_escalar:
            return {
                'salario_display': producto.precio_display,
                'salario_display_formatted': producto.precio_display_formatted,
                'moneda_referencia': moneda_referencia
            }
        
        return producto

    # --- 4. Aplicar el cálculo: Individual o en Lote ---
    
    # Comprobar si es un iterable (QuerySet o lista)
    if isinstance(productos_data, list) or hasattr(productos_data, '__iter__') and not isinstance(productos_data, (Decimal, int, float)):
        # Si es iterable (para la vista de listado de productos)
        return [convertir_producto(producto) for producto in productos_data]
    else:
        # Si es un objeto individual (o un valor escalar como el salario)
        return convertir_producto(productos_data)

@login_required
def page_info(request):
    return render(request, 'dashboard/page_info.html')

# Asumo esta estructura para el helper de fechas
def get_periodo_fechas(periodo):
    now = localtime(timezone.now())
    if periodo == 'mensual':
        start_date = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end_date = now
        label = "Mensual"
    elif periodo == 'anual':
        start_date = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        end_date = now
        label = "Anual"
    else: # Diario
        start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = now
        label = "Diario"
    return start_date, end_date, label


@login_required
def dashboard(request):
    # Usamos POST o GET para el periodo
    periodo_seleccionado = request.POST.get('periodo') or request.GET.get('periodo', 'diario')
    start_date, end_date, periodo_label = get_periodo_fechas(periodo_seleccionado)
    
    # ----------------------------------------------------
    # 1. Configuración Administrativa y Tasas
    # ----------------------------------------------------
    try:
        config = configuraciones_admin.objects.first()
        if config:
            # config_list: [tasa_bs, moneda_display, tasa_cop]
            config_list = [str(config.tasa_cambio_bs), config.mostrar_precios, str(config.tasa_cambio_cop)]
            moneda_referencia = config.mostrar_precios
        else:
            config_list = ['0.0000', 'COP', '1.0']
            moneda_referencia = 'COP'
    except Exception:
        config = None
        config_list = ['0.0000', 'COP', '1.0']
        moneda_referencia = 'COP'


    # ----------------------------------------------------
    # 2. Filtrar Datos Principales (Ventas y Compras)
    # ----------------------------------------------------
    
    # Ventas: Usamos 'APROBADA' como estado final de la caja
    ventas_aprobadas = Venta.objects.filter(
        fecha_venta__gte=start_date, 
        fecha_venta__lte=end_date,
        estado='APROBADA' 
    )

    # Entradas/Compras: Costo total de los lotes ingresados
    entradas_productos = Lote.objects.filter(
        fecha_entrada__gte=start_date, 
        fecha_entrada__lte=end_date
    )

    # ----------------------------------------------------
    # 3. Cálculos de Agregación (Resumen General y Balance)
    # ----------------------------------------------------
    
    # NOTA: Los campos *_usd en Venta y *_lote en Lote se interpretan como la Moneda Base de Contabilidad (COP)
    
    # Ventas Totales: Asumimos total_factura_usd guarda el total en COP
    ventas_totales_base = ventas_aprobadas.aggregate(
        total=Coalesce(Sum('total_factura_usd'), Decimal('0.00'), output_field=DecimalField())
    )['total']
    
    # Compras/Gastos Totales: Multiplicando costo_unitario_lote por cantidad_actual
    compras_totales_base = entradas_productos.aggregate(
        total=Coalesce(
            Sum(F('costo_unitario_lote') * F('cantidad_historica')), 
            Decimal('0.00'), 
            output_field=DecimalField()
        )
    )['total']
    
    balance_neto_base = ventas_totales_base - compras_totales_base
    
    # 💡 Aplicar Conversión de Precios al Total (Formato display)
    ventas_totales_display = aplicar_conversion_precios(ventas_totales_base, config_list)
    compras_totales_display = aplicar_conversion_precios(compras_totales_base, config_list)
    balance_neto_display = aplicar_conversion_precios(balance_neto_base, config_list)
    

    # ----------------------------------------------------
    # 4. Estadísticas Específicas
    # ----------------------------------------------------

    # Productos más vendidos (Top 3)
    productos_mas_vendidos = DetalleVenta.objects.filter(
        venta__in=ventas_aprobadas
    ).values(
        nombre_producto=F('producto__nombre')
    ).annotate(
        cantidad_total=Sum('cantidad'),
        ingresos_generados=Sum('subtotal_linea_pesos') # Usamos el campo de Pesos/COP
    ).order_by('-cantidad_total', '-ingresos_generados')[:3]
    
    # Empleados con más ventas (Top 3)
    empleados_mas_ventas = ventas_aprobadas.values(
        empleado_nombre=F('vendedor__user__first_name'),
        empleado_apellido=F('vendedor__user__last_name'),
    ).annotate(
        conteo_ventas=Count('pk'),
        total_ventas_base=Sum('total_factura_usd') # Usar el total base (COP)
    ).order_by('-total_ventas_base', '-conteo_ventas')[:3]
    
    # Entradas de Productos Recientes (Últimas 5)
    entradas_recientes = entradas_productos.select_related('producto__unidad_medida').order_by('-fecha_entrada')[:5]

    # Ventas Recientes (Últimas 5)
    ventas_recientes = ventas_aprobadas.select_related('cliente').order_by('-fecha_venta')[:5]
    
    # Datos para el Gráfico (Balance Diario - Últimos 7 días)
    last_week = localtime(timezone.now()) - timedelta(days=7)
    
    # 💡 Lógica del Gráfico: Usamos TruncDay para agrupar por día.
    ventas_por_dia = Venta.objects.filter(
        fecha_venta__gte=last_week,
        estado='APROBADA'
    ).annotate(
        dia=TruncDay('fecha_venta')
    ).values('dia').annotate(
        # AÑADIMOS LA ANOTACIÓN DEL CAMPO ANTES DE USARLO EN .values()
        total_ventas=Coalesce(Sum('total_factura_usd'), Decimal('0.00')) 
    ).values('dia', 'total_ventas').order_by('dia')
        
    # 💡 CORRECCIÓN 2: Compras por Día
    compras_por_dia = Lote.objects.filter(
        fecha_entrada__gte=last_week
    ).annotate(
        dia=TruncDay('fecha_entrada')
    ).values('dia').annotate(
        # AÑADIMOS LA ANOTACIÓN DEL CAMPO ANTES DE USARLO EN .values()
        total_compras=Coalesce(Sum(F('costo_unitario_lote') * F('cantidad_historica')), Decimal('0.00'))
    ).values('dia', 'total_compras').order_by('dia')

    # 💡 CORRECCIÓN 2: Generar el índice de 7 días usando fechas puras
    # El rango de 7 días es estático, basado en last_week
    rango_fechas = [(last_week.date() + timedelta(days=i)) for i in range(7)]
    date_to_index = {d: i for i, d in enumerate(rango_fechas)}
    
    # Preparar datos para Chart.js
    dias_semana = [(last_week + timedelta(days=i)).strftime('%a') for i in range(7)]
    ventas_data = [0.0] * 7 # Usar float para consistencia
    compras_data = [0.0] * 7 

    # 💡 CORRECCIÓN 3: Mapear los resultados del QuerySet al array
    for v in ventas_por_dia:
        # v['dia'] es un datetime.datetime (con hora 00:00:00). Extraemos la fecha pura.
        day_date = v['dia'].date() 
        day_index = date_to_index.get(day_date)
        
        if day_index is not None:
            ventas_data[day_index] = float(v['total_ventas'])
            
    for c in compras_por_dia:
        # c['dia'] es un datetime.datetime (con hora 00:00:00). Extraemos la fecha pura.
        day_date = c['dia'].date() 
        day_index = date_to_index.get(day_date)
        
        if day_index is not None:
            compras_data[day_index] = float(c['total_compras'])
            
    chart_data = {
        'labels': dias_semana,
        'ventas': ventas_data,
        'compras': compras_data,
    }

    # 4a. Productos Bajo Stock Mínimo
    productos_bajo_stock_qs = Producto.objects.annotate(
        stock_vendible=Coalesce(
            Sum('lote__cantidad_actual', filter=Q(lote__estado_lote=ESTADO_DISPONIBLE)),
            Decimal('0.00'),
            output_field=DecimalField()
        )
    ).filter(
        stock_vendible__lt=F('stock_minimo'),   # Stock actual < Mínimo
        stock_minimo__gt=0,                      # Stock mínimo debe ser > 0
        stock_vendible__gt=Decimal('0.00')       # Stock actual > 0
    ).order_by('nombre').values('nombre', 'codigoProducto', 'stock_vendible', 'stock_minimo')
    
    
    # 4b. Lotes Vencidos o Próximos a Vencer (Próximos 30 días)
    fecha_limite_vencimiento = timezone.now().date() + timedelta(days=30)
    
    lotes_vencimiento_qs = Lote.objects.filter(
        Q(estado_lote=ESTADO_VENCIDO) | # Lotes ya vencidos
        Q(fecha_vencimiento__lte=fecha_limite_vencimiento, fecha_vencimiento__isnull=False) # Lotes a vencer pronto
    ).exclude(
        estado_lote=ESTADO_AGOTADO # Ignorar si ya se fue del sistema
    ).select_related('producto').order_by('fecha_vencimiento').values(
        'numero_lote', 'producto__nombre', 'fecha_vencimiento', 'cantidad_actual'
    )
    
    # 4c. Productos Agotados (Stock Total = 0)
    productos_agotados_qs = Producto.objects.annotate(
        stock_vendible=Coalesce(
            Sum('lote__cantidad_actual'),
            Decimal('0.00'),
            output_field=DecimalField()
        )
    ).filter(
        stock_vendible__exact=Decimal('0.00')
    ).order_by('nombre').values('nombre', 'codigoProducto', 'stock_vendible')

    # ----------------------------------------------------
    # 5. Contexto para el Template
    # ----------------------------------------------------
    context = {
        'config': config,
        'periodo_seleccionado': periodo_seleccionado,
        'periodo_label': periodo_label,
        
        # Agregaciones principales
        'ventas_totales': ventas_totales_display['salario_display_formatted'],
        'compras_totales': compras_totales_display['salario_display_formatted'],
        'balance_neto_display': balance_neto_display['salario_display_formatted'],
        'balance_neto_signo': 'text-primary' if balance_neto_base >= 0 else 'text-danger',
        'moneda_referencia': moneda_referencia,
        
        # Estadísticas específicas
        'productos_mas_vendidos': productos_mas_vendidos,
        'empleados_mas_ventas': empleados_mas_ventas,
        'entradas_recientes': entradas_recientes,
        'ventas_recientes': ventas_recientes,
        
        # Datos para Chart.js
        'alerta_stock_bajo': productos_bajo_stock_qs,
        'alerta_vencimiento': lotes_vencimiento_qs,
        'alerta_agotado': productos_agotados_qs,

        'chart_data': json.dumps(chart_data),
    }

    return render(request, 'dashboard/dashboard.html', context)


@require_http_methods(["GET"])
def buscar_producto_dashboard_api(request):
    query = request.GET.get('q', '').strip()
    if len(query) < 2:
        return JsonResponse([], safe=False)

    # 1. Obtener Tasas de Cambio (1 USD = X Moneda)
    try:
        config = configuraciones_admin.objects.first()
        tasa_cop_usd = config.tasa_cambio_cop if config else Decimal('1.0')
        tasa_bs_usd = config.tasa_cambio_bs if config else Decimal('1.0')
    except Exception:
        tasa_cop_usd = Decimal('1.0')
        tasa_bs_usd = Decimal('1.0')

    if tasa_cop_usd <= 0:
        tasa_cop_usd = Decimal('1.0') # Evitar división por cero

    # 2. Filtrar y Anotar Stock Total
    productos_qs = Producto.objects.filter(
        Q(nombre__icontains=query) | 
        Q(codigoBarras__iexact=query) |
        Q(codigoProducto__iexact=query)
    ).annotate(
        # Stock total vendible (DISPONIBLE)
        stock_vendible=Coalesce(
            Sum('lote__cantidad_actual', filter=Q(lote__estado_lote='DISPONIBLE')),
            Decimal('0.00'),
            output_field=DecimalField()
        )
    ).order_by('nombre')[:10]

    # 3. Aplicar Conversiones y Formato
    productos_list = []
    
    for p in productos_qs:
        precio_base_cop = p.precio_venta
        
        # a) COP -> USD: División por Tasa_COP_x_USD
        precio_usd = precio_base_cop / tasa_cop_usd
        
        # b) COP -> BS: (COP / Tasa_COP_x_USD) * Tasa_BS_x_USD
        precio_bs = precio_base_cop / tasa_bs_usd
        
        productos_list.append({
            'id': p.pk,
            'nombre': p.nombre,
            'codigo': p.codigoProducto,
            'stock': float(p.stock_vendible),
            'unidad': p.unidad_medida.abreviatura,
            
            # Precios en las 3 monedas
            'precios': {
                'COP': float(precio_base_cop.quantize(Decimal('0.01'))),
                'USD': float(precio_usd.quantize(Decimal('0.01'))),
                'BS': float(precio_bs.quantize(Decimal('0.01'))),
            }
        })

    return JsonResponse(productos_list, safe=False)


@login_required
def productos(request):
    return render(request, 'inventario/productos.html')






@login_required
def productosCategoria(request, categoria):
    
    # --- Lógica de obtención de configuraciones (CORREGIDA) ---
    try:
        # Obtener el primer (y único) objeto de configuración
        con = configuraciones_admin.objects.first() 
        if con:
            # 💡 CORRECCIÓN: Estructura de configuracionStr como la espera aplicar_conversion_precios
            # [tasa_bs_por_usd (Factor 0), mostrar_precios (Factor 1), tasa_cop_por_usd (Factor 2)]
            configuracionStr = [str(con.tasa_cambio_bs), con.mostrar_precios, str(con.tasa_cambio_cop)]
        else:
            # Fallback robusto (ej: USD 1.0, Tasa COP 3900, Tasa BS 160)
            configuracionStr = ['160.0000', 'USD', '3900.0000'] 
    except Exception:
        # Fallback si falla la base de datos
        configuracionStr = ['160.0000', 'USD', '3900.0000']
    
    search_query = request.GET.get('search', '')
    page = request.GET.get('page', 1) 

    try:
        categoriaDB = AreaAlmacen.objects.get(nombre=categoria)
        
        # ----------------------------------------------------
        # 💡 PASO CLAVE: Anotar la Cantidad Total del Inventario
        # ----------------------------------------------------
        # Filtrar por área y anotar la suma de stock de todos los lotes asociados
        # 1. Definir la subconsulta para sumar la cantidad de lotes
        inventario_sum_subquery = Lote.objects.filter(
            producto_id=OuterRef('pk')
            # Opcional: Puedes añadir aquí el filtro de estado si solo quieres sumar lotes específicos
            # .filter(estado_lote__in=['DISPONIBLE', 'BLOQUEADO', 'INGRESADO'])
        ).values('producto_id').annotate(
            total=Sum('cantidad_actual')
        ).values('total')[:1] # Tomamos el resultado agregado

        productos_list = Producto.objects.filter(area=categoriaDB).annotate(
            cantidad_total_inventario=Subquery(inventario_sum_subquery)
        ).order_by('nombre')

        # Aplicar el filtro de búsqueda
        if search_query:
            productos_list = productos_list.filter(
                Q(nombre__icontains=search_query) |
                Q(codigoProducto__icontains=search_query) |
                Q(codigoBarras__icontains=search_query) |
                Q(etiquetas__nombre__icontains=search_query)
            ).distinct() # 💡 Importante mantener el .distinct() por el filtro M2M

        # Asegurarse de que la lista esté ordenada para una paginación consistente
        productos_list = productos_list.order_by('nombre') 
        
        # ----------------------------------------------------
        # 💡 Aplicar Conversión de Precios (se ejecuta después del cálculo)
        # ----------------------------------------------------
        # Aplica la conversión de COP a la moneda de visualización (moneda base ahora es COP)
        productos_list = aplicar_conversion_precios(productos_list, configuracionStr)


        # ----------------------------------------------------
        # 💡 Configurar y Aplicar Paginación
        # ----------------------------------------------------
        paginator = Paginator(productos_list, 15) 

        try:
            productos_paginados = paginator.page(page)
        except PageNotAnInteger:
            productos_paginados = paginator.page(1)
        except EmptyPage:
            productos_paginados = paginator.page(paginator.num_pages)

    except AreaAlmacen.DoesNotExist:
        # Si la categoría no existe
        productos_paginados = [] 
        categoriaDB = None
        
    except Exception as e:
        # Manejo de cualquier otro error
        print(f"Ocurrió un error inesperado: {e}")
        import traceback
        traceback.print_exc()
        productos_paginados = [] 

    return render(request, 'inventario/productos_categoria.html', {
        'categoria': categoriaDB,
        'productosList': productos_paginados, 
        "configuracion": configuracionStr,
    })

@login_required
def productosDetails(request, pk):
    try:
        config = configuraciones_admin.objects.first() 
        if config:
            configuracionStr = [str(config.tasa_cambio_bs), config.mostrar_precios, str(config.tasa_cambio_cop)]
        else:
            # Fallback si no hay configuración
            configuracionStr = ['160.0000', 'USD', '3900.0000']
    except Exception:
        configuracionStr = ['160.0000', 'USD', '3900.0000'] 

    # Obtener las tasas necesarias
    try:
        tasa_bs_por_usd = Decimal(configuracionStr[0])
        moneda_referencia = configuracionStr[1] 
        tasa_cop_por_usd = Decimal(configuracionStr[2])
    except (InvalidOperation, IndexError):
        moneda_referencia = 'COP'
        tasa_cop_por_usd = Decimal('1.0')
        tasa_bs_por_usd = Decimal('1.0')

    producto = get_object_or_404(
        Producto.objects.annotate(
            cantidad_total_inventario=Sum('lote__cantidad_actual') 
        ), 
        pk=pk
    )

    hoy = date.today() 

    ultimo_lote = Lote.objects.filter(producto=producto).order_by('-fecha_entrada').first()

    costo_ultimo_lote_base = ultimo_lote.costo_unitario_lote if ultimo_lote else Decimal('0.0000')

    producto = aplicar_conversion_precios(producto, configuracionStr)
    factor_division = Decimal('1.0')

    if moneda_referencia == 'USD':
        factor_division = tasa_cop_por_usd
    elif moneda_referencia == 'BS':
        if tasa_bs_por_usd != Decimal('0.0000'):
            factor_division = tasa_bs_por_usd
        else:
            factor_division = tasa_cop_por_usd
            moneda_referencia = 'USD'

    if factor_division != Decimal('0.0000'):
        costo_ultimo_lote_display = costo_ultimo_lote_base / factor_division
    else:
        costo_ultimo_lote_display = costo_ultimo_lote_base

    lotes_list = producto.lote_set.all().order_by('-fecha_entrada')

    for lote in lotes_list:
        try:
            if factor_division != Decimal('0.0000'):
                costo_converted = lote.costo_unitario_lote / factor_division
            else:
                costo_converted = lote.costo_unitario_lote
                
        except InvalidOperation:
            costo_converted = Decimal('0.0')

        lote.costo_display = costo_converted.quantize(Decimal('0.01')) 

        costo_str = f"{lote.costo_display:.2f}"
        
        if '.' in costo_str:
            parte_entera, parte_decimal = costo_str.split('.')
        else:
            parte_entera = costo_str
            parte_decimal = '00' 
            
        formatted_entera = format(int(parte_entera), ',').replace(',', '.')
        lote.costo_display_formatted = f"{formatted_entera},{parte_decimal}"

    return render(request, "inventario/detalles_productos.html", {
        "producto": producto,
        "lotes_list": lotes_list, 
        "configuracion": configuracionStr, 
        "moneda": moneda_referencia,
        "costo_ultimo_lote": f"{costo_ultimo_lote_display:.2f}".replace('.', ','), 
        "hoy": hoy,
    })

@login_required
def editar_precio(request, pk):

    producto = get_object_or_404(Producto, pk=pk)

    if request.method == 'POST':
        nuevo_precio_str = request.POST.get('nuevo_precio')
        
        if not nuevo_precio_str:
            messages.error(request, 'El campo de nuevo precio es obligatorio.')
            # Uso de la URL guardada: 'detailsProducts'
            return redirect('detailsProducts', pk=producto.pk)

        try:
            cleaned_precio_str = nuevo_precio_str
            nuevo_precio_en_base = Decimal(cleaned_precio_str).quantize(Decimal('0.0001')) 
            
            if nuevo_precio_en_base <= 0:
                messages.error(request, 'El precio debe ser un valor positivo.')
                return redirect('detailsProducts', pk=producto.pk)

        except InvalidOperation:
            messages.error(request, 'Formato de precio inválido. Use números (ej: 10,50 o 10.50).')
            return redirect('detailsProducts', pk=producto.pk)
        except Exception as e:
            messages.error(request, f'Ocurrió un error inesperado al validar el precio: {e}')
            return redirect('detailsProducts', pk=producto.pk)

        # 2. ELIMINACIÓN DE CONVERSIÓN: nuevo_precio_en_base YA ESTÁ en la moneda COP. 
        # La lógica de conversión previa fue eliminada con éxito.
        
        # 3. Actualizar el producto (guardando el valor en COP)
        try:
            precio_anterior_en_base = producto.precio_venta if producto.precio_venta is not None else Decimal('0.00')
            
            producto.precio_venta = nuevo_precio_en_base # 👈 ¡Guardado directo!
            producto.save()

            # 4. Mensaje de éxito (usando valores en COP y formato de miles)
            simbolo_moneda = "COP" 
            
            if precio_anterior_en_base > 0:
                diferencia_porcentual = ((nuevo_precio_en_base - precio_anterior_en_base) / precio_anterior_en_base * 100).quantize(Decimal('0.01'))
                
                if diferencia_porcentual >= 0:
                    mensaje = f"✅ Precio actualizado de **${precio_anterior_en_base:,.2f}** a **${nuevo_precio_en_base:,.2f}** {simbolo_moneda}. (Aumento del +{diferencia_porcentual:.2f}%)"
                else:
                    mensaje = f"✅ Precio actualizado de **${precio_anterior_en_base:,.2f}** a **${nuevo_precio_en_base:,.2f}** {simbolo_moneda}. (Reducción del {abs(diferencia_porcentual):.2f}%)"
            else:
                mensaje = f"✅ Precio inicial de venta establecido en **${nuevo_precio_en_base:,.2f} COP**."

            messages.success(request, mensaje)
            
        except Exception as e:
            messages.error(request, f'Error al guardar el nuevo precio en la base de datos: {e}')
            
        # 5. Redirección después de POST
        return redirect('detailsProducts', pk=producto.pk)

    # 6. Manejo del método GET
    messages.error(request, 'Acceso inválido a la función de edición de precio.')
    return redirect('detailsProducts', pk=producto.pk)


@login_required
def registrar_producto(request):
    if request.method == 'POST':
        # 1. Crear instancia del formulario con los datos POST
        # Nota: request.FILES está bien si añades un campo de imagen al Producto más tarde
        producto_form = ProductoForm(request.POST) 
        
        if producto_form.is_valid():
            try:
                # Usar transaction.atomic para asegurar que si falla uno, falla todo
                with transaction.atomic():
                    # 1. Guardar el Producto principal
                    producto_instance = producto_form.save(commit=False)
                    producto_instance.save()
                    
                    # 2. PROCESAR Y ASOCIAR ETIQUETAS EXISTENTES
                    etiquetas_seleccionadas = producto_form.cleaned_data.get('etiquetas')
                    producto_instance.etiquetas.set(etiquetas_seleccionadas)
                    
                    # 3. PROCESAR Y CREAR NUEVAS ETIQUETAS
                    nuevas_etiquetas_str = producto_form.cleaned_data.get('nuevas_etiquetas')
                    if nuevas_etiquetas_str:
                        # Separa la cadena por comas y elimina espacios
                        nombres_etiquetas = [
                            nombre.strip() 
                            for nombre in nuevas_etiquetas_str.split(',') 
                            if nombre.strip()
                        ]

                        for nombre in nombres_etiquetas:
                            # Intenta obtener la etiqueta; si no existe, la crea
                            etiqueta, created = Etiqueta.objects.get_or_create(
                                nombre=nombre
                            )
                            # Asocia la etiqueta (existente o nueva) al producto
                            producto_instance.etiquetas.add(etiqueta)

                # Si la transacción es exitosa
                messages.success(request, f"Producto '{producto_instance.nombre}' registrado con éxito.")
                return redirect('/productos/') # Reemplaza con tu URL de listado
            
            except Exception as e:
                # Capturar y revertir errores de base de datos o de transacción
                print(f"Error al guardar el producto y la info adicional: {e}")
                # 💡 CORRECCIÓN: Notificar al usuario con un mensaje de error
                messages.error(request, "Error al registrar el producto o sus etiquetas. Verifique que no haya códigos duplicados.")
        
        # Si el formulario NO es válido (ej. campos requeridos vacíos, validación de unique, etc.)
        else:
            messages.error(request, "Error de validación en el formulario. Por favor, revise los campos marcados.")
    
    else:
        # Inicializar formularios vacíos para el método GET
        producto_form = ProductoForm()

    context = {
        'producto_form': producto_form,
        'titulo': 'Registrar Nuevo Producto',
    }
    return render(request, 'inventario/registrar_producto.html', context)

@login_required
def guardar_configuracion(request):
    if request.method == 'POST':
        
        # 1. Obtener el registro o crear uno
        # Asume pk=1 como convención si config_id no está en el POST
        config_id = request.POST.get('config_id', 1) 
        
        try:
            # Intenta obtener por PK, si no existe, levanta DoesNotExist
            config = configuraciones_admin.objects.get(pk=config_id)
        except configuraciones_admin.DoesNotExist:
            # Si no existe, crea un nuevo registro
            config = configuraciones_admin.objects.create(pk=1) 

        # 2. Actualizar los campos
        try:
            # Obtener los valores del POST
            tasa_cop_str = request.POST.get('tasa_cambio_cop', '').strip()
            tasa_bs_str = request.POST.get('tasa_cambio_bs', '').strip()
            
            # NOTA: Tu vista original buscaba 'mostrar_precios', no 'mostrar_precios_en'
            moneda_principal = request.POST.get('mostrar_precios') 
            
            # --- Conversión Robusta y Asignación ---
            
            # Tasa COP: Reemplaza coma por punto y solo convierte si hay valor
            if tasa_cop_str:
                # 💡 SOLUCIÓN CLAVE: Reemplazar la coma (,) por el punto (.)
                # Esto previene el error 'ConversionSyntax'
                config.tasa_cambio_cop = Decimal(tasa_cop_str.replace(',', '.'))
            
            # Tasa BS: Reemplaza coma por punto y solo convierte si hay valor
            if tasa_bs_str:
                # 💡 SOLUCIÓN CLAVE: Reemplazar la coma (,) por el punto (.)
                config.tasa_cambio_bs = Decimal(tasa_bs_str.replace(',', '.'))
                
            # Moneda principal
            if moneda_principal:
                # Asume que el campo del modelo es 'mostrar_precios'
                config.mostrar_precios = moneda_principal
            
            config.save()
            messages.success(request, "Configuración de precios actualizada con éxito.")
        
        # Capturamos el error de conversión (ValueError, ConversionSyntax)
        except (ValueError, KeyError, TypeError, Exception):
            # Usar 'Exception' al final es una buena práctica si la lógica es compleja
            messages.error(request, "Error: Los valores de las tasas de cambio son inválidos. Asegúrese de que son números y use el punto o coma decimal de forma correcta.")
            
    # Redirige a la página anterior (usa un nombre de URL por defecto más seguro)
    referer_url = request.META.get('HTTP_REFERER')
    if referer_url:
        return redirect(referer_url)
    else:
        # Fallback a una URL conocida si no hay HTTP_REFERER (ej. tu dashboard)
        # Reemplaza 'nombre_del_dashboard' por la URL name real de tu dashboard
        return redirect('dashboard')
    
# --- FUNCIÓN PARA PROCESAR EL FORMULARIO DEL MODAL ---
@login_required
def agregar_lote(request, producto_pk):
    """Procesa la adición de un nuevo lote a un producto específico."""

    producto = get_object_or_404(Producto, pk=producto_pk)

    if request.method == 'POST':
        try:
            # 1. Capturar y validar datos
            numero_lote = request.POST.get('numero_lote')
            cantidad_actual = int(request.POST.get('cantidad_actual'))
            
            # El costo unitario debe ser un Decimal
            costo_unitario_lote = Decimal(request.POST.get('costo_unitario_lote').replace(',', '.'))
            
            ubicacion_almacen = request.POST.get('ubicacion_almacen')
            fecha_vencimiento_str = request.POST.get('fecha_vencimiento')

            # 2. Convertir la fecha de vencimiento (puede ser None/vacío)
            fecha_vencimiento = None
            if fecha_vencimiento_str:
                # Usar date.fromisoformat para convertir el formato YYYY-MM-DD
                fecha_vencimiento = date.fromisoformat(fecha_vencimiento_str)

            # 3. Crear y guardar la instancia del Lote
            lote = Lote.objects.create(
                producto=producto,
                numero_lote=numero_lote,
                cantidad_actual=cantidad_actual,
                cantidad_historica=cantidad_actual,
                costo_unitario_lote=costo_unitario_lote,
                ubicacion_almacen=ubicacion_almacen,
                fecha_vencimiento=fecha_vencimiento
            )
            
            messages.success(request, f'Lote {lote.numero_lote} ingresado exitosamente para {producto.nombre}.')

        except (ValueError):
            messages.error(request, 'Error: Asegúrate de que la Cantidad y el Costo Unitario sean números válidos.')
        except Exception as e:
            error_msg = str(e)  # 👈 convierte el objeto Exception en string

            if "UNIQUE constraint failed: system_lote.numero_lote" in error_msg:
                messages.error(
                    request,
                    "Error al guardar el lote: El número de lote ya existe. Ingrese un número diferente.",
                    extra_tags="danger"
                )
            else:
                messages.error(
                    request,
                    f"Error al guardar el lote: {error_msg}",
                    extra_tags="danger"
                )

        # 4. Redirigir de vuelta a la página de detalles del producto
        return redirect('detailsProducts', pk=producto_pk) 

    # Si alguien intenta acceder por GET, lo redirigimos
    return redirect('detailsProducts', pk=producto_pk)


# Si el lote tiene sus estados definidos como constantes, úselas aquí:
ESTADO_DISPONIBLE = 'DISPONIBLE'
ESTADO_BLOQUEADO = 'BLOQUEADO'
ESTADO_VENCIDO = 'VENCIDO'
ESTADO_AGOTADO = 'AGOTADO'


# Si usas el estado 'INVENTARIO' como 'activo para ventas':
@require_POST
def cambiar_estado_lote(request, pk, nuevo_estado):
    """
    Cambia el estado de un lote específico a INVENTARIO, CERRADO o CUARENTENA.
    """
    lote = get_object_or_404(Lote, pk=pk)
    # Estos son los estados que el usuario puede forzar manualmente mediante la URL.
    estados_validos_manuales = [ESTADO_DISPONIBLE, ESTADO_BLOQUEADO, ESTADO_VENCIDO] 

    if nuevo_estado not in estados_validos_manuales:
        messages.error(request, f'Error: Estado **{nuevo_estado}** no es un estado de transición válido.')
        return redirect('detailsProducts', pk=lote.producto.pk)
    
    # 2. Pre-verificación de la cantidad (Bloquear activación si no hay stock)
    if lote.cantidad_actual <= 0 and nuevo_estado == ESTADO_DISPONIBLE:
        # Se asume que el lote con cantidad 0 debería estar en estado AGOTADO
        messages.warning(request, f'El Lote **{lote.numero_lote}** tiene stock 0. Se debe marcar como AGOTADO/CERRADO, no puede estar **DISPONIBLE**.')
        # Opcional: forzar el estado correcto si no se hace automáticamente
        # lote.estado_lote = ESTADO_AGOTADO 
        # lote.save()
        return redirect('detailsProducts', pk=lote.producto.pk)

    try:
        # 3. Lógica de Transiciones
        
        # Bloquear cualquier cambio si ya está VENCIDO (excepto si el nuevo estado es VENCIDO, para reconfirmar)
        if lote.estado_lote == ESTADO_VENCIDO and nuevo_estado != ESTADO_VENCIDO:
            messages.warning(request, f'El Lote **{lote.numero_lote}** está vencido y no puede ser reactivado a **{nuevo_estado}**.')
        
        # Si la cantidad es > 0, permitir DISPONIBLE o BLOQUEADO
        else:
            lote.estado_lote = nuevo_estado
            lote.save()
            
            if nuevo_estado == ESTADO_DISPONIBLE:
                messages.success(request, f'Lote **{lote.numero_lote}** ha sido **DISPONIBLE** para ventas.')
            elif nuevo_estado == ESTADO_BLOQUEADO:
                messages.info(request, f'Lote **{lote.numero_lote}** ha sido movido a **BLOQUEADO** (No vendible).')
            elif nuevo_estado == ESTADO_VENCIDO:
                messages.warning(request, f'Lote **{lote.numero_lote}** marcado manualmente como **VENCIDO**.')

    except Exception as e:
        messages.error(request, f'Error al intentar cambiar el estado del lote: {e}')
        
    return redirect('detailsProducts', pk=lote.producto.pk)


@login_required
def ventaDetallada(request, pk):
    # 1. Obtener el producto específico
    producto_principal = get_object_or_404(Producto, pk=pk)

    # 2. Subconsulta para obtener la PK del Lote más antiguo y disponible
    lote_antiguo_pk_subquery = Lote.objects.filter(
        producto_id=producto_principal.pk,
        estado_lote=ESTADO_DISPONIBLE,
        cantidad_actual__gt=0
    ).order_by('fecha_entrada').values('pk')[:1] 
    
    # 3. Intentar obtener el ID del lote más antiguo
    try:
        lote_mas_antiguo_pk = lote_antiguo_pk_subquery.get().get('pk')
    except Lote.DoesNotExist:
        lote_mas_antiguo_pk = None
    
    lote_antiguo_obj = None
    
    if lote_mas_antiguo_pk is not None:
        lote_antiguo_obj = get_object_or_404(Lote, pk=lote_mas_antiguo_pk)

    
    # 💡 LÓGICA DE TRANSACCIÓN Y CREACIÓN
    if lote_antiguo_obj:
        
        # 4. Cálculo de valores unitarios para el nuevo producto
        cantidad_desagregada = producto_principal.peso_cantidad
        
        # Asumiendo que el costo unitario del lote principal está en el campo costo_unitario (Lote model)
        costo_unitario_lote_antiguo = getattr(lote_antiguo_obj, 'costo_unitario_lote', producto_principal.costo_promedio_referencia)

        # Precio y Costo de la Unidad (por ejemplo, 1/24 del paquete)
        precio_unitario_secundario = (producto_principal.precio_venta / cantidad_desagregada).quantize(Decimal('0.01'))
        costo_unitario_secundario = (costo_unitario_lote_antiguo / cantidad_desagregada).quantize(Decimal('0.0001'))

        # Identificadores únicos para el producto secundario
        secondary_nombre = f"{producto_principal.nombre} (Unidad)"
        secondary_codigoProducto = f"{producto_principal.codigoProducto}-U"

        with transaction.atomic():
            # 5. Reducir el stock del lote principal (Paquete) por 1 unidad
            lote_antiguo_obj.cantidad_actual = lote_antiguo_obj.cantidad_actual - 1

            if lote_antiguo_obj.cantidad_actual <= 0:
                lote_antiguo_obj.estado_lote = ESTADO_AGOTADO

            lote_antiguo_obj.save()

            print(f"Stock después de reducir el paquete: {lote_antiguo_obj.cantidad_actual}")
            
            # 6. Obtener o Crear el Producto Secundario (Unidad)
            
            producto_secundario = Producto.objects.filter(
                objeto_principal=producto_principal,
                codigoProducto=secondary_codigoProducto 
            ).first()
            
            if not producto_secundario:
                # El producto secundario NO existe, lo creamos por primera vez
                producto_secundario = Producto.objects.create(
                    # Identificación única
                    nombre=secondary_nombre,
                    codigoProducto=secondary_codigoProducto,
                    codigoBarras=f"{producto_principal.codigoBarras}-U" if producto_principal.codigoBarras else None,
                    
                    # Relación y Cantidades
                    objeto_principal=producto_principal,
                    peso_cantidad=Decimal('1'),
                    
                    # Precios y Costos
                    precio_venta=precio_unitario_secundario,
                    costo_promedio_referencia=costo_unitario_secundario,
                    
                    # Campos copiados
                    descripcion=f"Unidad individual desagregada de {producto_principal.nombre}",
                    area=producto_principal.area,
                    proveedor_principal=producto_principal.proveedor_principal,
                    unidad_medida=producto_principal.unidad_medida,
                    stock_minimo=0,
                    tasa_iva=producto_principal.tasa_iva
                )
                print(f"Producto Secundario CREADO por primera vez: {producto_secundario.nombre}")
            else:
                print(f"Producto Secundario ENCONTRADO: {producto_secundario.nombre}. Creando nuevo lote.")
                
            # 7. Crear un NUEVO Lote y asignarlo al Producto Secundario (Siempre ocurre)
            Lote.objects.create(
                producto=producto_secundario,
                # Usamos el número de lote del paquete original + un sufijo único.
                numero_lote=f"{lote_antiguo_obj.numero_lote}-D{timezone.now().strftime('%H%M%S')}",
                cantidad_actual=cantidad_desagregada,
                cantidad_historica=cantidad_desagregada,
                estado_lote=ESTADO_DISPONIBLE,
                costo_unitario_lote=0, # El costo por unidad desagregada
                fecha_entrada=timezone.now()
            )
            
            print(f"Lote Secundario Creado con Stock: {cantidad_desagregada} unidades")
            
        # 8. Redireccionar al detalle del producto principal
        return redirect('productosCategoria', categoria=producto_principal.area.nombre)
        
    else:
        print(f"No hay lotes disponibles para el producto: {producto_principal.nombre}")
        
        return redirect('productosCategoria', categoria=producto_principal.area.nombre)



