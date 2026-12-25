import importlib
import logging.config
import os
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase


class SettingsTest(SimpleTestCase):

    def test_dev_logging_is_valid(self):
        dev = importlib.import_module("sistema_inventario.settings.dev")
        logging.config.dictConfig(dev.LOGGING)

    def test_prod_requires_secret_key(self):
        env = {k: v for k, v in os.environ.items() if k != "SECRET_KEY"}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ImproperlyConfigured):
                importlib.reload(importlib.import_module("sistema_inventario.settings.prod"))

    def test_prod_secure_cookies(self):
        with mock.patch.dict(os.environ, {"SECRET_KEY": "x" * 50}):
            prod = importlib.reload(importlib.import_module("sistema_inventario.settings.prod"))
        self.assertTrue(prod.SESSION_COOKIE_SECURE)
        self.assertTrue(prod.CSRF_COOKIE_SECURE)
        self.assertEqual(prod.SECURE_PROXY_SSL_HEADER, ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertIn("whitenoise", prod.STORAGES["staticfiles"]["BACKEND"])

    def test_prod_hsts(self):
        with mock.patch.dict(os.environ, {"SECRET_KEY": "x" * 50}):
            prod = importlib.reload(importlib.import_module("sistema_inventario.settings.prod"))
        self.assertEqual(prod.SECURE_HSTS_SECONDS, 30 * 24 * 3600)
        self.assertFalse(prod.SECURE_HSTS_INCLUDE_SUBDOMAINS)
        self.assertFalse(prod.SECURE_HSTS_PRELOAD)
        # Railway redirige en su proxy; en Django rompería el healthcheck por HTTP interno
        self.assertFalse(prod.SECURE_SSL_REDIRECT)
        self.assertIn("security.W008", prod.SILENCED_SYSTEM_CHECKS)

        with mock.patch.dict(os.environ, {"SECRET_KEY": "x" * 50, "SECURE_HSTS_SECONDS": "60"}):
            prod = importlib.reload(importlib.import_module("sistema_inventario.settings.prod"))
        self.assertEqual(prod.SECURE_HSTS_SECONDS, 60)

    def test_es_modules_are_loaded_as_modules(self):
        # Un archivo con import/export cargado como script clásico da un error de consola en cada página
        tag = re.compile(r"<script(?P<attrs>[^>]*)src=\"{%\s*static\s+'(?P<path>[^']+\.js)'\s*%}\"(?P<rest>[^>]*)>")
        module_syntax = re.compile(r"^\s*(import|export)\s", re.M)
        wrong = []
        for template in Path(settings.BASE_DIR).glob("**/templates/**/*.html"):
            if "venv" in template.parts:
                continue
            for m in tag.finditer(template.read_text(encoding="utf-8")):
                source = Path(finders.find(m["path"])).read_text(encoding="utf-8")
                if module_syntax.search(source) and 'type="module"' not in m["attrs"] + m["rest"]:
                    wrong.append(f"{template.relative_to(settings.BASE_DIR)}: {m['path']}")
        self.assertEqual(wrong, [])

    def prod_database(self, **extra):
        env = {"SECRET_KEY": "x" * 50, "DATABASE_URL": "postgres://u:p@db:5432/inv", **extra}
        with mock.patch.dict(os.environ, env):
            prod = importlib.reload(importlib.import_module("sistema_inventario.settings.prod"))
        return prod.DATABASES["default"]

    def test_prod_database_reuses_connections_for_a_minute(self):
        db = self.prod_database()
        self.assertEqual(db["CONN_MAX_AGE"], 60)
        self.assertTrue(db["CONN_HEALTH_CHECKS"])
        # PostgreSQL cierra las sesiones inactivas: sin tráfico no queda ninguna abierta y la base de datos se duerme
        self.assertEqual(db["OPTIONS"]["options"], "-c idle_session_timeout=60000")
        self.assertTrue(db["DISABLE_SERVER_SIDE_CURSORS"])
        self.assertEqual(db["OPTIONS"]["sslmode"], "require")

    def test_prod_database_without_tls_keeps_the_idle_timeout(self):
        db = self.prod_database(DATABASE_SSL_REQUIRE="False")
        self.assertEqual(db["OPTIONS"], {"options": "-c idle_session_timeout=60000"})

    def test_prod_database_without_persistent_connections(self):
        db = self.prod_database(DATABASE_CONN_MAX_AGE="0")
        self.assertEqual(db["CONN_MAX_AGE"], 0)
        self.assertNotIn("options", db["OPTIONS"])

    def test_every_static_reference_exists(self):
        # Con el manifiesto de WhiteNoise, un {% static %} roto es un 500 en producción
        pattern = re.compile(r"{%\s*static\s+['\"]([^'\"]+)['\"]")
        missing = []
        for template in Path(settings.BASE_DIR).glob("**/templates/**/*.html"):
            if "venv" in template.parts:
                continue
            for path in pattern.findall(template.read_text(encoding="utf-8")):
                if not finders.find(path):
                    missing.append(f"{template.relative_to(settings.BASE_DIR)}: {path}")
        self.assertEqual(missing, [])
