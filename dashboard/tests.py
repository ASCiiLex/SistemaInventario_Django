from django.db import connection
from django.test.utils import CaptureQueriesContext

from dashboard.services.dashboard_metrics import get_dashboard_metrics
from inventory.models import Location, StockMovement
from inventory.tests_suite.base import OrgTestCase
from products.models import Product


class ProductRiskCountTest(OrgTestCase):
    """En riesgo: alguna existencia bajo mínimo y el total del producto no supera su mínimo total."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.central = Location.objects.create(organization=cls.org, name="Central")
        cls.norte = Location.objects.create(organization=cls.org, name="Norte")

    def stock(self, sku, central, norte, min_stock=10):
        product = Product.objects.create(organization=self.org, name=sku, sku=sku, min_stock=min_stock)
        for location, qty in ((self.central, central), (self.norte, norte)):
            StockMovement(
                organization=self.org, product=product, movement_type="IN",
                destination=location, quantity=qty,
            ).save()
        return product

    def test_counts_only_products_in_risk(self):
        self.stock("RIESGO", 5, 12)       # bajo mínimo en Central, total 17 <= 20
        self.stock("LOCAL", 5, 50)        # bajo mínimo en Central, pero total 55 > 20
        self.stock("BIEN", 30, 30)
        Product.objects.create(organization=self.org, name="Sin stock", sku="VACIO", min_stock=10)

        self.assertEqual(get_dashboard_metrics(self.org)["product_risk_count"], 1)

    def test_queries_do_not_grow_with_products(self):
        for i in range(6):
            self.stock(f"P{i}", 5, 5)
        with CaptureQueriesContext(connection) as ctx:
            metrics = get_dashboard_metrics(self.org)
        self.assertEqual(metrics["product_risk_count"], 6)
        self.assertLessEqual(len(ctx.captured_queries), 4)
