from django.db import models, transaction
from django.core.exceptions import ValidationError
from django.utils import timezone

import logging

from suppliers.models import Supplier
from products.models import Product
from .locations import Location
from organizations.models import Organization

from inventory.services.audit import audit_order_status
from inventory.services.stock_domain import StockDomainService

from inventory.models.movements import StockMovement

logger = logging.getLogger("inventory.domain")
metrics = logging.getLogger("inventory.metrics")


class Order(models.Model):
    STATUS_CHOICES = (
        ("pending", "Pendiente"),
        ("sent", "Enviado"),
        ("received", "Recibido"),
        ("cancelled", "Cancelado"),
        ("partially_received", "Parcialmente recibido"),
        ("backordered", "Backorder"),
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="orders",
        db_index=True,
    )

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.SET_NULL,
        null=True,
        related_name="orders",
    )

    location = models.ForeignKey(
        Location,
        on_delete=models.SET_NULL,
        null=True,
        related_name="orders",
    )

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")

    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)

    estimated_arrival = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "created_at"]),
        ]

    def __str__(self):
        return f"Order #{self.id} - {self.supplier.name if self.supplier else 'N/A'}"

    # ==========================================
    # PROPERTIES
    # ==========================================

    @property
    def total_items(self):
        return sum(item.quantity for item in self.items.all())

    @property
    def total_cost(self):
        return sum(
            (item.quantity * item.cost_price) for item in self.items.all()
        )

    @property
    def total_received(self):
        return sum(
            self.movements.filter(movement_type="IN").values_list("quantity", flat=True)
        )

    def has_received_stock(self):
        return self.total_received > 0

    # ==========================================
    # DOMAIN RULES
    # ==========================================

    def can_edit(self):
        return self.status in ["pending", "backordered"]

    def can_cancel(self):
        if self.status in ["received", "cancelled"]:
            return False
        if self.has_received_stock():
            return False
        return True

    def can_receive(self):
        return self.status in ["sent", "partially_received", "backordered"]

    # ==========================================
    # ACTIONS
    # ==========================================

    def _lock(self):
        """Bloquea la fila del pedido y recarga su estado: llamar dentro de transaction.atomic()."""
        Order.objects.select_for_update().filter(pk=self.pk).first()
        self.refresh_from_db()

    def mark_as_sent(self, user):
        with transaction.atomic():
            self._lock()

            if self.status != "pending":
                raise ValidationError("Solo pedidos pendientes pueden enviarse.")

            logger.info("order.mark_as_sent", extra={"order_id": self.id})

            old_status = self.status
            self.status = "sent"
            self.sent_at = timezone.now()

            self._skip_audit = True
            self.save(update_fields=["status", "sent_at"])
            del self._skip_audit

            audit_order_status(self, user, old_status)

        metrics.info("order.sent", extra={"order_id": self.id})

    def receive_items(self, user, items_data):
        with transaction.atomic():
            self._lock()

            if not self.can_receive():
                raise ValidationError("Este pedido no admite recepciones en su estado actual.")

            if not self.location:
                raise ValidationError("Pedido sin ubicación.")

            logger.info("order.receive.start", extra={"order_id": self.id})

            old_status = self.status

            StockDomainService.lock_products(
                self.organization_id, [item["product"].id for item in items_data]
            )

            for item_data in sorted(items_data, key=lambda i: i["product"].id):
                product = item_data["product"]
                qty = item_data["quantity"]

                order_item = self.items.filter(product=product).first()

                if not order_item:
                    raise ValidationError("Producto no pertenece al pedido.")

                if qty <= 0:
                    raise ValidationError("Cantidad inválida.")

                # Recalculado con el pedido bloqueado: otra recepción no puede haberse colado
                received = order_item.received_quantity
                if qty > order_item.quantity - received:
                    raise ValidationError("No puedes recibir más de lo pendiente.")

                StockMovement(
                    organization=self.organization,
                    product=product,
                    movement_type="IN",
                    source_type="order",
                    order=self,
                    destination=self.location,
                    quantity=qty,
                    # Determinista: el mismo envío repetido sobre el mismo estado no duplica stock
                    idempotency_key=f"order:{self.id}:{product.id}:{received}",
                ).save()

                metrics.info("order.item.received", extra={
                    "order_id": self.id,
                    "product_id": product.id,
                    "qty": qty,
                })

            # Las líneas cuyo producto se borró ya no se pueden recibir: no cuentan para completar
            total_expected = sum(i.quantity for i in self.items.filter(product__isnull=False))
            total_received = self.total_received

            if total_received == 0:
                self.status = "sent"
            elif total_received < total_expected:
                self.status = "partially_received"
            else:
                self.status = "received"
                self.received_at = timezone.now()

            self._skip_audit = True
            self.save(update_fields=["status", "received_at"])
            del self._skip_audit

            audit_order_status(self, user, old_status)

        metrics.info("order.receive.completed", extra={"order_id": self.id})

    def mark_as_cancelled(self, user):
        with transaction.atomic():
            self._lock()

            if not self.can_cancel():
                raise ValidationError(
                    "No se puede cancelar un pedido con stock ya recibido o en estado final."
                )

            logger.warning("order.cancelled", extra={"order_id": self.id})

            old_status = self.status
            self.status = "cancelled"

            self._skip_audit = True
            self.save(update_fields=["status"])
            del self._skip_audit

            audit_order_status(self, user, old_status)

        metrics.info("order.cancelled", extra={"order_id": self.id})


class OrderItem(models.Model):
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="order_items",
        db_index=True,
    )

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        related_name="order_items",
    )

    quantity = models.PositiveIntegerField()
    cost_price = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        indexes = [
            models.Index(fields=["organization", "order"]),
        ]

    def save(self, *args, **kwargs):
        # La línea siempre pertenece a la organización de su pedido
        if self.order_id:
            self.organization_id = self.order.organization_id
        super().save(*args, **kwargs)

    @property
    def total_cost(self):
        return self.quantity * self.cost_price

    @property
    def received_quantity(self):
        return sum(
            self.order.movements.filter(
                product=self.product,
                movement_type="IN"
            ).values_list("quantity", flat=True)
        )

    @property
    def pending_quantity(self):
        return max(self.quantity - self.received_quantity, 0)