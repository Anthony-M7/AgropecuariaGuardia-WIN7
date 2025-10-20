import json
from decimal import Decimal
from datetime import timedelta, datetime # 💡 CORRECCIÓN 1 & 2: timedelta y datetime

from django.shortcuts import render, get_object_or_404, HttpResponse
from django.db.models import Sum, Q, F, DecimalField, Count, OuterRef, Subquery
from django.db.models.functions import Coalesce, TruncDay
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.conf import settings
from weasyprint import HTML, CSS
from django.template.loader import get_template

from moduloVentas.models import Venta, DetalleVenta, Cliente, DetalleLoteVenta
from clientes.models import AbonoCredito
# from system.models import Producto, Lote, configuraciones_admin, AreaAlmacen

ESTADO_DISPONIBLE = 'DISPONIBLE'

# --- FUNCIÓN HELPER: PERIODO DE FECHAS (Simplificado) ---
def parse_dates(start_date_str, end_date_str):
    try:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
        end_date = end_date.replace(hour=23, minute=59, second=59)
        return start_date, end_date
    except (ValueError, TypeError):
        end_date = timezone.now()
        start_date = end_date - timedelta(days=30)
        return start_date, end_date


@login_required
def reportes_contables(request):
    end_date_default = timezone.now().strftime('%Y-%m-%d')
    start_date_default = (timezone.now() - timedelta(days=30)).strftime('%Y-%m-%d')
    
    context = {
        'start_date_default': start_date_default,
        'end_date_default': end_date_default,
    }
    return render(request, 'estadisticas/contabilidad.html', context)


