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

    def test_prod_database_does_not_keep_connections(self):
        env = {"SECRET_KEY": "x" * 50, "DATABASE_URL": "postgres://u:p@db:5432/inv"}
        with mock.patch.dict(os.environ, env):
            prod = importlib.reload(importlib.import_module("sistema_inventario.settings.prod"))
        self.assertEqual(prod.DATABASES["default"]["CONN_MAX_AGE"], 0)
        self.assertEqual(prod.DATABASES["default"]["OPTIONS"]["sslmode"], "require")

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
