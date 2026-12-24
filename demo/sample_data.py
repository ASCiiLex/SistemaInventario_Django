"""
Datos ficticios de una ferretería para la demo y para el seed local.

Se simula en memoria la historia de 30 días (stock inicial, ventas, reposiciones, pedidos y
transferencias) y se guarda todo en bloque, ya en su estado final, con su auditoría fechada en
cada operación. No pasa por StockDomainService ni por las señales: con la latencia de la base de
datos en Railway, guardar movimiento a movimiento costaba miles de consultas. Las cantidades, los
estados y las claves de idempotencia son los que dejaría el dominio, así que las operaciones reales
siguen funcionando sobre estos datos (lo comprueban los tests de demo/tests.py).
"""
import random
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from categories.models import Category
from inventory.models import AuditLog, Location, Order, OrderItem, StockItem, StockMovement, StockTransfer
from inventory.services.audit_serializer import serialize_instance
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

DAY, HOUR = timedelta(days=1), timedelta(hours=1)

# (proveedor, almacén, líneas, creado, enviado, recibido, lo recibido por SKU)
ORDERS = [
    (0, 1, [("ELE-003", 60), ("ELE-001", 40)], 1 * DAY, None, None, {}),
    (1, 0, [("PIN-001", 10), ("PIN-002", 20)], 4 * DAY, 3 * DAY, None, {}),
    (2, 0, [("FIJ-001", 50), ("FIJ-002", 40)], 9 * DAY, 8 * DAY, 3 * DAY, {"FIJ-001": 50, "FIJ-002": 15}),
    (0, 2, [("HER-002", 12), ("ELE-004", 10)], 15 * DAY, 14 * DAY, 8 * DAY, {"HER-002": 12, "ELE-004": 10}),
]

# (SKU, origen, destino, cantidad, quién, creada, confirmada, recibida, nota)
TRANSFERS = [
    ("HER-003", 0, 1, 4, "staff", 2 * HOUR, None, None, "Reponer el lineal de la tienda"),
    ("ELE-002", 0, 2, 2, "manager", 48 * HOUR, 47 * HOUR, None, ""),
    ("PIN-003", 0, 1, 10, "manager", 144 * HOUR, 143 * HOUR, 120 * HOUR, ""),
]


def populate(org, owner, manager, staff, seed=2026):
    """Crea el catálogo, 30 días de movimientos, pedidos, transferencias, auditoría y avisos."""
    with transaction.atomic():
        _DemoBuilder(org, {"owner": owner, "manager": manager, "staff": staff}, seed).build()
        sync_notifications_for_org(org)


