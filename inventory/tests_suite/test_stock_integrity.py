import threading

from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from inventory.models import AuditLog, Location, Order, OrderItem, StockItem, StockMovement, StockTransfer
from organizations.models import Membership, Organization
from products.models import Product
from suppliers.models import Supplier

from .base import BaseTestCase, OrgTestCase


def run_in_threads(target, count=2):
    """Lanza `count` hilos que arrancan a la vez y devuelve las excepciones de cada uno."""
    barrier = threading.Barrier(count)
    errors = []

    def worker():
        try:
            barrier.wait()
            target()
        except Exception as exc:
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return errors


class ConcurrentOrderTest(BaseTestCase):

    def setUp(self):
        super().setUp()
        self.product = Product.objects.create(name="P", sku="P-1", organization=self.org)
        self.location = Location.objects.create(name="Main", organization=self.org)
        self.order = Order.objects.create(organization=self.org, location=self.location, status="sent")
        OrderItem.objects.create(
            organization=self.org, order=self.order, product=self.product, quantity=10, cost_price=1
        )

    def stock(self):
        item = StockItem.objects.filter(product=self.product, location=self.location).first()
        return item.quantity if item else 0

    def test_two_simultaneous_receptions_do_not_duplicate_stock(self):
        def receive():
            order = Order.objects.get(pk=self.order.pk)
            order.receive_items(self.user, [{"product": self.product, "quantity": 10}])

        errors = run_in_threads(receive)

        self.assertEqual(self.stock(), 10)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], ValidationError)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "received")

    def test_stale_send_after_cancel_is_rejected(self):
        Order.objects.filter(pk=self.order.pk).update(status="pending")
        stale = Order.objects.get(pk=self.order.pk)
        Order.objects.get(pk=self.order.pk).mark_as_cancelled(self.user)

        with self.assertRaises(ValidationError):
            stale.mark_as_sent(self.user)

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "cancelled")

    def test_sequential_partial_receptions(self):
        self.order.receive_items(self.user, [{"product": self.product, "quantity": 4}])
        self.order.receive_items(self.user, [{"product": self.product, "quantity": 4}])
        self.order.refresh_from_db()
        self.assertEqual(self.stock(), 8)
        self.assertEqual(self.order.status, "partially_received")

        with self.assertRaises(ValidationError):
            self.order.receive_items(self.user, [{"product": self.product, "quantity": 3}])

        self.order.receive_items(self.user, [{"product": self.product, "quantity": 2}])
        self.order.refresh_from_db()
        self.assertEqual(self.stock(), 10)
        self.assertEqual(self.order.status, "received")

    def test_partial_reception_audits_real_status(self):
        self.order.receive_items(self.user, [{"product": self.product, "quantity": 4}])
        log = AuditLog.objects.filter(model_name="Order", action="STATUS_CHANGE").latest("id")
        self.assertEqual(log.changes["status"], {"old": "sent", "new": "partially_received"})


class ConcurrentTransferTest(BaseTestCase):

    def setUp(self):
        super().setUp()
        self.product = Product.objects.create(name="P", sku="P-1", organization=self.org)
        self.origin = Location.objects.create(name="A", organization=self.org)
        self.dest = Location.objects.create(name="B", organization=self.org)
        StockItem.objects.create(organization=self.org, product=self.product, location=self.origin, quantity=20)
        self.transfer = StockTransfer.objects.create(
            organization=self.org, product=self.product,
            origin=self.origin, destination=self.dest, quantity=10, created_by=self.user,
        )

    def test_two_simultaneous_receptions_of_a_transfer(self):
        self.transfer.confirm(self.user)

        def receive():
            StockTransfer.objects.get(pk=self.transfer.pk).receive_partial(self.user, 10)

        errors = run_in_threads(receive)

        self.assertEqual(len(errors), 1)
        self.assertEqual(StockItem.objects.get(product=self.product, location=self.dest).quantity, 10)
        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.status, "completed")

    def test_cancel_after_confirm_is_rejected(self):
        stale = StockTransfer.objects.get(pk=self.transfer.pk)
        self.transfer.confirm(self.user)

        with self.assertRaises(ValidationError):
            stale.cancel(self.user)

        self.transfer.refresh_from_db()
        self.assertEqual(self.transfer.status, "in_transit")

    def test_confirm_audits_in_transit(self):
        self.transfer.confirm(self.user)
        log = AuditLog.objects.filter(action="TRANSFER_CONFIRMED").latest("id")
        self.assertEqual(log.changes["status"], {"old": "pending", "new": "in_transit"})


