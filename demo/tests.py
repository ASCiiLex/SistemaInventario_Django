import time
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.db.models import Sum
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from inventory.models import AuditLog, Location, Order, StockItem, StockMovement, StockTransfer
from notifications.models import Notification
from organizations.models import Membership, Organization
from products.models import Product

from demo import services
from demo.services import create_demo, purge_expired_demos


def start_demo(client, ip="203.0.113.10"):
    return client.post(reverse("demo_start"), REMOTE_ADDR=ip)


@override_settings(DEMO_ENABLED=True)
class DemoTestCase(TestCase):
    def setUp(self):
        cache.clear()


class DemoCreationTest(DemoTestCase):
    def test_login_page_shows_button_only_when_enabled(self):
        self.assertContains(self.client.get(reverse("login")), "Entrar en la demo")
        with self.settings(DEMO_ENABLED=False):
            self.assertNotContains(self.client.get(reverse("login")), "Entrar en la demo")

    def test_button_is_a_plain_post_form_with_waiting_state(self):
        page = self.client.get(reverse("login")).content.decode()
        form = page[page.index('<form method="post" action="/demo/"'):]
        form = form[:form.index("</form>")]
        # Funciona sin JavaScript: POST con CSRF y botón de envío normal
        self.assertIn("csrfmiddlewaretoken", form)
        self.assertIn('<button class="btn btn-outline-success w-100" id="demo-button">Entrar en la demo</button>', form)
        self.assertIn("Preparando tu demo…", page)
        self.assertIn('addEventListener("pageshow"', page)

    def test_disabled_returns_404(self):
        with self.settings(DEMO_ENABLED=False):
            self.assertEqual(start_demo(self.client).status_code, 404)
        self.assertFalse(Organization.objects.exists())

    def test_get_does_not_create(self):
        self.assertEqual(self.client.get(reverse("demo_start")).status_code, 405)
        self.assertFalse(Organization.objects.exists())

    def test_post_creates_demo_and_opens_dashboard(self):
        started = time.monotonic()
        response = start_demo(self.client)
        elapsed = time.monotonic() - started

        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        self.assertLess(elapsed, 3)

        org = Organization.objects.get()
        self.assertTrue(org.is_demo)
        self.assertAlmostEqual(
            org.demo_expires_at, timezone.now() + timedelta(hours=24), delta=timedelta(minutes=1)
        )

        roles = dict(Membership.objects.filter(organization=org).values_list("role", "user__username"))
        self.assertEqual(set(roles), {"owner", "manager", "staff"})
        for user in User.objects.all():
            self.assertFalse(user.has_usable_password())

        dashboard = self.client.get(reverse("dashboard"))
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "Demo con datos ficticios: se borra en 24 h")

    def test_second_click_returns_to_same_demo(self):
        start_demo(self.client)
        start_demo(self.client)
        self.assertEqual(Organization.objects.count(), 1)

    def test_sample_data(self):
        org, _ = create_demo()

        self.assertEqual(Product.objects.filter(organization=org).count(), 14)
        self.assertEqual(Location.objects.filter(organization=org).count(), 3)
        self.assertEqual(
            set(Order.objects.filter(organization=org).values_list("status", flat=True)),
            {"pending", "sent", "partially_received", "received"},
        )
        self.assertTrue({"pending", "in_transit"} <= set(
            StockTransfer.objects.filter(organization=org).values_list("status", flat=True)
        ))

        oldest = StockMovement.objects.filter(organization=org).order_by("created_at").first()
        self.assertLess(oldest.created_at, timezone.now() - timedelta(days=29))

        low = [i for i in StockItem.objects.filter(organization=org) if i.is_below_minimum]
        self.assertGreaterEqual(len(low), 3)
        self.assertTrue(Notification.objects.filter(organization=org, is_active=True).exists())

        self.assertTrue(AuditLog.objects.filter(organization=org, action="STATUS_CHANGE").exists())
        self.assertTrue(AuditLog.objects.filter(organization=org, action="TRANSFER_CONFIRMED").exists())

    def test_stock_matches_movements(self):
        org, _ = create_demo()

        for item in StockItem.objects.filter(organization=org):
            movements = StockMovement.objects.filter(organization=org, product=item.product)
            entered = movements.filter(movement_type="IN", destination=item.location)
            left = movements.filter(movement_type="OUT", origin=item.location)
            total = (entered.aggregate(s=Sum("quantity"))["s"] or 0) - (left.aggregate(s=Sum("quantity"))["s"] or 0)
            self.assertEqual(item.quantity, total, f"{item.product.sku} @ {item.location.name}")