class _DemoBuilder:
    def __init__(self, org, users, seed):
        self.org = org
        self.users = users
        self.rng = random.Random(seed)
        self.now = timezone.now()
        self.stock = {}       # (producto, almacén) -> cantidad en ese momento de la simulación
        self.items = {}       # (producto, almacén) -> StockItem
        self.movements = []
        self.audit = []       # (acción, objeto, cambios o None para serializarlo, campos a sobrescribir, usuario, fecha)

    # ------------------------------------------------------------------
    # Orquestación
    # ------------------------------------------------------------------

    def build(self):
        self._catalog()
        self._orders_and_transfers()
        self._history()

        for key, item in self.items.items():
            item.quantity = self.stock[key]
        StockItem.objects.bulk_create(self.items.values())
        _bulk_create_dated(StockMovement, self.movements)
        self._save_audit()

    def _record(self, action, obj, user, when, changes=None, overrides=None):
        self.audit.append((action, obj, changes, overrides or {}, self.users[user], when))

    def _save_audit(self):
        logs = []
        for action, obj, changes, overrides, user, when in self.audit:
            if changes is None:
                changes = {**serialize_instance(obj), **overrides}
            logs.append(AuditLog(
                organization=self.org, user=user, action=action,
                model_name=type(obj).__name__, object_id=obj.pk, changes=changes, created_at=when,
            ))
        _bulk_create_dated(AuditLog, logs)

    # ------------------------------------------------------------------
    # Catálogo, pedidos y transferencias (en su estado final)
    # ------------------------------------------------------------------

    def _catalog(self):
        org, start = self.org, self.now - HISTORY_DAYS * DAY - HOUR
        self.locations = Location.objects.bulk_create([Location(organization=org, name=n) for n in LOCATIONS])
        categories = Category.objects.bulk_create([Category(organization=org, name=n) for n in CATEGORIES])
        self.suppliers = Supplier.objects.bulk_create([
            Supplier(
                organization=org, name=name, contact_name=contact, lead_time_days=days,
                email=f"pedidos@{name.split()[-1].lower()}.example.com",
            )
            for name, contact, days in SUPPLIERS
        ])
        products = Product.objects.bulk_create([
            Product(
                organization=org, name=name, sku=sku,
                category=categories[cat], supplier=self.suppliers[sup],
                cost_price=Decimal(cost), sale_price=Decimal(sale), min_stock=min_stock,
            )
            for name, sku, cat, sup, cost, sale, min_stock, _ in PRODUCTS
        ])
        self.products = {p.sku: p for p in products}

        for obj in [*self.locations, *products]:
            self._record("CREATE", obj, "owner", start)

    def _orders_and_transfers(self):
        org, now = self.org, self.now

        self.orders = []
        for sup, loc, lines, created, sent, received, receipt in ORDERS:
            expected = sum(qty for _, qty in lines)
            got = sum(receipt.values())
            status = "pending" if not sent else "sent" if not got else "received" if got == expected else "partially_received"
            order = Order(
                organization=org, supplier=self.suppliers[sup], location=self.locations[loc], status=status,
                sent_at=now - sent if sent else None,
                received_at=now - received if status == "received" else None,
                created_at=now - created,
            )
            order.lines = [
                OrderItem(organization=org, order=order, product=self.products[sku], quantity=qty,
                          cost_price=self.products[sku].cost_price)
                for sku, qty in lines
            ]
            order.plan = (sent, received, receipt)
            self.orders.append(order)
        _bulk_create_dated(Order, self.orders)
        OrderItem.objects.bulk_create([line for order in self.orders for line in order.lines])

        self.transfers = []
        for sku, origin, destination, qty, user, created, confirmed, received, note in TRANSFERS:
            status = "pending" if not confirmed else "completed" if received else "in_transit"
            transfer = StockTransfer(
                organization=org, product=self.products[sku],
                origin=self.locations[origin], destination=self.locations[destination],
                quantity=qty, received_quantity=qty if received else 0, note=note, status=status,
                created_by=self.users[user],
                confirmed_by=self.users[user] if confirmed else None,
                confirmed_at=now - confirmed if confirmed else None,
                completed_at=now - received if received else None,
                created_at=now - created,
            )
            transfer.plan = (user, confirmed, received)
            self.transfers.append(transfer)
        _bulk_create_dated(StockTransfer, self.transfers)

    # ------------------------------------------------------------------
    # Historia: todo lo que mueve stock, en orden de fecha
    # ------------------------------------------------------------------

    def _history(self):
        start = self.now - HISTORY_DAYS * DAY
        for _, sku, *_, initial in PRODUCTS:
            for loc, qty in zip(self.locations, initial):
                self._move(sku, "IN", loc, qty, start, "staff", note="Stock inicial")

        events = self._scheduled_events()
        min_by_sku = {sku: min_stock for _, sku, _, _, _, _, min_stock, _ in PRODUCTS}

        for day in range(HISTORY_DAYS - 1, 0, -1):
            moment = self.now - day * DAY - self.rng.randint(0, 8) * HOUR
            while events and events[0][0] <= moment:
                events.pop(0)[1]()

            for sku in self.rng.sample(sorted(self.products), 2):
                loc = self.rng.choice(self.locations)
                available = self.stock[(self.products[sku].pk, loc.pk)] - min_by_sku[sku]
                if available > 0:
                    qty = self.rng.randint(1, max(1, available // 3))
                    self._move(sku, "OUT", loc, qty, moment, "staff", note="Venta")

            if day % 7 == 0:
                sku = self.rng.choice(sorted(self.products))
                self._move(sku, "IN", self.locations[0], min_by_sku[sku] * 2, moment, "staff", note="Reposición")

        for _, event in events:
            event()

    def _scheduled_events(self):
        now, events = self.now, []

        for order in self.orders:
            sent, received, receipt = order.plan
            events.append((order.created_at, lambda o=order: self._order_created(o)))
            if sent:
                events.append((now - sent, lambda o=order: self._record(
                    "STATUS_CHANGE", o, "manager", o.sent_at, changes={"status": {"old": "pending", "new": "sent"}})))
            if received:
                events.append((now - received, lambda o=order, w=now - received: self._order_received(o, w)))

        for transfer in self.transfers:
            user, confirmed, received = transfer.plan
            events.append((transfer.created_at, lambda t=transfer, u=user: self._record(
                "CREATE", t, u, t.created_at, overrides={
                    "status": "pending", "received_quantity": 0,
                    "confirmed_by": None, "confirmed_at": None, "completed_at": None,
                })))
            if confirmed:
                events.append((transfer.confirmed_at, lambda t=transfer, u=user: self._transfer_confirmed(t, u)))
            if received:
                events.append((transfer.completed_at, lambda t=transfer, u=user: self._transfer_received(t, u)))

        events.append((now - 6 * HOUR, self._force_low_stock))
        return sorted(events, key=lambda e: e[0])

    def _order_created(self, order):
        self._record("CREATE", order, "manager", order.created_at,
                     overrides={"status": "pending", "sent_at": None, "received_at": None})
        for line in order.lines:
            self._record("CREATE", line, "manager", order.created_at)

    def _order_received(self, order, when):
        _, _, receipt = order.plan
        for line in sorted(order.lines, key=lambda l: l.product.pk):
            qty = receipt.get(line.product.sku)
            if qty:
                self._move(line.product.sku, "IN", order.location, qty, when, "manager", source="order",
                           order=order, key=f"order:{order.pk}:{line.product.pk}:0")
        self._record("STATUS_CHANGE", order, "manager", when,
                     changes={"status": {"old": "sent", "new": order.status}})

    def _transfer_confirmed(self, transfer, user):
        when = transfer.confirmed_at
        self._move(transfer.product.sku, "OUT", transfer.origin, transfer.quantity, when, user,
                   source="transfer", transfer=transfer, key=f"transfer:{transfer.pk}:out")
        self._record("UPDATE", transfer, user, when, changes={
            "status": {"old": "pending", "new": "in_transit"},
            "confirmed_by": {"old": None, "new": self.users[user].pk},
            "confirmed_at": {"old": None, "new": str(when)},
        })
        self._record("TRANSFER_CONFIRMED", transfer, user, when, changes={
            "status": {"old": "pending", "new": "in_transit"}, "quantity": transfer.quantity,
        })

    def _transfer_received(self, transfer, user):
        when = transfer.completed_at
        self._move(transfer.product.sku, "IN", transfer.destination, transfer.quantity, when, user,
                   source="transfer", transfer=transfer, key=f"transfer:{transfer.pk}:in:0")
        self._record("UPDATE", transfer, user, when, changes={
            "received_quantity": {"old": 0, "new": transfer.quantity},
            "status": {"old": "in_transit", "new": "completed"},
            "completed_at": {"old": None, "new": str(when)},
        })

    def _force_low_stock(self):
        when = self.now - 6 * HOUR
        for sku, loc_index, target in LOW_STOCK:
            loc = self.locations[loc_index]
            qty = self.stock[(self.products[sku].pk, loc.pk)] - target
            if qty > 0:
                self._move(sku, "OUT", loc, qty, when, "staff", note="Venta")

    def _move(self, sku, kind, location, qty, when, user, note="", source="manual",
              order=None, transfer=None, key=None):
        """Un movimiento como lo aplicaría StockDomainService: nunca deja stock negativo."""
        product = self.products[sku]
        slot = (product.pk, location.pk)
        old = self.stock.get(slot, 0)
        new = old + qty if kind == "IN" else old - qty
        if new < 0:
            raise ValueError(f"Datos de ejemplo incoherentes: {sku} quedaría negativo en {location.name}")

        item = self.items.get(slot)
        if item is None:
            item = self.items[slot] = StockItem(
                organization=self.org, product=product, location=location, quantity=0, min_stock=product.min_stock,
            )
            self._record("CREATE", item, user, when, overrides={"quantity": 0})
        self.stock[slot] = new

        movement = StockMovement(
            organization=self.org, product=product, movement_type=kind, source_type=source,
            order=order, transfer=transfer,
            origin=location if kind == "OUT" else None,
            destination=location if kind == "IN" else None,
            quantity=qty, note=note, idempotency_key=key, created_at=when,
        )
        self.movements.append(movement)
        self._record("CREATE", movement, user, when)
        self._record("UPDATE", item, user, when, changes={"quantity": {"old": old, "new": new}})


def _bulk_create_dated(model, objs):
    """bulk_create pone created_at = ahora (auto_now_add): se guardan las fechas simuladas y se restauran."""
    dates = [obj.created_at for obj in objs]
    model.objects.bulk_create(objs)
    for obj, when in zip(objs, dates):
        obj.created_at = when
    model.objects.bulk_update(objs, ["created_at"])
