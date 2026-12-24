from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from demo.services import create_demo

# Páginas del menú y fragmentos que piden la cabecera y el dashboard al cargar
PAGES = [
    "dashboard", "category_list", "supplier_list", "product_list", "stockmovement_list",
    "transfer_list", "location_list", "order_list", "import_stock", "import_jobs_list",
    "audit_list", "members_list", "notifications:notifications_list", "observability_dashboard",
    "orders_counter", "stockitem_counter", "lowstock_counter", "notifications:notifications_counter",
    "notifications:notifications_panel", "dashboard_totals", "dashboard_low_stock",
    "dashboard_notifications_summary", "dashboard_notifications_recent",
    "dashboard_recent_movements", "dashboard_recent_stock_movements", "dashboard_chart",
    "dashboard_system_metrics",
]

PAGE_QUERY_BUDGET = 15


class PageQueryBudgetTest(TestCase):
    """Con la latencia de Railway cada consulta cuesta: ninguna página debe volver a crecer."""

    @classmethod
    def setUpTestData(cls):
        cls.org, cls.owner = create_demo()

    def test_every_page_within_budget(self):
        self.client.force_login(self.owner)
        for name in PAGES:
            with self.subTest(page=name):
                cache.clear()  # el peor caso: sin nada en caché
                with CaptureQueriesContext(connection) as ctx:
                    response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertLessEqual(len(ctx.captured_queries), PAGE_QUERY_BUDGET)


class HeaderCountersTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org, cls.owner = create_demo()

    def test_counters_do_not_announce_changes(self):
        # Solo leen: si avisaran de «stock cambiado», todos los fragmentos que lo escuchan se recargarían
        self.client.force_login(self.owner)
        for name in ("orders_counter", "stockitem_counter", "lowstock_counter", "notifications:notifications_counter"):
            with self.subTest(counter=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("HX-Trigger", response.headers)

    def test_header_counters_load_when_visible_and_keep_listening(self):
        # La cabecera existe en versión de escritorio y móvil: solo se piden los contadores visibles.
        # innerHTML conserva el contenedor con su hx-trigger, para que siga atento a los cambios
        import re

        self.client.force_login(self.owner)
        html = self.client.get(reverse("dashboard")).content.decode()
        counters = [
            reverse(name)
            for name in ("orders_counter", "stockitem_counter", "lowstock_counter", "notifications:notifications_counter")
        ]
        for url in counters:
            found = re.findall(
                rf'hx-get="{re.escape(url)}"\s+hx-trigger="([^"]+)"\s+hx-target="this"\s+hx-swap="([^"]+)"', html
            )
            self.assertEqual(len(found), 2, url)
            for trigger, swap in found:
                self.assertTrue(trigger.startswith("intersect once"), trigger)
                self.assertIn(" from:body", trigger)
                self.assertEqual(swap, "innerHTML", url)