class AdvisoryLockTest(BaseTestCase):

    def test_movement_takes_advisory_lock_per_product(self):
        product = Product.objects.create(name="P", sku="P-1", organization=self.org)
        location = Location.objects.create(name="Main", organization=self.org)

        with CaptureQueriesContext(connection) as ctx:
            StockMovement(
                organization=self.org, product=product, movement_type="IN",
                destination=location, quantity=1,
            ).save()

        locks = [q["sql"] for q in ctx.captured_queries if "pg_advisory_xact_lock" in q["sql"]]
        self.assertIn(f"pg_advisory_xact_lock({self.org.id}, {product.id})", locks[0])


class OrderViewsTest(OrgTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.location = Location.objects.create(organization=cls.org, name="Central")
        cls.supplier = Supplier.objects.create(organization=cls.org, name="Prov")
        cls.p1 = Product.objects.create(organization=cls.org, name="Uno", sku="U-1")
        cls.p2 = Product.objects.create(organization=cls.org, name="Dos", sku="D-2")

    def order_data(self, lines, **extra):
        data = {
            "supplier": self.supplier.pk,
            "location": self.location.pk,
            "estimated_arrival": "",
            "items-TOTAL_FORMS": str(len(lines)),
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            **extra,
        }
        for i, (product, qty) in enumerate(lines):
            data[f"items-{i}-product"] = product.pk
            data[f"items-{i}-quantity"] = qty
            data[f"items-{i}-cost_price"] = "1.50"
        return data

    def test_create_order_with_lines(self):
        self.login(self.manager)
        response = self.client.post(reverse("order_create"), self.order_data([(self.p1, 5), (self.p2, 3)]))

        order = Order.objects.get()
        self.assertRedirects(response, reverse("order_detail", args=[order.pk]), fetch_redirect_response=False)
        self.assertEqual(order.organization, self.org)
        self.assertEqual(order.items.count(), 2)
        self.assertFalse(OrderItem.objects.exclude(organization=self.org).exists())

    def test_status_cannot_be_set_from_form(self):
        self.login(self.manager)
        self.client.post(reverse("order_create"), self.order_data([(self.p1, 5)], status="received"))
        self.assertEqual(Order.objects.get().status, "pending")

    def test_same_product_twice_is_rejected(self):
        self.login(self.manager)
        response = self.client.post(reverse("order_create"), self.order_data([(self.p1, 5), (self.p1, 2)]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "mismo producto")
        self.assertFalse(Order.objects.exists())

    def test_staff_cannot_create_orders(self):
        self.login(self.staff)
        self.assertEqual(self.client.get(reverse("order_create")).status_code, 403)

    def test_send_and_cancel_by_post(self):
        order = Order.objects.create(organization=self.org, location=self.location)
        self.login(self.manager)
        self.client.post(reverse("order_send", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, "sent")
        self.client.post(reverse("order_cancel", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, "cancelled")


class InsufficientStockViewsTest(OrgTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.a = Location.objects.create(organization=cls.org, name="A")
        cls.b = Location.objects.create(organization=cls.org, name="B")
        cls.product = Product.objects.create(organization=cls.org, name="P", sku="P-1")
        StockItem.objects.create(organization=cls.org, product=cls.product, location=cls.a, quantity=3)

    def test_stock_out_without_stock_shows_form_error(self):
        self.login(self.staff)
        response = self.client.post(reverse("stockmovement_create"), {
            "product": self.product.pk, "movement_type": "OUT", "quantity": 10, "location": self.a.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Stock insuficiente")
        self.assertEqual(StockItem.objects.get(product=self.product, location=self.a).quantity, 3)

    def test_stock_out_from_empty_location_shows_form_error(self):
        self.login(self.staff)
        response = self.client.post(reverse("stockmovement_create"), {
            "product": self.product.pk, "movement_type": "OUT", "quantity": 1, "location": self.b.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Stock insuficiente")

    def test_transfer_without_stock_shows_form_error(self):
        self.login(self.staff)
        response = self.client.post(reverse("transfer_create"), {
            "product": self.product.pk, "origin": self.a.pk, "destination": self.b.pk, "quantity": 10,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Stock insuficiente")
        self.assertFalse(StockTransfer.objects.exists())

    def test_confirm_transfer_without_stock_shows_error(self):
        transfer = StockTransfer.objects.create(
            organization=self.org, product=self.product, origin=self.a, destination=self.b, quantity=10,
        )
        self.login(self.manager)
        response = self.client.post(reverse("transfer_confirm", args=[transfer.pk]), {"confirmar": "1"}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Stock insuficiente")
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, "pending")


class OrganizationDeletionTest(OrgTestCase):

    def test_delete_organization_with_data(self):
        location = Location.objects.create(organization=self.org, name="Central")
        product = Product.objects.create(organization=self.org, name="P", sku="P-1")
        StockMovement(
            organization=self.org, product=product, movement_type="IN", destination=location, quantity=5,
        ).save()
        order = Order.objects.create(organization=self.org, location=location)
        OrderItem.objects.create(order=order, product=product, quantity=1, cost_price=1)

        self.org.delete()

        self.assertFalse(Organization.objects.filter(pk=self.org.pk).exists())
        self.assertFalse(Product.objects.filter(organization_id=self.org.pk).exists())
        self.assertFalse(AuditLog.objects.filter(organization_id=self.org.pk).exists())
        self.assertTrue(Organization.objects.filter(pk=self.other_org.pk).exists())

    def test_delete_owner_user_deletes_its_organization(self):
        Product.objects.create(organization=self.other_org, name="P", sku="P-1")
        Membership.objects.filter(organization=self.other_org).delete()
        self.other_owner.delete()
        self.assertFalse(Organization.objects.filter(pk=self.other_org.pk).exists())

    def test_deleting_a_product_is_still_audited(self):
        product = Product.objects.create(organization=self.org, name="P", sku="P-1")
        product.delete()
        self.assertTrue(AuditLog.objects.filter(model_name="Product", action="DELETE").exists())


class ReceiveOrderWithDeletedProductTest(OrgTestCase):
    """Un pedido con una línea cuyo producto se ha borrado (product queda a None)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.location = Location.objects.create(organization=cls.org, name="Central")

    def setUp(self):
        self.login(self.staff)
        self.kept = Product.objects.create(organization=self.org, name="Queda", sku="Q-1")
        gone = Product.objects.create(organization=self.org, name="Borrado", sku="B-1")
        self.order = Order.objects.create(organization=self.org, location=self.location, status="sent")
        self.kept_line = OrderItem.objects.create(order=self.order, product=self.kept, quantity=5, cost_price=1)
        self.gone_line = OrderItem.objects.create(order=self.order, product=gone, quantity=3, cost_price=1)
        gone.delete()
        self.url = reverse("order_receive", args=[self.order.pk])

    def test_page_shows_deleted_line_without_input(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Producto eliminado")
        self.assertContains(response, f'name="qty_{self.kept_line.pk}"')
        self.assertNotContains(response, f'name="qty_{self.gone_line.pk}"')

    def test_post_ignores_deleted_line_and_completes_order(self):
        response = self.client.post(self.url, {
            f"qty_{self.kept_line.pk}": 5, f"qty_{self.gone_line.pk}": 3,
        })
        self.assertRedirects(
            response, reverse("order_detail", args=[self.order.pk]), fetch_redirect_response=False
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "received")
        self.assertEqual(StockItem.objects.get(product=self.kept, location=self.location).quantity, 5)

    def test_post_with_only_deleted_line_is_rejected(self):
        response = self.client.post(self.url, {f"qty_{self.gone_line.pk}": 3})
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "sent")
        self.assertFalse(StockMovement.objects.filter(order=self.order).exists())

    def test_order_with_deleted_line_can_be_cancelled(self):
        self.login(self.manager)
        detail = reverse("order_detail", args=[self.order.pk])
        self.assertEqual(self.client.get(detail).status_code, 200)
        self.client.post(reverse("order_cancel", args=[self.order.pk]))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "cancelled")


class StockAdjustmentFormErrorsTest(OrgTestCase):
    """Un ajuste incompleto o con datos de otra organización muestra el error del campo, no un 500."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.location = Location.objects.create(organization=cls.org, name="Central")
        cls.product = Product.objects.create(organization=cls.org, name="P", sku="P-1")
        cls.foreign = Product.objects.create(organization=cls.other_org, name="Ajeno", sku="X-1")

    def post(self, **overrides):
        self.login(self.staff)
        data = {"product": self.product.pk, "movement_type": "IN", "quantity": 1, "location": self.location.pk}
        data.update(overrides)
        return self.client.post(reverse("stockmovement_create"), {k: v for k, v in data.items() if v is not None})

    def assertFieldError(self, response, field):
        self.assertEqual(response.status_code, 200)
        self.assertIn(field, response.context["form"].errors)
        self.assertFalse(StockMovement.objects.exists())

    def test_without_product(self):
        self.assertFieldError(self.post(product=None), "product")

    def test_with_product_of_other_organization(self):
        self.assertFieldError(self.post(product=self.foreign.pk), "product")

    def test_without_quantity(self):
        self.assertFieldError(self.post(quantity=None), "quantity")

    def test_with_empty_quantity(self):
        self.assertFieldError(self.post(quantity=""), "quantity")
