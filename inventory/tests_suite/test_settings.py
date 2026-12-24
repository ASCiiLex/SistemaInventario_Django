import importlib
import logging.config
import os
from unittest import mock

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
