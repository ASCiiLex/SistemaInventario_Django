from django.db.models import Count, Sum, F, DecimalField, ExpressionWrapper, Q

from inventory.models import StockItem, Order


# ==========================================
# 🔥 HELPERS DE DOMINIO (ALINEADOS CON NOTIFICATIONS)
# ==========================================

def _get_products_in_risk(org):
    # Una consulta agrupada por producto, con la misma regla que los avisos de producto en riesgo
    return (
        StockItem.objects
        .filter(organization=org)
        .values("product")
        .annotate(
            total_qty=Sum("quantity"),
            total_min=Sum("min_stock"),
            low_items=Count("id", filter=Q(quantity__lte=F("min_stock"))),
        )
        .filter(low_items__gt=0, total_qty__lte=F("total_min"))
        .count()
    )


# ==========================================
# METRICS
# ==========================================

def get_dashboard_metrics(org):
    total_units = (
        StockItem.objects.filter(organization=org)
        .aggregate(total=Sum("quantity"))["total"] or 0
    )

    inventory_value = (
        StockItem.objects.filter(organization=org)
        .annotate(
            item_value=ExpressionWrapper(
                F("quantity") * F("product__cost_price"),
                output_field=DecimalField(max_digits=12, decimal_places=2),
            )
        )
        .aggregate(total=Sum("item_value"))["total"] or 0
    )

    pending_orders = Order.objects.filter(
        organization=org
    ).filter(
        Q(status="pending") | Q(status="partially_received")
    ).count()

    product_risk_count = _get_products_in_risk(org)

    return {
        "total_units": total_units,
        "inventory_value": inventory_value,
        "pending_orders": pending_orders,
        "product_risk_count": product_risk_count,
    }


# ==========================================
# LOW STOCK (NIVEL UBICACIÓN)
# ==========================================

def get_low_stock(org):
    return (
        StockItem.objects.filter(
            organization=org,
            quantity__lte=F("min_stock")
        )
        .select_related("product", "location")
    )