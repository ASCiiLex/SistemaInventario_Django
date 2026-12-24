from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from inventory.models import ImportJob, Location, StockItem, StockMovement
from products.models import Product

from .base import OrgTestCase


HEADER = "sku,name,location,stock_min,stock_current\n"


class CSVImportTest(OrgTestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.location = Location.objects.create(organization=cls.org, name="Central")

    def setUp(self):
        self.login(self.manager)

    def upload(self, content, name="stock.csv", encoding="utf-8"):
        file = SimpleUploadedFile(name, content.encode(encoding), content_type="text/csv")
        return self.client.post(reverse("import_stock"), {"csv_file": file})

    def confirm(self, job=None):
        job = job or ImportJob.objects.latest("id")
        return self.client.post(reverse("import_stock_confirm"), {"job_id": job.pk})

    def import_csv(self, content):
        response = self.upload(content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["error_count"], 0, response.context["errors"])
        return self.confirm()

    def stock(self, sku="A-1"):
        return StockItem.objects.get(product__sku=sku, location=self.location).quantity

    def test_reimport_after_sales_restores_target(self):
        self.import_csv(HEADER + "A-1,Alfa,Central,5,100\n")
        self.assertEqual(self.stock(), 100)

        StockMovement(
            organization=self.org, product=Product.objects.get(sku="A-1"),
            movement_type="OUT", origin=self.location, quantity=60,
        ).save()
        self.assertEqual(self.stock(), 40)

        response = self.import_csv(HEADER + "A-1,Alfa,Central,5,100\n")

        self.assertEqual(self.stock(), 100)
        self.assertEqual(response.context["summary"]["adjusted"], 1)

    def test_confirm_twice_executes_once(self):
        self.upload(HEADER + "A-1,Alfa,Central,5,10\n")
        job = ImportJob.objects.latest("id")
        self.confirm(job)
        self.confirm(job)

        self.assertEqual(self.stock(), 10)
        self.assertEqual(StockMovement.objects.filter(product__sku="A-1").count(), 1)
        job.refresh_from_db()
        self.assertEqual(job.status, "completed")

    def test_confirm_requires_post(self):
        self.upload(HEADER + "A-1,Alfa,Central,5,10\n")
        self.assertEqual(self.client.get(reverse("import_stock_confirm")).status_code, 405)

    def test_preview_validates_lengths_and_stock_min(self):
        content = HEADER + (
            f"{'S' * 51},Largo,Central,1,1\n"
            f"B-2,{'N' * 151},Central,1,1\n"
            "C-3,Gamma,Central,uno,1\n"
            "D-4,Delta,Central,1,1\n"
        )
        response = self.upload(content)

        errors = {e["row"]: " ".join(e["errors"]) for e in response.context["errors"]}
        self.assertIn("SKU", errors[2])
        self.assertIn("nombre", errors[3])
        self.assertIn("stock_min", errors[4])
        self.assertNotIn(5, errors)
        self.assertEqual(response.context["valid_count"], 1)

    def test_preview_with_errors_cannot_be_confirmed(self):
        self.upload(HEADER + "A-1,Alfa,Central,x,1\n")
        self.confirm()
        self.assertFalse(Product.objects.filter(sku="A-1").exists())

    def test_missing_stock_min_keeps_existing_minimum(self):
        Product.objects.create(organization=self.org, name="Alfa", sku="A-1", min_stock=7)
        self.import_csv("sku,name,location,stock_current\nA-1,Alfa,Central,3\n")
        self.assertEqual(Product.objects.get(sku="A-1").min_stock, 7)

    def test_empty_stock_min_keeps_existing_minimum(self):
        Product.objects.create(organization=self.org, name="Alfa", sku="A-1", min_stock=7)
        self.import_csv(HEADER + "A-1,Alfa,Central,,3\n")
        self.assertEqual(Product.objects.get(sku="A-1").min_stock, 7)

    def test_sku_is_uppercased(self):
        self.import_csv(HEADER + " a-1 ,Alfa,Central,1,2\n")
        self.assertTrue(Product.objects.filter(organization=self.org, sku="A-1").exists())

    def test_duplicate_rows_after_normalizing_sku(self):
        response = self.upload(HEADER + "a-1,Alfa,Central,1,2\nA-1,Alfa,Central,1,3\n")
        self.assertEqual(response.context["errors"][0]["row"], 3)

    def test_semicolon_and_cp1252(self):
        content = "sku;name;location;stock_min;stock_current\nA-1;Café añejo;Central;1;4\n"
        file = SimpleUploadedFile("excel.csv", content.encode("cp1252"), content_type="text/csv")
        response = self.client.post(reverse("import_stock"), {"csv_file": file})
        self.assertEqual(response.context["error_count"], 0)
        self.confirm()
        self.assertEqual(Product.objects.get(sku="A-1").name, "Café añejo")
        self.assertEqual(self.stock(), 4)

    def test_row_limit(self):
        rows = "".join(f"S-{i},N{i},Central,0,1\n" for i in range(2001))
        response = self.upload(HEADER + rows)
        self.assertRedirects(response, reverse("import_stock"), fetch_redirect_response=False)
        self.assertFalse(ImportJob.objects.exists())

    def test_location_deleted_before_confirm_cancels_everything(self):
        other = Location.objects.create(organization=self.org, name="Norte")
        self.upload(HEADER + "A-1,Alfa,Central,1,2\nB-2,Beta,Norte,1,3\n")
        other.delete()

        response = self.confirm()

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Product.objects.filter(sku__in=["A-1", "B-2"]).exists())
        self.assertEqual(ImportJob.objects.latest("id").status, "failed")

    def test_missing_headers_shows_error(self):
        response = self.upload("sku,name\nA-1,Alfa\n")
        self.assertRedirects(response, reverse("import_stock"), fetch_redirect_response=False)

    def messages(self, response):
        return [str(m) for m in get_messages(response.wsgi_request)]

    def test_nul_character_is_rejected(self):
        response = self.upload(HEADER + "A-1,Al\x00fa,Central,1,5\n")
        self.assertRedirects(response, reverse("import_stock"), fetch_redirect_response=False)
        self.assertIn("El archivo contiene caracteres nulos (NUL): no es un CSV de texto.", self.messages(response))
        self.assertFalse(ImportJob.objects.exists())

    def test_field_over_csv_limit_is_rejected(self):
        response = self.upload(HEADER + "A-1," + "x" * 131073 + ",Central,1,5\n")
        self.assertRedirects(response, reverse("import_stock"), fetch_redirect_response=False)
        self.assertTrue(any(m.startswith("El archivo no es un CSV válido") for m in self.messages(response)))
        self.assertFalse(ImportJob.objects.exists())

    def test_confirm_with_non_numeric_job_id(self):
        response = self.client.post(reverse("import_stock_confirm"), {"job_id": "abc"})
        self.assertRedirects(response, reverse("import_stock"), fetch_redirect_response=False)
        self.assertIn("Importación no encontrada.", self.messages(response))

    def test_confirm_without_job_id(self):
        response = self.client.post(reverse("import_stock_confirm"))
        self.assertRedirects(response, reverse("import_stock"), fetch_redirect_response=False)
        self.assertIn("Importación no encontrada.", self.messages(response))
