from django.urls import reverse

from inventory.models import Location, Order, OrderItem, StockMovement, StockTransfer
from products.models import Product

from .base import OrgTestCase


class ProductDeleteWithHistoryTest(OrgTestCase):
    """Un producto con historial no se borra: se perdería su rastro y podría atascar pedidos."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.central = Location.objects.create(organization=cls.org, name="Central")
        cls.norte = Location.objects.create(organization=cls.org, name="Norte")

    def setUp(self):
        self.product = Product.objects.create(organization=self.org, name="Tornillo", sku="T-1")
        self.login(self.owner)

    def delete(self):
        return self.client.post(reverse("product_delete", args=[self.product.pk]), follow=True)

    def assert_kept(self, response):
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())
        self.assertContains(response, "No se puede eliminar «Tornillo»")

    def test_without_history_is_deleted(self):
        self.delete()
        self.assertFalse(Product.objects.filter(pk=self.product.pk).exists())

    def test_with_movements_is_kept(self):
        StockMovement(
            organization=self.org, product=self.product, movement_type="IN",
            destination=self.central, quantity=5,
        ).save()
        self.assert_kept(self.delete())

    def test_in_order_is_kept(self):
        order = Order.objects.create(organization=self.org, location=self.central)
        OrderItem.objects.create(order=order, product=self.product, quantity=3, cost_price=1)
        self.assert_kept(self.delete())

    def test_in_transfer_is_kept(self):
        StockTransfer.objects.create(
            organization=self.org, product=self.product,
            origin=self.central, destination=self.norte, quantity=1,
        )
        self.assert_kept(self.delete())