class DemoIsolationTest(DemoTestCase):
    def test_two_demos_never_see_each_other(self):
        first, second = self.client, self.client_class()
        start_demo(first, ip="203.0.113.1")
        start_demo(second, ip="203.0.113.2")

        org_a, org_b = Organization.objects.order_by("pk")
        product_b = Product.objects.filter(organization=org_b).first()
        order_b = Order.objects.filter(organization=org_b).first()

        self.assertEqual(first.get(reverse("product_detail", args=[product_b.pk])).status_code, 404)
        self.assertEqual(first.get(reverse("order_detail", args=[order_b.pk])).status_code, 404)

        members = first.get(reverse("members_list"))
        self.assertContains(members, org_a.owner.username)
        self.assertNotContains(members, org_b.owner.username)


class DemoExpiryTest(DemoTestCase):
    def setUp(self):
        super().setUp()
        self.real_owner = User.objects.create_user("real", password="x")
        self.real_org = Organization.objects.create(name="Real", slug="real", owner=self.real_owner)
        Membership.objects.create(user=self.real_owner, organization=self.real_org, role="owner")

    def expire(self, org):
        Organization.objects.filter(pk=org.pk).update(demo_expires_at=timezone.now() - timedelta(minutes=1))

    def test_purge_removes_expired_demos_and_their_users_only(self):
        old, _ = create_demo()
        fresh, _ = create_demo()
        self.expire(old)
        old_users = list(Membership.objects.filter(organization=old).values_list("user_id", flat=True))

        # Un usuario real invitado a la demo caducada no se borra
        Membership.objects.create(user=self.real_owner, organization=old, role="staff")

        self.assertEqual(purge_expired_demos(), 1)

        self.assertFalse(Organization.objects.filter(pk=old.pk).exists())
        self.assertFalse(User.objects.filter(pk__in=old_users).exists())
        self.assertFalse(Product.objects.filter(organization_id=old.pk).exists())
        self.assertTrue(Organization.objects.filter(pk=fresh.pk).exists())
        self.assertTrue(Organization.objects.filter(pk=self.real_org.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.real_owner.pk).exists())

    def test_purge_never_deletes_real_organizations(self):
        Organization.objects.filter(pk=self.real_org.pk).update(created_at=timezone.now() - timedelta(days=90))
        purge_expired_demos()
        self.assertTrue(Organization.objects.filter(pk=self.real_org.pk).exists())

    def test_creating_a_demo_purges_expired_ones(self):
        old, _ = create_demo()
        self.expire(old)
        start_demo(self.client)
        self.assertFalse(Organization.objects.filter(pk=old.pk).exists())

    def test_creating_a_demo_purges_only_the_oldest_expired(self):
        # Borrar una demo cuesta decenas de consultas: el visitante no paga por todas las caducadas
        olds = [create_demo()[0] for _ in range(3)]
        for days, org in zip((3, 2, 1), olds):
            Organization.objects.filter(pk=org.pk).update(demo_expires_at=timezone.now() - timedelta(days=days))

        start_demo(self.client)

        self.assertFalse(Organization.objects.filter(pk=olds[0].pk).exists())
        self.assertEqual(Organization.objects.filter(pk__in=[o.pk for o in olds[1:]]).count(), 2)

        call_command("purge_demos", stdout=StringIO())
        self.assertFalse(Organization.objects.filter(pk__in=[o.pk for o in olds]).exists())

    def test_purge_command(self):
        old, _ = create_demo()
        self.expire(old)
        out = StringIO()
        call_command("purge_demos", stdout=out)
        self.assertIn("1", out.getvalue())
        self.assertFalse(Organization.objects.filter(pk=old.pk).exists())


