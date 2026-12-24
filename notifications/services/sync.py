from django.db.models import F, Sum

from notifications.models import Notification, UserNotification
from notifications.constants import Events


def _stock_item_is_still_low(notification):
    from inventory.models import StockItem

    return StockItem.objects.filter(
        organization=notification.organization,
        product=notification.product,
        location=notification.location,
        quantity__lte=F("min_stock"),
    ).exists()


def _product_is_still_in_risk(notification):
    from inventory.models import StockItem

    agg = (
        StockItem.objects.filter(
            organization=notification.organization,
            product=notification.product,
        ).aggregate(
            total_qty=Sum("quantity"),
            total_min=Sum("min_stock"),
        )
    )

    total_qty = agg["total_qty"] or 0
    total_min = agg["total_min"] or 0

    has_local_issue = StockItem.objects.filter(
        organization=notification.organization,
        product=notification.product,
        quantity__lte=F("min_stock"),
    ).exists()

    return has_local_issue and total_qty <= total_min


def _should_be_active(notification):
    if notification.type == Events.STOCK_LOW:
        return _stock_item_is_still_low(notification)

    if notification.type == Events.PRODUCT_RISK:
        return _product_is_still_in_risk(notification)

    return False


def _build_message(notif_type, product, location):
    if notif_type == Events.STOCK_LOW:
        return f"Stock bajo en {location.name}: {product.name}"
    if notif_type == Events.PRODUCT_RISK:
        return f"Producto en riesgo: {product.name}"
    return notif_type


def _priority(notif_type):
    return "warning" if notif_type == Events.STOCK_LOW else "critical"


def _stock_state(organization):
    """
    Una consulta: existencias bajo mínimo y productos en riesgo (alguna bajo mínimo y total <= mínimo total).
    De cada producto en riesgo se guarda su primera existencia, que da el almacén del aviso.
    """
    from inventory.models import StockItem

    items = list(
        StockItem.objects
        .filter(organization=organization)
        .select_related("product", "location")
        .order_by("pk")
    )

    by_product = {}
    for item in items:
        by_product.setdefault(item.product_id, []).append(item)

    low_items = [i for i in items if i.quantity <= i.min_stock]
    risk = {
        product_id: product_items[0]
        for product_id, product_items in by_product.items()
        if any(i.quantity <= i.min_stock for i in product_items)
        and sum(i.quantity for i in product_items) <= sum(i.min_stock for i in product_items)
    }
    return low_items, risk


def _ensure_user_notifications(organization, notifications):
    """Cada aviso llega a los usuarios que ya reciben los de la organización o, si aún no hay, a sus miembros."""
    from django.contrib.auth import get_user_model

    users = list(
        UserNotification.objects
        .filter(notification__organization=organization)
        .values_list("user_id", flat=True)
        .distinct()
    )
    if not users:
        users = list(
            get_user_model().objects
            .filter(memberships__organization=organization)
            .values_list("id", flat=True)
        )

    existing = set(
        UserNotification.objects
        .filter(notification__in=notifications)
        .values_list("notification_id", "user_id")
    )

    to_create = [
        UserNotification(user_id=user_id, notification=notification, seen=False)
        for notification in notifications
        for user_id in users
        if (notification.pk, user_id) not in existing
    ]
    if to_create:
        UserNotification.objects.bulk_create(to_create, ignore_conflicts=True)


def sync_notification_state(notification):
    should_be_active = _should_be_active(notification)

    if notification.is_active != should_be_active:
        notification.is_active = should_be_active
        notification.save(update_fields=["is_active"])


def sync_notifications_for_org(organization):
    """
    Crea los avisos que faltan, los hace llegar a los usuarios y activa o desactiva cada uno según el stock.
    Con un número fijo de consultas, sea cual sea el número de productos.
    """
    low_items, risk = _stock_state(organization)

    existing = {
        (n.product_id, n.location_id, n.type): n
        for n in Notification.objects.filter(
            organization=organization,
            type__in=[Events.STOCK_LOW, Events.PRODUCT_RISK],
        )
    }

    wanted = [(item, Events.STOCK_LOW) for item in low_items]
    wanted += [(item, Events.PRODUCT_RISK) for item in risk.values()]

    targets, to_create = [], []
    for item, notif_type in wanted:
        notification = existing.get((item.product_id, item.location_id, notif_type))
        if notification is None:
            notification = Notification(
                organization=organization,
                product=item.product,
                location=item.location,
                type=notif_type,
                is_active=True,
                message=_build_message(notif_type, item.product, item.location),
                priority=_priority(notif_type),
            )
            to_create.append(notification)
        elif not notification.message or not notification.priority:
            # Avisos antiguos incompletos: se completan
            notification.message = notification.message or _build_message(notif_type, item.product, item.location)
            notification.priority = notification.priority or _priority(notif_type)
            notification.save(update_fields=["message", "priority"])
        targets.append(notification)

    if to_create:
        Notification.objects.bulk_create(to_create)
    if targets:
        _ensure_user_notifications(organization, targets)

    low_keys = {(i.product_id, i.location_id) for i in low_items}
    all_notifications = list(existing.values()) + to_create

    def should_be_active(n):
        if n.type == Events.STOCK_LOW:
            return (n.product_id, n.location_id) in low_keys
        return n.product_id in risk

    to_activate = [n.pk for n in all_notifications if not n.is_active and should_be_active(n)]
    to_deactivate = [n.pk for n in all_notifications if n.is_active and not should_be_active(n)]
    if to_activate:
        Notification.objects.filter(pk__in=to_activate).update(is_active=True)
    if to_deactivate:
        Notification.objects.filter(pk__in=to_deactivate).update(is_active=False)
