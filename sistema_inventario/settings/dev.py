from pathlib import Path

from dotenv import load_dotenv

# .env solo en local y antes de leer base, que toma de ahí las DB_*
load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from .base import *  # noqa: E402,F401,F403

SECRET_KEY = "django-insecure-dev-key"

DEBUG = True

ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]

# Copias nuevas, sin tocar los diccionarios de base
# Sin manifiesto: en local y en tests no hace falta collectstatic
STORAGES = {
    **STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

DATABASES = {"default": {**DATABASES["default"], "CONN_MAX_AGE": 0}}

CACHE_TTL = {"charts": 1}

# ============================
# OBSERVABILIDAD OFF EN DEV
# ============================

OBSERVABILITY_ENABLED = False
OBSERVABILITY_TRACE_ENABLED = False
OBSERVABILITY_METRICS_ENABLED = False

# ============================
# LOGGING
# ============================

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
    },
    "loggers": {
        "inventory.domain": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "inventory.metrics": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}

X_FRAME_OPTIONS = "SAMEORIGIN"