class DemoLimitsTest(DemoTestCase):
    def setUp(self):
        super().setUp()
        # Los límites no dependen de los datos de ejemplo: sin ellos el test va más rápido
        patcher = mock.patch.object(services, "populate")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_five_per_hour_per_ip(self):
        for _ in range(5):
            self.assertEqual(start_demo(self.client_class()).status_code, 302)

        blocked = start_demo(self.client_class())
        self.assertEqual(blocked.status_code, 429)
        self.assertContains(blocked, "demasiadas demos", status_code=429)

        self.assertEqual(start_demo(self.client_class(), ip="198.51.100.7").status_code, 302)
        self.assertEqual(Organization.objects.count(), 6)

    def test_forwarded_ip_uses_last_hop(self):
        for _ in range(5):
            self.client_class().post(
                reverse("demo_start"), HTTP_X_FORWARDED_FOR=f"10.0.0.{_}, 203.0.113.50"
            )
        blocked = self.client_class().post(reverse("demo_start"), HTTP_X_FORWARDED_FOR="10.9.9.9, 203.0.113.50")
        self.assertEqual(blocked.status_code, 429)

    def test_real_ip_header_separates_visitors_behind_same_last_hop(self):
        # Dos visitantes cuyo X-Forwarded-For acaba en la misma IP interna del proxy
        def start(real_ip, first_hop):
            return self.client_class().post(
                reverse("demo_start"),
                HTTP_X_REAL_IP=real_ip,
                HTTP_X_FORWARDED_FOR=f"{first_hop}, 10.0.0.1",
            )

        for _ in range(5):
            self.assertEqual(start("203.0.113.1", "203.0.113.1").status_code, 302)
        self.assertEqual(start("203.0.113.1", "203.0.113.1").status_code, 429)
        self.assertEqual(start("198.51.100.2", "198.51.100.2").status_code, 302)

    def test_active_cap_deletes_oldest(self):
        with mock.patch.object(services, "MAX_ACTIVE_DEMOS", 2):
            first, _ = create_demo()
            second, _ = create_demo()
            third, _ = create_demo()

        self.assertFalse(Organization.objects.filter(pk=first.pk).exists())
        self.assertEqual(set(Organization.objects.values_list("pk", flat=True)), {second.pk, third.pk})


