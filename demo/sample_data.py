"""
Datos ficticios de una ferretería para la demo y para el seed local.

Todo el stock entra y sale con StockMovement (StockDomainService), y los pedidos y las
transferencias usan sus acciones de dominio: el stock cuadra con los movimientos y queda auditoría.
"""
import random
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from categories.models import Category
from inventory.middleware.audit_user import get_current_user, set_current_user
from inventory.models import Location, Order, OrderItem, StockMovement, StockTransfer
from notifications.services import sync_notifications_for_org
from products.models import Product
from suppliers.models import Supplier

LOCATIONS = ["Almacén Central", "Tienda Centro", "Almacén Norte"]

CATEGORIES = ["Herramientas", "Fijación", "Electricidad", "Pintura"]

SUPPLIERS = [
    ("Suministros Valdeoro", "Lucía Prieto", 3),
    ("Distribuciones Altamira", "Óscar Benítez", 5),
    ("Almacenes del Moncayo", "Inés Rivas", 7),
]

# (nombre, SKU, categoría, proveedor, coste, venta, mínimo por almacén, stock inicial por almacén)
PRODUCTS = [
    ("Taladro percutor 750 W", "HER-001", 0, 0, "48.50", "79.90", 4, (12, 6, 8)),
    ("Juego de destornilladores 12 piezas", "HER-002", 0, 0, "9.80", "18.95", 6, (25, 15, 18)),
    ("Martillo de carpintero 500 g", "HER-003", 0, 1, "6.40", "12.50", 5, (20, 10, 12)),
    ("Nivel de burbuja 60 cm", "HER-004", 0, 1, "7.20", "14.90", 4, (14, 8, 10)),
    ("Tornillos para madera 4x40 (caja 200)", "FIJ-001", 1, 2, "3.10", "6.75", 15, (80, 40, 60)),
    ("Tacos de nailon 8 mm (caja 100)", "FIJ-002", 1, 2, "2.40", "5.20", 15, (70, 35, 50)),
    ("Bisagra de acero 80 mm", "FIJ-003", 1, 1, "1.15", "2.95", 20, (90, 45, 60)),
    ("Cinta aislante PVC 19 mm", "ELE-001", 2, 0, "0.70", "1.80", 25, (120, 60, 80)),
    ("Cable eléctrico 2,5 mm² (rollo 100 m)", "ELE-002", 2, 0, "38.00", "64.00", 3, (10, 4, 6)),
    ("Bombilla LED E27 10 W", "ELE-003", 2, 2, "1.90", "4.50", 20, (100, 50, 70)),
    ("Regleta 5 enchufes con interruptor", "ELE-004", 2, 0, "5.60", "11.90", 6, (24, 12, 16)),
    ("Pintura plástica blanca 15 L", "PIN-001", 3, 1, "29.00", "49.90", 4, (16, 6, 10)),
    ("Rodillo antigota 22 cm", "PIN-002", 3, 1, "3.30", "7.40", 8, (30, 15, 20)),
    ("Cinta de carrocero 36 mm", "PIN-003", 3, 2, "1.25", "2.90", 12, (60, 30, 40)),
]

# Existencias que terminan bajo mínimo: (SKU, almacén, cantidad final)
LOW_STOCK = [("ELE-003", 1, 8), ("PIN-001", 0, 2), ("HER-001", 2, 1)]

HISTORY_DAYS = 30


def populate(org, owner, manager, staff, seed=2026):
    """Crea el catálogo, 30 días de movimientos, pedidos y transferencias en la organización."""
    rng = random.Random(seed)
    now = timezone.now()
    previous_user = get_current_user()

    try:
        with transaction.atomic():
            set_current_user(owner)
            locations = [Location.objects.create(organization=org, name=n) for n in LOCATIONS]
            categories = [Category.objects.create(organization=org, name=n) for n in CATEGORIES]
            suppliers = [
                Supplier.objects.create(
                    organization=org, name=name, contact_name=contact, lead_time_days=days,
                    email=f"pedidos@{name.split()[-1].lower()}.example.com",
                )
                for name, contact, days in SUPPLIERS
            ]
            products = {
                sku: Product.objects.create(
                    organization=org, name=name, sku=sku,
                    category=categories[cat], supplier=suppliers[sup],
                    cost_price=Decimal(cost), sale_price=Decimal(sale), min_stock=min_stock,
                )
                for name, sku, cat, sup, cost, sale, min_stock, _ in PRODUCTS
            }

            stock = _history(org, products, locations, staff, rng, now)
            _force_low_stock(org, products, locations, stock, staff, now)
            _orders(org, products, locations, suppliers, manager, now)
            _transfers(org, products, locations, manager, staff, now)

            sync_notifications_for_org(org)
    finally:
        set_current_user(previous_user)


