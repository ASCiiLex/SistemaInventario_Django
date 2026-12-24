from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from ..models import Order
from ..forms import (
    OrderForm,
    OrderItemFormSet,
    OrderFilterForm,
)
from ..utils.listing import ListViewMixin

from accounts.permissions import (
    can_view_orders,
    can_create_order,
    can_edit_order,
    can_send_order,
    can_cancel_order,
    can_receive_order,
)
from accounts.decorators import permission_required_custom


# ==========================================
# LIST
# ==========================================

@permission_required_custom(can_view_orders)
def order_list(request):
    view = ListViewMixin()
    view.allowed_sort_fields = [
        "id",
        "supplier__name",
        "location__name",
        "status",
        "created_at",
    ]
    view.default_ordering = "-created_at"

    # Las líneas se precargan: el listado suma unidades y coste de cada pedido
    qs = Order.objects.select_related("supplier", "location").prefetch_related("items").filter(
        organization=request.organization
    )

    filter_form = OrderFilterForm(
        request.GET or None,
        organization=request.organization
    )

    if filter_form.is_valid():
        data = filter_form.cleaned_data

        if data.get("supplier"):
            qs = qs.filter(supplier=data["supplier"])
        if data.get("location"):
            qs = qs.filter(location=data["location"])
        if data.get("status"):
            qs = qs.filter(status=data["status"])

    qs = view.apply_ordering(request, qs)
    page_obj = view.paginate_queryset(request, qs)

    context = {
        "orders": page_obj,
        "page_obj": page_obj,
        "filter_form": filter_form,
        **view.get_ordering_context(request),
    }

    if view.is_htmx(request):
        return render(request, "inventory/orders/partials/table.html", context)

    return render(request, "inventory/orders/list.html", context)


# ==========================================
# CREATE
# ==========================================

@permission_required_custom(can_create_order)
def order_create(request):
    if request.method == "POST":
        form = OrderForm(request.POST, organization=request.organization)
        formset = OrderItemFormSet(
            request.POST,
            form_kwargs={"organization": request.organization}
        )

        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                order = form.save()
                formset.instance = order
                formset.save()

            messages.success(request, "Pedido creado correctamente.")
            return redirect("order_detail", pk=order.pk)
    else:
        form = OrderForm(organization=request.organization)
        formset = OrderItemFormSet(
            form_kwargs={"organization": request.organization}
        )

    return render(
        request,
        "inventory/orders/form.html",
        {
            "form": form,
            "formset": formset,
            "title": "Nuevo pedido",
        },
    )


# ==========================================
# DETAIL
# ==========================================

@permission_required_custom(can_view_orders)
def order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.select_related("supplier", "location")
        .prefetch_related("items__product"),
        pk=pk,
        organization=request.organization
    )

    return render(
        request,
        "inventory/orders/detail.html",
        {
            "order": order,
            "can_edit": can_edit_order(request.user, request.organization) and order.can_edit(),
            "can_send": can_send_order(request.user, request.organization) and order.status == "pending",
            "can_receive": can_receive_order(request.user, request.organization) and order.can_receive(),
            "can_cancel": can_cancel_order(request.user, request.organization) and order.can_cancel(),
        },
    )


# ==========================================
# EDIT
# ==========================================

@permission_required_custom(can_edit_order)
def order_edit(request, pk):
    order = get_object_or_404(Order, pk=pk, organization=request.organization)

    if not order.can_edit():
        messages.error(request, "Este pedido no se puede editar en su estado actual.")
        return redirect("order_detail", pk=pk)

    if request.method == "POST":
        form = OrderForm(
            request.POST,
            instance=order,
            organization=request.organization
        )
        formset = OrderItemFormSet(
            request.POST,
            instance=order,
            form_kwargs={"organization": request.organization}
        )

        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                form.save()
                formset.save()

            messages.success(request, "Pedido actualizado correctamente.")
            return redirect("order_detail", pk=order.pk)
    else:
        form = OrderForm(
            instance=order,
            organization=request.organization
        )
        formset = OrderItemFormSet(
            instance=order,
            form_kwargs={"organization": request.organization}
        )

    return render(
        request,
        "inventory/orders/form.html",
        {
            "form": form,
            "formset": formset,
            "title": f"Editar pedido #{order.id}",
        },
    )


# ==========================================
# SEND
# ==========================================

@require_POST
@permission_required_custom(can_send_order)
def order_send(request, pk):
    order = get_object_or_404(Order, pk=pk, organization=request.organization)

    try:
        order.mark_as_sent(request.user)
        messages.success(request, "Pedido marcado como enviado.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))

    return redirect("order_detail", pk=pk)


# ==========================================
# RECEIVE
# ==========================================

@permission_required_custom(can_receive_order)
def order_receive(request, pk):
    order = get_object_or_404(Order, pk=pk, organization=request.organization)

    if not order.can_receive():
        messages.error(request, "Este pedido no se puede recibir.")
        return redirect("order_detail", pk=pk)

    if request.method == "POST":
        items_data = []

        # Las líneas cuyo producto se borró no admiten recepción
        for item in order.items.filter(product__isnull=False):
            raw_value = request.POST.get(f"qty_{item.id}", "0")

            try:
                qty = int(raw_value)
            except (TypeError, ValueError):
                qty = 0

            if qty > 0:
                items_data.append({
                    "product": item.product,
                    "quantity": qty,
                })

        if not items_data:
            messages.error(request, "Debes recibir al menos un producto.")
            return redirect("order_receive", pk=pk)

        try:
            order.receive_items(request.user, items_data)

            messages.success(request, "Recepción procesada correctamente.")
            return redirect("order_detail", pk=pk)

        except ValidationError as e:
            messages.error(request, " ".join(e.messages))

    return render(
        request,
        "inventory/orders/receive.html",
        {"order": order},
    )


# ==========================================
# CANCEL
# ==========================================

@require_POST
@permission_required_custom(can_cancel_order)
def order_cancel(request, pk):
    order = get_object_or_404(Order, pk=pk, organization=request.organization)

    try:
        order.mark_as_cancelled(request.user)
        messages.success(request, "Pedido cancelado correctamente.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))

    return redirect("order_detail", pk=pk)


# ==========================================
# COUNTER
# ==========================================

@permission_required_custom(can_view_orders)
def orders_counter(request):
    pending = Order.objects.filter(
        organization=request.organization,
        status__in=["pending", "partially_received", "backordered"]
    ).count()

    html = render_to_string(
        "inventory/orders/partials/counter.html",
        {"pending": pending}
    )

    response = HttpResponse(html)
    response["HX-Trigger"] = '{"orders:updated": true}'
    return response