class DemoRestrictionsTest(DemoTestCase):
    def setUp(self):
        super().setUp()
        start_demo(self.client)
        self.org = Organization.objects.get()
        self.staff = Membership.objects.get(organization=self.org, role="staff")

    def test_members_list_is_visible_without_management(self):
        response = self.client.get(reverse("members_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.staff.user.username)
        self.assertNotContains(response, reverse("invite_member"))
        self.assertNotContains(response, reverse("toggle_member", args=[self.staff.pk]))

    def test_member_management_is_forbidden(self):
        real = User.objects.create_user("real", email="real@example.com", password="x")

        invite = self.client.post(reverse("invite_member"), {"email": real.email, "role": "staff"})
        role = self.client.post(reverse("update_role", args=[self.staff.pk]), {"role": "admin"})
        toggle = self.client.post(reverse("toggle_member", args=[self.staff.pk]))

        self.assertEqual([invite.status_code, role.status_code, toggle.status_code], [403, 403, 403])
        self.assertFalse(Membership.objects.filter(user=real).exists())
        self.staff.refresh_from_db()
        self.assertEqual((self.staff.role, self.staff.is_active), ("staff", True))

    def test_product_image_is_not_accepted(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        form_page = self.client.get(reverse("product_create"))
        self.assertNotContains(form_page, 'name="image"')

        gif = SimpleUploadedFile(
            "x.gif", b"GIF89a\x01\x00\x01\x00\x00\x00\x00;", content_type="image/gif"
        )
        category = self.org.categories.first()
        self.client.post(reverse("product_create"), {
            "name": "Nuevo", "sku": "NEW-1", "category": category.pk, "min_stock": 0,
            "cost_price": "1", "sale_price": "2", "image": gif,
        })
        product = Product.objects.get(organization=self.org, sku="NEW-1")
        self.assertFalse(product.image)

    def test_real_organization_keeps_member_management(self):
        owner = User.objects.create_user("boss", password="x")
        org = Organization.objects.create(name="Real", slug="real", owner=owner)
        Membership.objects.create(user=owner, organization=org, role="owner")
        client = self.client_class()
        client.force_login(owner)
        self.assertContains(client.get(reverse("members_list")), reverse("invite_member"))


class SeedCommandTest(TestCase):
    def test_refuses_without_debug(self):
        from django.core.management.base import CommandError

        with self.settings(DEBUG=False), self.assertRaises(CommandError):
            call_command("seed", stdout=StringIO())
        self.assertFalse(Organization.objects.exists())

    def test_creates_local_organization_with_random_password(self):
        out = StringIO()
        with self.settings(DEBUG=True):
            call_command("seed", stdout=out)
            call_command("seed", stdout=StringIO())

        org = Organization.objects.get()
        self.assertFalse(org.is_demo)
        self.assertEqual(Product.objects.filter(organization=org).count(), 14)

        admin = User.objects.get(username="admin")
        self.assertTrue(admin.is_superuser)
        password = out.getvalue().split("contraseña: ")[1].split()[0]
        self.assertTrue(admin.check_password(password))
        self.assertGreaterEqual(len(password), 16)


class ClientIpTest(TestCase):
    def ip(self, **meta):
        from django.test import RequestFactory

        from demo.views import client_ip

        return client_ip(RequestFactory().post("/demo/", **meta))

    def test_prefers_x_real_ip(self):
        self.assertEqual(
            self.ip(HTTP_X_REAL_IP="203.0.113.9", HTTP_X_FORWARDED_FOR="198.51.100.1, 10.0.0.1"),
            "203.0.113.9",
        )

    def test_falls_back_to_last_forwarded_hop_then_remote_addr(self):
        self.assertEqual(self.ip(HTTP_X_FORWARDED_FOR="198.51.100.1, 203.0.113.5"), "203.0.113.5")
        self.assertEqual(self.ip(REMOTE_ADDR="192.0.2.4"), "192.0.2.4")

    def test_ignores_values_that_are_not_ips(self):
        self.assertEqual(
            self.ip(HTTP_X_REAL_IP="nope", HTTP_X_FORWARDED_FOR="1.1.1.1, <script>", REMOTE_ADDR="192.0.2.4"),
            "192.0.2.4",
        )
        self.assertEqual(self.ip(HTTP_X_REAL_IP=" 2001:db8::1 "), "2001:db8::1")


class DemoBulkDataTest(DemoTestCase):
    """La demo se guarda en bloque: los datos tienen que quedar como los dejaría el dominio."""

    @classmethod
    def setUpTestData(cls):
        cls.org, cls.owner = create_demo()

    def test_creation_query_budget(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            create_demo()
        self.assertLessEqual(len(ctx.captured_queries), 100)

    def test_stock_never_negative_over_time(self):
        running = {}
        for m in StockMovement.objects.filter(organization=self.org).order_by("created_at", "pk"):
            if m.movement_type == "IN":
                running[(m.product_id, m.destination_id)] = running.get((m.product_id, m.destination_id), 0) + m.quantity
            else:
                slot = (m.product_id, m.origin_id)
                running[slot] = running.get(slot, 0) - m.quantity
                self.assertGreaterEqual(running[slot], 0, f"{m.product.sku} el {m.created_at}")

    def test_orders_match_their_movements(self):
        for order in Order.objects.filter(organization=self.org).prefetch_related("items"):
            expected = sum(i.quantity for i in order.items.all())
            received = order.total_received
            for item in order.items.all():
                self.assertLessEqual(item.received_quantity, item.quantity)
            expected_status = {
                "pending": received == 0 and order.sent_at is None,
                "sent": received == 0 and order.sent_at is not None,
                "partially_received": 0 < received < expected,
                "received": received == expected and order.received_at is not None,
            }
            self.assertTrue(expected_status[order.status], f"pedido {order.pk} {order.status}")
            self.assertTrue(order.created_at <= (order.sent_at or order.created_at) <= timezone.now())

    def test_transfers_match_their_movements(self):
        for transfer in StockTransfer.objects.filter(organization=self.org):
            outs = transfer.movements.filter(movement_type="OUT")
            ins = transfer.movements.filter(movement_type="IN").aggregate(s=Sum("quantity"))["s"] or 0
            confirmed = transfer.status in ("in_transit", "completed")
            self.assertEqual(outs.count(), 1 if confirmed else 0, transfer.status)
            if confirmed:
                self.assertEqual(outs.get().quantity, transfer.quantity)
            self.assertEqual(ins, transfer.received_quantity)
            self.assertEqual(transfer.status == "completed", transfer.received_quantity == transfer.quantity)

    def test_audit_dates_follow_operations(self):
        logs = AuditLog.objects.filter(organization=self.org)
        self.assertLess(logs.order_by("created_at").first().created_at, timezone.now() - timedelta(days=29))
        received = Order.objects.get(organization=self.org, status="received")
        change = logs.get(model_name="Order", object_id=received.pk, action="STATUS_CHANGE", changes__status__new="received")
        self.assertAlmostEqual(change.created_at, received.received_at, delta=timedelta(seconds=1))
        for movement in StockMovement.objects.filter(organization=self.org)[:20]:
            log = logs.get(model_name="StockMovement", object_id=movement.pk, action="CREATE")
            self.assertEqual(log.created_at, movement.created_at)


class DemoRealOperationsTest(DemoTestCase):
    """Sobre una demo creada en bloque, las acciones reales del dominio siguen funcionando."""

    def setUp(self):
        super().setUp()
        self.org, self.owner = create_demo()

    def test_receive_sent_and_complete_partial_order(self):
        sent = Order.objects.get(organization=self.org, status="sent")
        sent.receive_items(self.owner, [{"product": i.product, "quantity": i.quantity} for i in sent.items.all()])
        sent.refresh_from_db()
        self.assertEqual(sent.status, "received")

        partial = Order.objects.get(organization=self.org, status="partially_received")
        pending = [{"product": i.product, "quantity": i.pending_quantity} for i in partial.items.all() if i.pending_quantity]
        partial.receive_items(self.owner, pending)
        partial.refresh_from_db()
        self.assertEqual(partial.status, "received")
        self.assertEqual(partial.total_received, sum(i.quantity for i in partial.items.all()))

    def test_confirm_and_receive_transfers(self):
        pending = StockTransfer.objects.get(organization=self.org, status="pending")
        pending.confirm(self.owner)
        pending.receive_partial(self.owner, pending.quantity)
        pending.refresh_from_db()
        self.assertEqual(pending.status, "completed")

        in_transit = StockTransfer.objects.get(organization=self.org, status="in_transit")
        in_transit.receive_partial(self.owner, in_transit.quantity)
        in_transit.refresh_from_db()
        self.assertEqual(in_transit.status, "completed")

    def test_manual_movements_and_stock_still_add_up(self):
        item = StockItem.objects.filter(organization=self.org, quantity__gt=0).first()
        StockMovement(
            organization=self.org, product=item.product, movement_type="OUT",
            origin=item.location, quantity=item.quantity,
        ).save()
        item.refresh_from_db()
        self.assertEqual(item.quantity, 0)
        with self.assertRaises(Exception):
            StockMovement(
                organization=self.org, product=item.product, movement_type="OUT",
                origin=item.location, quantity=1,
            ).save()
