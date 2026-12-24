from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.decorators import permission_required_custom
from accounts.permissions import can_manage_categories, can_view_categories
from products.models import Product

from .forms import CategoryForm
from .models import Category


@permission_required_custom(can_view_categories)
def category_list(request):
    search = request.GET.get("q", "")
    categories = Category.objects.select_related("parent").filter(organization=request.organization)

    if search:
        categories = categories.filter(name__icontains=search)

    context = {
        "categories": categories,
        "search": search,
    }

    if request.headers.get("HX-Request") == "true":
        return render(request, "categories/partials/table.html", context)

    return render(request, "categories/list.html", context)


@permission_required_custom(can_manage_categories)
def category_create(request):
    if request.method == "POST":
        form = CategoryForm(request.POST, organization=request.organization)
        if form.is_valid():
            form.save()
            return redirect(reverse("category_list"))
    else:
        form = CategoryForm(organization=request.organization)

    return render(request, "categories/form.html", {
        "form": form,
        "title": "Nueva Categoría"
    })


@permission_required_custom(can_manage_categories)
def category_edit(request, pk):
    category = get_object_or_404(Category, pk=pk, organization=request.organization)

    if request.method == "POST":
        form = CategoryForm(request.POST, instance=category, organization=request.organization)
        if form.is_valid():
            form.save()
            return redirect(reverse("category_list"))
    else:
        form = CategoryForm(instance=category, organization=request.organization)

    return render(request, "categories/form.html", {
        "form": form,
        "title": "Editar Categoría"
    })


@require_POST
@permission_required_custom(can_manage_categories)
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk, organization=request.organization)
    category.delete()
    return redirect(reverse("category_list"))


@permission_required_custom(can_view_categories)
def category_products(request, pk):
    products = (
        Product.objects
        .select_related("supplier")
        .filter(
            organization=request.organization,
            category_id=pk
        )
    )

    return render(request, "categories/partials/products.html", {
        "products": products
    })