def _move(org, product, kind, location, qty, when, note=""):
    StockMovement(
        organization=org,
        product=product,
        movement_type=kind,
        origin=location if kind == "OUT" else None,
        destination=location if kind == "IN" else None,
        quantity=qty,
        note=note,
        created_at=when,
    ).save()


def _history(org, products, locations, user, rng, now):
    """Entrada inicial hace 30 días, ventas casi a diario y alguna reposición."""
    set_current_user(user)
    stock = {}
    start = now - timedelta(days=HISTORY_DAYS)

    for name, sku, *_, initial in PRODUCTS:
        for loc, qty in zip(locations, initial):
            _move(org, products[sku], "IN", loc, qty, start, "Stock inicial")
            stock[(sku, loc.pk)] = qty

    min_by_sku = {sku: min_stock for _, sku, _, _, _, _, min_stock, _ in PRODUCTS}

    for day in range(HISTORY_DAYS - 1, 0, -1):
        moment = now - timedelta(days=day, hours=rng.randint(0, 8))
        for sku in rng.sample(sorted(products), 2):
            loc = rng.choice(locations)
            available = stock[(sku, loc.pk)] - min_by_sku[sku]
            if available <= 0:
                continue
            qty = rng.randint(1, max(1, available // 3))
            _move(org, products[sku], "OUT", loc, qty, moment, "Venta")
            stock[(sku, loc.pk)] -= qty

        if day % 7 == 0:
            sku = rng.choice(sorted(products))
            loc = locations[0]
            qty = min_by_sku[sku] * 2
            _move(org, products[sku], "IN", loc, qty, moment, "Reposición")
            stock[(sku, loc.pk)] += qty

    return stock


def _force_low_stock(org, products, locations, stock, user, now):
    set_current_user(user)
    for sku, loc_index, target in LOW_STOCK:
        loc = locations[loc_index]
        qty = stock[(sku, loc.pk)] - target
        if qty > 0:
            _move(org, products[sku], "OUT", loc, qty, now - timedelta(hours=6), "Venta")
            stock[(sku, loc.pk)] = target


def _new_order(org, supplier, location, lines, days_ago, now):
    order = Order.objects.create(organization=org, supplier=supplier, location=location)
    for product, qty in lines:
        OrderItem.objects.create(order=order, product=product, quantity=qty, cost_price=product.cost_price)
    Order.objects.filter(pk=order.pk).update(created_at=now - timedelta(days=days_ago))
    return order


def _backdate_receipts(order, when):
    order.movements.update(created_at=when)


def _orders(org, products, locations, suppliers, user, now):
    """Un pedido en cada estado: pendiente, enviado, recibido en parte y recibido."""
    set_current_user(user)
    p = products

    _new_order(org, suppliers[0], locations[1], [(p["ELE-003"], 60), (p["ELE-001"], 40)], 1, now)

    sent = _new_order(org, suppliers[1], locations[0], [(p["PIN-001"], 10), (p["PIN-002"], 20)], 4, now)
    sent.mark_as_sent(user)

    partial = _new_order(org, suppliers[2], locations[0], [(p["FIJ-001"], 50), (p["FIJ-002"], 40)], 9, now)
    partial.mark_as_sent(user)
    partial.receive_items(user, [{"product": p["FIJ-001"], "quantity": 50}, {"product": p["FIJ-002"], "quantity": 15}])
    _backdate_receipts(partial, now - timedelta(days=3))

    received = _new_order(org, suppliers[0], locations[2], [(p["HER-002"], 12), (p["ELE-004"], 10)], 15, now)
    received.mark_as_sent(user)
    received.receive_items(user, [{"product": p["HER-002"], "quantity": 12}, {"product": p["ELE-004"], "quantity": 10}])
    _backdate_receipts(received, now - timedelta(days=8))


def _transfers(org, products, locations, manager, staff, now):
    """Una transferencia pendiente, una en tránsito y una completada."""
    central, tienda, norte = locations

    set_current_user(staff)
    StockTransfer.objects.create(
        organization=org, product=products["HER-003"], origin=central, destination=tienda,
        quantity=4, created_by=staff, note="Reponer el lineal de la tienda",
    )

    set_current_user(manager)
    in_transit = StockTransfer.objects.create(
        organization=org, product=products["ELE-002"], origin=central, destination=norte,
        quantity=2, created_by=manager,
    )
    in_transit.confirm(manager)

    done = StockTransfer.objects.create(
        organization=org, product=products["PIN-003"], origin=central, destination=tienda,
        quantity=10, created_by=manager,
    )
    done.confirm(manager)
    done.receive_partial(manager, 10)
