from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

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


class NotificationActionsMethodTest(OrgTestCase):
    """Las acciones sobre avisos solo aceptan POST: un GET no cambia nada."""

    def setUp(self):
        self.login(self.staff)
        # Un aviso de movimiento: la sincronización del panel solo toca los de stock
        notification = Notification.objects.create(
            organization=self.org, type=Events.MOVEMENT_CREATED, message="Aviso"
        )
        self.un = UserNotification.objects.create(user=self.staff, notification=notification)

    def actions(self):
        pk = self.un.pk
        return [
            reverse("notifications:notifications_mark_all_read"),
            reverse("notifications:notification_mark_read", args=[pk]),
            reverse("notifications:notification_mark_unread", args=[pk]),
            reverse("notifications:notifications_toggle_all"),
            reverse("notifications:notifications_panel_toggle_all"),
            reverse("notifications:notifications_panel_mark_all"),
            reverse("notifications:notifications_panel_mark_one", args=[pk]),
            reverse("notifications:notifications_panel_mark_unread", args=[pk]),
        ]

    def state(self):
        self.un.refresh_from_db()
        self.un.notification.refresh_from_db()
        return self.un.seen, self.un.notification.is_active

    def test_get_is_rejected_and_changes_nothing(self):
        for seen in (False, True):
            UserNotification.objects.filter(pk=self.un.pk).update(seen=seen)
            for url in self.actions():
                with self.subTest(url=url, seen=seen):
                    self.assertEqual(self.client.get(url, headers={"HX-Request": "true"}).status_code, 405)
                    self.assertEqual(self.state(), (seen, True))

    def test_post_with_htmx(self):
        pk = self.un.pk
        # Cada paso parte del estado que deja el anterior: (visto, aviso activo)
        steps = [
            (reverse("notifications:notifications_mark_all_read"), (True, True)),
            (reverse("notifications:notification_mark_unread", args=[pk]), (False, True)),
            (reverse("notifications:notification_mark_read", args=[pk]), (True, True)),
            (reverse("notifications:notifications_toggle_all"), (False, True)),
            (reverse("notifications:notifications_panel_toggle_all"), (True, True)),
            (reverse("notifications:notifications_panel_mark_unread", args=[pk]), (False, True)),
            (reverse("notifications:notifications_panel_mark_one", args=[pk]), (True, False)),
            (reverse("notifications:notifications_panel_mark_all"), (True, False)),
        ]
        for url, state in steps:
            with self.subTest(url=url):
                response = self.client.post(url, headers={"HX-Request": "true"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.state(), state)

    def test_post_without_htmx(self):
        for name in ("notifications:notifications_toggle_all", "notifications:notifications_panel_toggle_all"):
            with self.subTest(name=name):
                response = self.client.post(reverse(name))
                self.assertRedirects(response, reverse("notifications:notifications_list"))

        response = self.client.post(reverse("notifications:notification_mark_read", args=[self.un.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.state()[0])

    def test_post_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.staff)
        response = client.post(reverse("notifications:notification_mark_read", args=[self.un.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.state()[0])
