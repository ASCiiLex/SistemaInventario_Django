from django.urls import reverse

from categories.models import Category
from inventory.models import Location
from products.models import Product
from suppliers.models import Supplier

from .base import OrgTestCase


class UniquePerOrganizationTest(OrgTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Product.objects.create(organization=cls.org, name="Alfa", sku="A-1")
        Supplier.objects.create(organization=cls.org, name="Prov")
        cls.category = Category.objects.create(organization=cls.org, name="Cat")
        Location.objects.create(organization=cls.org, name="Central")

    def setUp(self):
        self.login(self.owner)

    def test_duplicate_sku_shows_form_error(self):
        response = self.client.post(reverse("product_create"), {
            "name": "Otro", "sku": "a-1", "category": self.category.pk, "min_stock": 0, "cost_price": 0, "sale_price": 0,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ya existe")
        self.assertEqual(Product.objects.filter(sku="A-1").count(), 1)

    def test_same_sku_in_other_organization_is_allowed(self):
        Product.objects.create(organization=self.other_org, name="Ajeno", sku="Z-9")
        response = self.client.post(reverse("product_create"), {
            "name": "Mío", "sku": "Z-9", "category": self.category.pk, "min_stock": 0, "cost_price": 0, "sale_price": 0,
        })
        self.assertEqual(response.status_code, 302)

    def test_editing_keeps_own_sku(self):
        product = Product.objects.get(sku="A-1")
        response = self.client.post(reverse("product_edit", args=[product.pk]), {
            "name": "Alfa 2", "sku": "A-1", "category": self.category.pk, "min_stock": 0, "cost_price": 0, "sale_price": 0,
        })
        self.assertEqual(response.status_code, 302)

    def test_duplicate_supplier_category_location(self):
        cases = [
            ("supplier_create", {"name": "Prov"}),
            ("category_create", {"name": "Cat"}),
            ("location_create", {"name": "Central", "is_active": "on"}),
        ]
        for url_name, data in cases:
            response = self.client.post(reverse(url_name), data)
            self.assertEqual(response.status_code, 200, url_name)
            self.assertContains(response, "Ya existe", msg_prefix=url_name)

        self.assertEqual(Supplier.objects.filter(name="Prov").count(), 1)
        self.assertEqual(Category.objects.filter(name="Cat").count(), 1)
        self.assertEqual(Location.objects.filter(name="Central").count(), 1)


class ProductListSortTest(OrgTestCase):

    def test_sort_by_name_and_sku_with_real_names(self):
        Product.objects.create(organization=self.org, name="Tornillo M8", sku="TOR-M8")
        Product.objects.create(organization=self.org, name="Arandela", sku="AR")
        self.login(self.owner)

        for sort in ["name", "sku", "total_stock_db"]:
            for direction in ["asc", "desc"]:
                response = self.client.get(reverse("product_list"), {"sort": sort, "dir": direction})
                self.assertEqual(response.status_code, 200, f"{sort} {direction}")

        names = [p.name for p in self.client.get(reverse("product_list"), {"sort": "name"}).context["products"]]
        self.assertEqual(names, ["Arandela", "Tornillo M8"])