@login_required
def generar_reporte_pdf(request):
    start_date_str = request.GET.get('start_date')
    end_date_str = request.GET.get('end_date')
    reporte_tipo = request.GET.get('reporte_tipo', 'UTILIDADES') # Default a UTILIDADES
    
    start_date, end_date = parse_dates(start_date_str, end_date_str)
    
    # Base Qs: Ventas Aprobadas y sus detalles en el periodo
    ventas_aprobadas = Venta.objects.filter(fecha_venta__range=(start_date, end_date), estado='APROBADA')
    detalles_qs = DetalleVenta.objects.filter(venta__in=ventas_aprobadas)


    # print(ventas_aprobadas, detalles_qs)
    
    # Inicialización de variables base (Decimal('0.00'))
    costo_ventas_base = Decimal('0.00')
    ingreso_total_base = Decimal('0.00')
    total_iva_base = Decimal('0.00')
    utilidad_bruta = Decimal('0.00')


    if reporte_tipo == 'UTILIDADES':
        
        # 1. CÁLCULO DEL COGS TOTAL (Costo del Lote Despachado)
        costo_ventas_base = DetalleLoteVenta.objects.filter(
            detalle_venta__in=detalles_qs
        ).aggregate(
            costo_total=Coalesce(Sum(F('cantidad_usada') * F('lote__costo_unitario_lote')), Decimal('0.00'))
        )['costo_total']
        
        ventas_totales_qs = ventas_aprobadas.aggregate(
            ingreso_total=Coalesce(Sum('total_factura_usd'), Decimal('0.00')),
            total_iva=Coalesce(Sum('iva_total_usd'), Decimal('0.00')),
            total_contado=Coalesce(Sum('total_factura_moneda', filter=Q(tipo_venta='contado')), Decimal('0.00')),
            total_credito=Coalesce(Sum('saldo_credito__saldo_pendiente_moneda', filter=Q(tipo_venta='credito', saldo_credito__estado_pago='PENDIENTE')), Decimal('0.00'))
        )
        
        ingreso_total_base = ventas_totales_qs['ingreso_total'] # Total facturado base
        total_iva_base = ventas_totales_qs['total_iva']
        
        # Obtenemos el crédito por separado para evitar la duplicación de las sumas de Venta
        total_credito = Venta.objects.filter(
            estado='APROBADA',
            tipo_venta='credito',
            saldo_credito__estado_pago='PENDIENTE'
        ).aggregate(
            total=Coalesce(Sum('saldo_credito__saldo_pendiente_moneda'), Decimal('0.00'))
        )['total']
        

        cantidad_ingresos_sq = DetalleVenta.objects.filter(
            producto_id=OuterRef('producto_id'),
            venta__in=ventas_aprobadas # Usar el QuerySet ya filtrado
        ).values('producto_id').annotate(
            total_cantidad=Sum('cantidad'),
            total_ingreso=Sum('subtotal_linea_pesos')
        ).values('total_cantidad', 'total_ingreso')[:1]



        # --- CONSULTA FINAL ---
        productos_vendidos_detallado = detalles_qs.values(
            nombre_producto=F('producto__nombre'),
            codigo_producto=F('producto__codigoProducto')
        ).annotate(
            # 💡 SOLUCIÓN 1: Inyectar la cantidad PURA (18.00) de la Subquery, sin que toque el JOIN de lotes.
            cantidad_vendida=Subquery(cantidad_ingresos_sq.values('total_cantidad'), output_field=DecimalField()),
            ingresos_netos=Subquery(cantidad_ingresos_sq.values('total_ingreso'), output_field=DecimalField()),
            
            # 💡 COGS: Se mantiene el JOIN para el costo REAL del lote.
            costo_total_vendido=Coalesce(
                Sum(F('lotes_usados__cantidad_usada') * F('lotes_usados__lote__costo_unitario_lote')),
                Decimal('0.00'),
                output_field=DecimalField()
            )
        ).order_by('-cantidad_vendida').values(
            'nombre_producto', 
            'codigo_producto', 
            'cantidad_vendida', 
            'ingresos_netos', 
            'costo_total_vendido'
        )
        
        # 4. Clientes con Deuda (Consolidado) - CORRECTO
        clientes_en_credito = Cliente.objects.filter(
            ventas__tipo_venta='credito', ventas__saldo_credito__estado_pago='PENDIENTE'
        ).annotate(
            saldo_pendiente_total=Coalesce(Sum('ventas__saldo_credito__saldo_pendiente_moneda'), Decimal('0.00'))
        ).filter(saldo_pendiente_total__gt=Decimal('0.00')).order_by('nombres').values('nombres', 'apellidos', 'saldo_pendiente_total')
        
        ingreso_caja = ingreso_total_base - total_credito
        utilidad_bruta = ingreso_caja - costo_ventas_base
        total_items_vendidos = detalles_qs.aggregate(total=Coalesce(Sum('cantidad'), Decimal('0.00')))['total']

        # Ensamblar reporte_data
        reporte_data = {
            'tipo': 'UTILIDADES',
            'ventas_totales': ingreso_total_base,
            'total_iva': total_iva_base, 
            'utilidad_bruta': utilidad_bruta,
            'costo_total_merca': costo_ventas_base,
            
            'ingreso_caja': ingreso_caja,
            'total_credito_actual': total_credito, # Usamos el total de crédito separado
            
            'productos_vendidos': list(productos_vendidos_detallado),
            'clientes_con_deuda': list(clientes_en_credito),
            'total_items_vendidos': total_items_vendidos,
            'total_ventas_count': ventas_aprobadas.count(),
            'moneda_contable': 'COP',
        }
        template_name = 'estadisticas/reporte_utilidades.html' # Ruta corregida
    
    # ----------------------------------------------------
    # 2. REPORTE DETALLADO DE ABONOS (ABONOS)
    # ----------------------------------------------------
    elif reporte_tipo == 'ABONOS':
    
        # Detalle de abonos recibidos en el periodo
        abonos_qs = AbonoCredito.objects.filter(fecha_abono__range=(start_date, end_date))
        
        # 💡 CORRECCIÓN 1: Unir a SaldoVentaCredito para obtener el saldo FINAL de ESA FACTURA
        abonos_con_saldo_qs = abonos_qs.select_related('cliente', 'venta__saldo_credito').annotate(
            # Obtenemos el saldo FINAL de la VENTA a la que pertenece el abono
            saldo_restante_factura=F('venta__saldo_credito__saldo_pendiente_moneda')
        ).order_by('fecha_abono')
        
        # Total de abonos recibidos
        total_abonos_recibidos = abonos_con_saldo_qs.aggregate(total=Coalesce(Sum('monto_abonado'), Decimal('0.00'))
        )['total']

        # 💡 CORRECCIÓN 2: Simplificar la clave de retorno
        reporte_data = {
            'tipo': 'ABONOS',
            'abonos': abonos_con_saldo_qs, # QuerySet con el saldo de la factura
            'total_abonos_recibidos': total_abonos_recibidos,
            'moneda_contable': 'COP',
        }
        template_name = 'estadisticas/reporte_abonos.html'

    else:
        return HttpResponse("Tipo de reporte no especificado.", status=400)


    # 3. Generar el PDF
    context = {
        'start_date': start_date.strftime('%Y-%m-%d'),
        'end_date': end_date.strftime('%Y-%m-%d'),
        'reporte': reporte_data,
        'fecha_generacion': timezone.now(),
        'logo_path': settings.STATIC_URL + 'img/logo_empresa.png', 
    }

    template = get_template(template_name)
    html_content = template.render(context)
    
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{reporte_tipo}_{start_date.date()}_{end_date.date()}.pdf"'

    HTML(string=html_content, base_url=request.build_absolute_uri()).write_pdf(response, 
        stylesheets=[
            CSS(string='@page { size: A4; margin: 1.5cm; }') 
        ]
    )

    return response



