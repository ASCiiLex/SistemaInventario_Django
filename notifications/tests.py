from django.db import connection
from django.test.utils import CaptureQueriesContext

from inventory.models import Location, StockMovement
from inventory.tests_suite.base import OrgTestCase
from notifications.constants import Events
from notifications.models import Notification, UserNotification
from notifications.services import sync_notifications_for_org
from products.models import Product


class SyncNotificationsTest(OrgTestCase):
    """Sincronización de avisos de stock bajo (por almacén) y de producto en riesgo (global)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.central = Location.objects.create(organization=cls.org, name="Central")
        cls.norte = Location.objects.create(organization=cls.org, name="Norte")

    def setUp(self):
        self.product = Product.objects.create(organization=self.org, name="Tornillo", sku="T-1", min_stock=10)

    def move(self, kind, location, qty, product=None):
        StockMovement(
            organization=self.org, product=product or self.product, movement_type=kind,
            origin=location if kind == "OUT" else None,
            destination=location if kind == "IN" else None, quantity=qty,
        ).save()

    def active(self, type_):
        return Notification.objects.filter(organization=self.org, type=type_, is_active=True)

    def test_low_stock_in_one_location_only(self):
        self.move("IN", self.central, 5)
        self.move("IN", self.norte, 50)

        sync_notifications_for_org(self.org)

        low = self.active(Events.STOCK_LOW).get()
        self.assertEqual((low.product, low.location), (self.product, self.central))
        self.assertEqual(low.message, "Stock bajo en Central: Tornillo")
        self.assertEqual(low.priority, "warning")
        # Total 55 por encima del mínimo total 20: no está en riesgo
        self.assertFalse(self.active(Events.PRODUCT_RISK).exists())

    def test_product_risk_when_total_below_total_minimum(self):
        self.move("IN", self.central, 5)
        self.move("IN", self.norte, 12)

        sync_notifications_for_org(self.org)

        risk = self.active(Events.PRODUCT_RISK).get()
        self.assertEqual(risk.product, self.product)
        self.assertEqual(risk.location, self.central)
        self.assertEqual(risk.priority, "critical")
        self.assertEqual(risk.message, "Producto en riesgo: Tornillo")

    def test_every_member_gets_each_notification_once(self):
        self.move("IN", self.central, 5)

        sync_notifications_for_org(self.org)
        sync_notifications_for_org(self.org)

        notification = self.active(Events.STOCK_LOW).get()
        users = set(UserNotification.objects.filter(notification=notification).values_list("user_id", flat=True))
        self.assertEqual(users, {self.owner.pk, self.admin.pk, self.manager.pk, self.staff.pk})
        self.assertEqual(Notification.objects.filter(organization=self.org).count(), 2)

    def test_restock_deactivates_and_new_drop_reactivates(self):
        self.move("IN", self.central, 5)
        sync_notifications_for_org(self.org)

        self.move("IN", self.central, 40)
        sync_notifications_for_org(self.org)
        self.assertFalse(self.active(Events.STOCK_LOW).exists())
        self.assertFalse(self.active(Events.PRODUCT_RISK).exists())

        self.move("OUT", self.central, 40)
        sync_notifications_for_org(self.org)
        self.assertEqual(self.active(Events.STOCK_LOW).count(), 1)
        self.assertEqual(Notification.objects.filter(organization=self.org, type=Events.STOCK_LOW).count(), 1)

    def test_other_organization_is_untouched(self):
        other_location = Location.objects.create(organization=self.other_org, name="Otro")
        other_product = Product.objects.create(organization=self.other_org, name="Otro", sku="O-1", min_stock=10)
        StockMovement(
            organization=self.other_org, product=other_product, movement_type="IN",
            destination=other_location, quantity=1,
        ).save()

        sync_notifications_for_org(self.org)

        self.assertFalse(Notification.objects.filter(organization=self.other_org).exists())

    def test_queries_do_not_grow_with_products(self):
        def queries():
            with CaptureQueriesContext(connection) as ctx:
                sync_notifications_for_org(self.org)
            return len(ctx.captured_queries)

        self.move("IN", self.central, 5)
        queries()
        for i in range(5):
            product = Product.objects.create(organization=self.org, name=f"P{i}", sku=f"P-{i}", min_stock=10)
            self.move("IN", self.central, 3, product=product)
            self.move("IN", self.norte, 3, product=product)

        self.assertLessEqual(queries(), 10)
