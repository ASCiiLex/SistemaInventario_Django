from django.contrib import messages
from django.shortcuts import redirect, get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST

from products.models import Product
from accounts.permissions import can_delete_products
from accounts.decorators import permission_required_custom


@require_POST
@permission_required_custom(can_delete_products)
def product_delete(request, pk):
    product = get_object_or_404(
        Product,
        pk=pk,
        organization=request.organization
    )

    # Con historial, borrarlo arrastraría movimientos y transferencias y dejaría pedidos sin cerrar
    if (
        product.movements.exists()
        or product.order_items.exists()
        or product.transfers.exists()
    ):
        messages.error(
            request,
            f"No se puede eliminar «{product.name}»: tiene movimientos de stock, "
            "pedidos o transferencias. Solo se pueden eliminar productos sin historial.",
        )
    else:
        product.delete()

    return redirect(reverse("product_list"))
