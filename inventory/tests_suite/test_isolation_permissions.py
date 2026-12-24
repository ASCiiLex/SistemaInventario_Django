from django.contrib.auth.models import User
from django.urls import reverse

from categories.models import Category
from inventory.models import Location, Order, StockTransfer
from organizations.models import Membership, Organization
from products.models import Product
from suppliers.models import Supplier

from .base import OrgTestCase


class OrganizationIsolationTest(OrgTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.own_supplier = Supplier.objects.create(organization=cls.org, name="Propio")
        cls.foreign_supplier = Supplier.objects.create(organization=cls.other_org, name="Ajeno")
        cls.own_category = Category.objects.create(organization=cls.org, name="Propia")
        cls.foreign_category = Category.objects.create(organization=cls.other_org, name="Ajena")

    def test_supplier_list_only_shows_own(self):
        self.login(self.owner)
        response = self.client.get(reverse("supplier_list"))
        self.assertContains(response, "Propio")
        self.assertNotContains(response, "Ajeno")

    def test_category_list_only_shows_own(self):
        self.login(self.owner)
        response = self.client.get(reverse("category_list"))
        self.assertContains(response, "Propia")
        self.assertNotContains(response, "Ajena")

    def test_cannot_edit_or_delete_foreign_supplier(self):
        self.login(self.owner)
        pk = self.foreign_supplier.pk
        self.assertEqual(self.client.get(reverse("supplier_edit", args=[pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("supplier_delete", args=[pk])).status_code, 404)
        self.assertTrue(Supplier.objects.filter(pk=pk).exists())

    def test_cannot_edit_or_delete_foreign_category(self):
        self.login(self.owner)
        pk = self.foreign_category.pk
        self.assertEqual(self.client.get(reverse("category_edit", args=[pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("category_delete", args=[pk])).status_code, 404)
        self.assertTrue(Category.objects.filter(pk=pk).exists())

    def test_create_supplier_assigns_organization(self):
        self.login(self.owner)
        response = self.client.post(reverse("supplier_create"), {"name": "Nuevo"})
        self.assertRedirects(response, reverse("supplier_list"), fetch_redirect_response=False)
        self.assertEqual(Supplier.objects.get(name="Nuevo").organization, self.org)

    def test_create_category_assigns_organization(self):
        self.login(self.owner)
        response = self.client.post(reverse("category_create"), {"name": "Nueva"})
        self.assertRedirects(response, reverse("category_list"), fetch_redirect_response=False)
        self.assertEqual(Category.objects.get(name="Nueva").organization, self.org)

    def test_category_parent_choices_only_own(self):
        self.login(self.owner)
        response = self.client.get(reverse("category_create"))
        self.assertContains(response, "Propia")
        self.assertNotContains(response, "Ajena")


class PermissionsTest(OrgTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.supplier = Supplier.objects.create(organization=cls.org, name="Prov")
        cls.category = Category.objects.create(organization=cls.org, name="Cat")
        cls.location = Location.objects.create(organization=cls.org, name="Central")

    def test_staff_cannot_manage_suppliers(self):
        self.login(self.staff)
        self.assertEqual(self.client.get(reverse("supplier_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("supplier_edit", args=[self.supplier.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("supplier_delete", args=[self.supplier.pk])).status_code, 403)

    def test_staff_cannot_manage_categories(self):
        self.login(self.staff)
        self.assertEqual(self.client.get(reverse("category_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("category_edit", args=[self.category.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("category_delete", args=[self.category.pk])).status_code, 403)

    def test_manager_can_manage_suppliers(self):
        self.login(self.manager)
        self.assertEqual(self.client.get(reverse("supplier_create")).status_code, 200)

    def test_manager_cannot_manage_locations(self):
        self.login(self.manager)
        pk = self.location.pk
        self.assertEqual(self.client.get(reverse("location_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("location_edit", args=[pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("location_delete", args=[pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("location_toggle_active", args=[pk])).status_code, 403)
        self.location.refresh_from_db()
        self.assertTrue(self.location.is_active)

    def test_admin_can_manage_locations(self):
        self.login(self.admin)
        self.assertEqual(self.client.get(reverse("location_create")).status_code, 200)

    def test_staff_cannot_import_csv(self):
        self.login(self.staff)
        self.assertEqual(self.client.get(reverse("import_stock")).status_code, 403)
        self.assertEqual(self.client.post(reverse("import_stock_confirm")).status_code, 403)
        self.assertEqual(self.client.get(reverse("import_stock_template")).status_code, 403)
        self.assertEqual(self.client.get(reverse("import_jobs_list")).status_code, 403)

    def test_manager_can_import_csv(self):
        self.login(self.manager)
        self.assertEqual(self.client.get(reverse("import_stock")).status_code, 200)

    def test_staff_can_create_stock_adjustment(self):
        self.login(self.staff)
        self.assertEqual(self.client.get(reverse("stockmovement_create")).status_code, 200)

    def test_manager_cannot_view_observability(self):
        self.login(self.manager)
        self.assertEqual(self.client.get(reverse("observability_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("observability_slow_requests")).status_code, 403)

    def test_admin_can_view_observability(self):
        self.login(self.admin)
        self.assertEqual(self.client.get(reverse("observability_dashboard")).status_code, 200)

    def test_forbidden_renders_403_template(self):
        self.login(self.staff)
        response = self.client.get(reverse("supplier_create"))
        self.assertEqual(response.status_code, 403)
        self.assertTemplateUsed(response, "403.html")

    def test_dashboard_system_metrics_without_permission(self):
        self.login(self.manager)
        response = self.client.get(reverse("dashboard_system_metrics"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/partials/empty.html")

    def test_metrics_endpoint_only_for_superuser(self):
        self.assertNotEqual(self.client.get("/metrics/").status_code, 200)
        self.login(self.owner)
        self.assertEqual(self.client.get("/metrics/").status_code, 403)
        root = User.objects.create_superuser("root", password="x")
        Membership.objects.create(user=root, organization=self.org, role=Membership.Roles.OWNER)
        self.login(root)
        self.assertEqual(self.client.get("/metrics/").status_code, 200)


class MenuByRoleTest(OrgTestCase):

    def test_members_link_hidden_for_manager(self):
        self.login(self.manager)
        response = self.client.get(reverse("dashboard"))
        self.assertNotContains(response, reverse("members_list"))
        self.assertContains(response, reverse("audit_list"))

    def test_members_link_visible_for_admin(self):
        self.login(self.admin)
        self.assertContains(self.client.get(reverse("dashboard")), reverse("members_list"))

    def test_import_and_observability_hidden_for_staff(self):
        self.login(self.staff)
        response = self.client.get(reverse("dashboard"))
        self.assertNotContains(response, reverse("import_stock"))
        self.assertNotContains(response, reverse("observability_dashboard"))

    def test_location_actions_hidden_for_manager(self):
        location = Location.objects.create(organization=self.org, name="Norte")
        self.login(self.manager)
        response = self.client.get(reverse("location_list"))
        self.assertNotContains(response, reverse("location_create"))
        self.assertNotContains(response, reverse("location_edit", args=[location.pk]))


class NoStateChangeOnGetTest(OrgTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.location = Location.objects.create(organization=cls.org, name="Central")
        cls.product = Product.objects.create(organization=cls.org, name="P", sku="P-1")
        cls.supplier = Supplier.objects.create(organization=cls.org, name="Prov")
        cls.category = Category.objects.create(organization=cls.org, name="Cat")

    def assert_get_rejected(self, url_name, pk):
        response = self.client.get(reverse(url_name, args=[pk]))
        self.assertEqual(response.status_code, 405, url_name)

    def test_deletes_require_post(self):
        self.login(self.owner)
        self.assert_get_rejected("product_delete", self.product.pk)
        self.assert_get_rejected("supplier_delete", self.supplier.pk)
        self.assert_get_rejected("category_delete", self.category.pk)
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())
        self.assertTrue(Supplier.objects.filter(pk=self.supplier.pk).exists())
        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())

    def test_post_deletes(self):
        self.login(self.owner)
        self.client.post(reverse("product_delete", args=[self.product.pk]))
        self.client.post(reverse("supplier_delete", args=[self.supplier.pk]))
        self.client.post(reverse("category_delete", args=[self.category.pk]))
        self.assertFalse(Product.objects.filter(pk=self.product.pk).exists())
        self.assertFalse(Supplier.objects.filter(pk=self.supplier.pk).exists())
        self.assertFalse(Category.objects.filter(pk=self.category.pk).exists())

    def test_location_toggle_requires_post(self):
        self.login(self.owner)
        self.assert_get_rejected("location_toggle_active", self.location.pk)
        self.location.refresh_from_db()
        self.assertTrue(self.location.is_active)

    def test_order_send_and_cancel_require_post(self):
        order = Order.objects.create(organization=self.org, location=self.location)
        self.login(self.owner)
        self.assert_get_rejected("order_send", order.pk)
        self.assert_get_rejected("order_cancel", order.pk)
        order.refresh_from_db()
        self.assertEqual(order.status, "pending")

    def test_transfer_cancel_requires_post(self):
        other = Location.objects.create(organization=self.org, name="Norte")
        transfer = StockTransfer.objects.create(
            organization=self.org, product=self.product,
            origin=self.location, destination=other, quantity=1,
        )
        self.login(self.owner)
        self.assert_get_rejected("transfer_cancel", transfer.pk)
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, "pending")

    def test_member_toggle_requires_post(self):
        membership = Membership.objects.get(user=self.staff, organization=self.org)
        self.login(self.owner)
        self.assert_get_rejected("toggle_member", membership.pk)
        membership.refresh_from_db()
        self.assertTrue(membership.is_active)


class OrganizationMiddlewareTest(OrgTestCase):

    def test_user_without_active_membership_gets_403(self):
        Membership.objects.filter(user=self.staff).update(is_active=False)
        self.login(self.staff)

        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 403)
        self.assertTemplateUsed(response, "403.html")
        self.assertFalse(Organization.objects.filter(slug="default").exists())
        self.assertFalse(Membership.objects.filter(user=self.staff, is_active=True).exists())

    def test_user_without_membership_can_logout(self):
        loner = User.objects.create_user("loner", password="x")
        self.login(loner)
        response = self.client.post(reverse("logout"))
        self.assertEqual(response.status_code, 302)

    def test_session_organization_must_be_active_membership(self):
        self.login(self.owner)
        session = self.client.session
        session["active_organization_id"] = self.other_org.pk
        session.save()

        Supplier.objects.create(organization=self.other_org, name="Secreto")
        response = self.client.get(reverse("supplier_list"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Secreto")
