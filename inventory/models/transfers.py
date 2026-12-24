from django.db import models, transaction
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.utils import timezone

import logging

from products.models import Product
from .locations import Location
from .movements import StockMovement
from organizations.models import Organization

from inventory.services.audit import (
    audit_transfer_confirmed,
    audit_transfer_cancelled,
)

logger = logging.getLogger("inventory.domain")
metrics = logging.getLogger("inventory.metrics")


class StockTransfer(models.Model):
    STATUS_CHOICES = (
        ("pending", "Pendiente"),
        ("in_transit", "En tránsito"),
        ("completed", "Completada"),
        ("cancelled", "Cancelada"),
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="transfers",
        db_index=True,
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="transfers"
    )

    origin = models.ForeignKey(
        Location,
        on_delete=models.SET_NULL,
        null=True,
        related_name="transfers_origin"
    )

    destination = models.ForeignKey(
        Location,
        on_delete=models.SET_NULL,
        null=True,
        related_name="transfers_destination"
    )

    quantity = models.PositiveIntegerField()
    received_quantity = models.PositiveIntegerField(default=0)

    note = models.TextField(blank=True)

    idempotency_key = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        db_index=True
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="transfers_created"
    )

    confirmed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transfers_confirmed"
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Transfer #{self.id} - {self.product.name}"

    # ==========================================
    # PROPERTIES
    # ==========================================

    @property
    def pending_quantity(self):
        return self.quantity - self.received_quantity

    @property
    def is_fully_received(self):
        return self.received_quantity >= self.quantity

    # ==========================================
    # CONFIRM (OUT)
    # ==========================================

    def _lock(self):
        """Bloquea la fila y recarga su estado: llamar dentro de transaction.atomic()."""
        StockTransfer.objects.select_for_update().filter(pk=self.pk).first()
        self.refresh_from_db()

    def confirm(self, user):

        with transaction.atomic():
            self._lock()

            # Doble clic o confirmación ya hecha por otro: no se repite la salida
            if self.status != "pending":
                return self

            logger.info("transfer.confirm.start", extra={
                "transfer_id": self.id,
                "product_id": self.product_id,
                "qty": self.quantity,
            })

            old_status = self.status

            StockMovement(
                organization=self.organization,
                product=self.product,
                movement_type="OUT",
                source_type="transfer",
                transfer=self,
                origin=self.origin,
                quantity=self.quantity,
                idempotency_key=f"transfer:{self.id}:out"
            ).save()

            self.status = "in_transit"
            self.confirmed_by = user
            self.confirmed_at = timezone.now()
            self.save(update_fields=["status", "confirmed_by", "confirmed_at"])

            audit_transfer_confirmed(self, user, old_status)

        metrics.info("transfer.confirmed", extra={
            "transfer_id": self.id,
            "qty": self.quantity,
        })

        return self

    # ==========================================
    # RECEIVE PARTIAL
    # ==========================================

    def receive_partial(self, user, qty):

        if qty <= 0:
            raise ValidationError("Cantidad inválida.")

        with transaction.atomic():
            self._lock()

            if self.status != "in_transit":
                raise ValidationError("La transferencia no está en tránsito.")

            logger.info("transfer.receive.start", extra={
                "transfer_id": self.id,
                "qty": qty,
            })

            if qty > self.pending_quantity:
                logger.warning("transfer.over_receive_attempt", extra={
                    "transfer_id": self.id,
                    "pending": self.pending_quantity,
                    "requested": qty,
                })
                raise ValidationError("No puedes recibir más de lo pendiente.")

            StockMovement(
                organization=self.organization,
                product=self.product,
                movement_type="IN",
                source_type="transfer",
                transfer=self,
                destination=self.destination,
                quantity=qty,
                idempotency_key=f"transfer:{self.id}:in:{self.received_quantity}"
            ).save()

            self.received_quantity += qty

            if self.is_fully_received:
                self.status = "completed"
                self.completed_at = timezone.now()

            self.save(update_fields=["received_quantity", "status", "completed_at"])

        metrics.info("transfer.receive.success", extra={
            "transfer_id": self.id,
            "qty": qty,
        })

        return self

    # ==========================================
    # CANCEL
    # ==========================================

    def cancel(self, user):

        with transaction.atomic():
            self._lock()

            if self.status != "pending":
                raise ValidationError("Solo transferencias pendientes pueden cancelarse.")

            logger.warning("transfer.cancel", extra={
                "transfer_id": self.id
            })

            old_status = self.status

            self.status = "cancelled"
            self.confirmed_by = user
            self.save(update_fields=["status", "confirmed_by"])

            audit_transfer_cancelled(self, user, old_status)

        metrics.info("transfer.cancelled", extra={
            "transfer_id": self.id
        })

        return self

    def save(self, *args, **kwargs):
        if self.product and not self.organization_id:
            self.organization = self.product.organization
        super().save(*args, **kwargs)