from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.decorators import permission_required_custom
from accounts.permissions import can_manage_suppliers, can_view_suppliers
from products.models import Product

from .forms import SupplierForm
from .models import Supplier


@permission_required_custom(can_view_suppliers)
def supplier_list(request):
    search = request.GET.get("q", "")
    suppliers = Supplier.objects.filter(organization=request.organization)

    if search:
        suppliers = suppliers.filter(name__icontains=search)

    context = {
        "suppliers": suppliers,
        "search": search,
    }

    if request.headers.get("HX-Request") == "true":
        return render(request, "suppliers/partials/table.html", context)

    return render(request, "suppliers/list.html", context)


@permission_required_custom(can_manage_suppliers)
def supplier_create(request):
    if request.method == "POST":
        form = SupplierForm(request.POST, organization=request.organization)
        if form.is_valid():
            form.save()
            return redirect(reverse("supplier_list"))
    else:
        form = SupplierForm(organization=request.organization)

    return render(request, "suppliers/form.html", {
        "form": form,
        "title": "Nuevo Proveedor"
    })


@permission_required_custom(can_manage_suppliers)
def supplier_edit(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk, organization=request.organization)

    if request.method == "POST":
        form = SupplierForm(request.POST, instance=supplier, organization=request.organization)
        if form.is_valid():
            form.save()
            return redirect(reverse("supplier_list"))
    else:
        form = SupplierForm(instance=supplier, organization=request.organization)

    return render(request, "suppliers/form.html", {
        "form": form,
        "title": "Editar Proveedor"
    })


@require_POST
@permission_required_custom(can_manage_suppliers)
def supplier_delete(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk, organization=request.organization)
    supplier.delete()
    return redirect(reverse("supplier_list"))


@permission_required_custom(can_view_suppliers)
def supplier_products(request, pk):
    products = (
        Product.objects
        .select_related("category")
        .filter(
            organization=request.organization,
            supplier_id=pk
        )
    )

    return render(request, "suppliers/partials/products.html", {
        "products": products
    })
