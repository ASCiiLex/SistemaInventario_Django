from django.urls import reverse

from .base import OrgTestCase

# Páginas del menú y el código esperado para owner, manager y staff
MENU = [
    ("dashboard", 200, 200, 200),
    ("category_list", 200, 200, 200),
    ("supplier_list", 200, 200, 200),
    ("product_list", 200, 200, 200),
    ("stockmovement_list", 200, 200, 200),
    ("transfer_list", 200, 200, 200),
    ("location_list", 200, 200, 200),
    ("order_list", 200, 200, 200),
    ("import_stock", 200, 200, 403),
    ("import_jobs_list", 200, 200, 403),
    ("audit_list", 200, 200, 403),
    ("members_list", 200, 403, 403),
    ("observability_dashboard", 200, 403, 403),
    ("notifications:notifications_list", 200, 200, 200),
    ("notification_preferences", 200, 200, 200),
]

# Fragmentos HTMX que carga el menú y el dashboard
PARTIALS = [
    "orders_counter",
    "stockitem_counter",
    "lowstock_counter",
    "notifications:notifications_counter",
    "notifications:notifications_panel",
    "dashboard_totals",
    "dashboard_low_stock",
    "dashboard_system_metrics",
    "dashboard_recent_movements",
    "dashboard_recent_stock_movements",
    "dashboard_chart",
]


class NavigationTest(OrgTestCase):

    def test_menu_pages_by_role(self):
        for index, user in enumerate([self.owner, self.manager, self.staff], start=1):
            self.login(user)
            for row in MENU:
                url_name, expected = row[0], row[index]
                with self.subTest(user=user.username, page=url_name):
                    self.assertEqual(self.client.get(reverse(url_name)).status_code, expected)

    def test_partials_respond(self):
        for user in [self.owner, self.staff]:
            self.login(user)
            for url_name in PARTIALS:
                with self.subTest(user=user.username, partial=url_name):
                    response = self.client.get(reverse(url_name), HTTP_HX_REQUEST="true")
                    self.assertEqual(response.status_code, 200)

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(reverse("product_list"))
        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)

    def test_unknown_page_returns_404(self):
        self.login(self.owner)
        response = self.client.get("/no-existe/")
        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, "404.html")
