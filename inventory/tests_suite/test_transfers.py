from inventory.tests_suite.base import BaseTestCase

from products.models import Product
from inventory.models.locations import Location
from inventory.models.stock import StockItem
from inventory.models.transfers import StockTransfer


class TransferTest(BaseTestCase):

    def setUp(self):
        super().setUp()

        self.product = Product.objects.create(
            name="TestProduct",
            organization=self.org
        )

        self.origin = Location.objects.create(
            name="A",
            organization=self.org
        )

        self.dest = Location.objects.create(
            name="B",
            organization=self.org
        )

        StockItem.objects.create(
            organization=self.org,
            product=self.product,
            location=self.origin,
            quantity=20
        )

        self.transfer = StockTransfer.objects.create(
            organization=self.org,
            product=self.product,
            origin=self.origin,
            destination=self.dest,
            quantity=10,
            created_by=self.user
        )

    def test_transfer_moves_stock(self):
        # Confirmar saca el stock del origen; llega al destino al recibir
        self.transfer.confirm(self.user)

        assert StockItem.objects.get(product=self.product, location=self.origin).quantity == 10
        assert not StockItem.objects.filter(product=self.product, location=self.dest).exists()

        self.transfer.receive_partial(self.user, 10)
        self.transfer.refresh_from_db()
        assert self.transfer.status == "completed"

        origin_stock = StockItem.objects.get(
            product=self.product,
            location=self.origin
        )

        dest_stock = StockItem.objects.get(
            product=self.product,
            location=self.dest
        )

        assert origin_stock.quantity == 10
        assert dest_stock.quantity == 10