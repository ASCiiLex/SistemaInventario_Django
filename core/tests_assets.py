import re
from pathlib import Path

from django.conf import settings
from django.urls import reverse

from inventory.tests_suite.base import OrgTestCase

STATIC_CSS = re.compile(r'<link[^>]+rel="stylesheet"[^>]+href="/static/[^"]+"')
SCRIPT = re.compile(r"<script\b([^>]*)\bsrc=\"([^\"]+)\"([^>]*)>")
TAG = re.compile(r"<(?:script|link)\b[^>]*>")
URL = re.compile(r'(?:src|href)="(https://[^"]+)"')


def own_files(suffix):
    for path in Path(settings.BASE_DIR).glob(f"**/static/**/*{suffix}"):
        if not {"venv", "staticfiles", "admin"} & set(path.parts):
            yield path


class FrontendAssetsTest(OrgTestCase):
    """Lo que pide cada página al cargar: pocos archivos propios, sin cascadas y con el CDN fijado."""

    PAGES = ["dashboard", "product_list", "order_list", "audit_list"]

    def setUp(self):
        self.login(self.owner)

    def html(self, name):
        response = self.client.get(reverse(name))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_at_most_two_own_stylesheets_per_page(self):
        self.client.logout()
        pages = {"login": self.client.get(reverse("login")).content.decode()}
        self.login(self.owner)
        pages.update({name: self.html(name) for name in self.PAGES})
        for name, html in pages.items():
            with self.subTest(page=name):
                self.assertLessEqual(len(STATIC_CSS.findall(html)), 2)

    def test_own_css_has_no_import_chain(self):
        for path in own_files(".css"):
            with self.subTest(css=path.name):
                self.assertNotIn("@import", path.read_text(encoding="utf-8"))

    def test_own_js_is_not_split_in_modules(self):
        # Cada import de un módulo es otra petición que solo empieza al llegar la anterior
        for path in own_files(".js"):
            with self.subTest(js=path.name):
                self.assertIsNone(re.search(r"^\s*import\s", path.read_text(encoding="utf-8"), re.M))

    def test_cdn_is_pinned_and_on_one_domain(self):
        self.assertIn('<link rel="preconnect" href="https://cdn.jsdelivr.net">', self.html("dashboard"))
        for name in self.PAGES:
            tags = [t for t in TAG.findall(self.html(name)) if 'rel="preconnect"' not in t]
            for url in URL.findall(" ".join(tags)):
                with self.subTest(page=name, url=url):
                    self.assertTrue(url.startswith("https://cdn.jsdelivr.net/npm/"))
                    # paquete@versión exacta y archivo concreto: nada de «latest» ni de 3.x.x
                    self.assertRegex(url, r"/npm/[^/@]+@\d+\.\d+\.\d+(-[\w.]+)?/.+")

    def test_scripts_in_head_are_deferred(self):
        for name in self.PAGES:
            head = self.html(name).split("</head>")[0]
            for before, src, after in SCRIPT.findall(head):
                with self.subTest(page=name, src=src):
                    self.assertIn("defer", before + after)

    def test_chart_and_dashboard_js_only_on_dashboard(self):
        self.assertIn("chart.umd.min.js", self.html("dashboard"))
        self.assertIn("dashboard/js/dashboard", self.html("dashboard"))
        for name in self.PAGES[1:]:
            with self.subTest(page=name):
                html = self.html(name)
                self.assertNotIn("chart.js", html)
                self.assertNotIn("dashboard/js/dashboard", html)

    def test_pages_declare_their_icon(self):
        # Sin él, el navegador pide /favicon.ico: con sesión es un 404 y un error en la consola
        self.assertEqual(self.client.get("/favicon.ico").status_code, 404)
        self.client.logout()
        pages = {"login": self.client.get(reverse("login")).content.decode()}
        self.login(self.owner)
        pages.update({name: self.html(name) for name in self.PAGES})
        for name, html in pages.items():
            with self.subTest(page=name):
                self.assertIn('<link rel="icon" href="data:,">', html)
