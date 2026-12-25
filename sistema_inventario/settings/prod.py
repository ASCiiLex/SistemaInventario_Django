import os

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403

# ============================
# CORE
# ============================

SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    raise ImproperlyConfigured("Falta la variable de entorno SECRET_KEY.")

DEBUG = os.getenv("DEBUG", "False").lower() == "true"

# ============================
# DATABASE
# ============================

DATABASE_URL = os.getenv("DATABASE_URL") or os.getenv("DATABASE_PUBLIC_URL")

# Abrir una conexión cuesta unas 5 idas y vueltas (más el TLS): se reutiliza un minuto.
# Django solo cierra las caducadas al empezar o acabar una petición; sin tráfico seguirían abiertas
# y la base de datos no se dormiría. Por eso PostgreSQL (14 o posterior) corta él mismo las sesiones
# inactivas y Django comprueba la conexión antes de reutilizarla. Con 0, una conexión por petición.
DATABASE_CONN_MAX_AGE = int(os.getenv("DATABASE_CONN_MAX_AGE", "60"))

if DATABASE_URL:
    DATABASES = {
        "default": dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=DATABASE_CONN_MAX_AGE,
            conn_health_checks=True,
            ssl_require=os.getenv("DATABASE_SSL_REQUIRE", "True").lower() == "true",
            disable_server_side_cursors=True,
        )
    }
    if DATABASE_CONN_MAX_AGE:
        DATABASES["default"].setdefault("OPTIONS", {})["options"] = (
            f"-c idle_session_timeout={DATABASE_CONN_MAX_AGE * 1000}"
        )

# ============================
# REDIS (cache y channels)
# ============================

REDIS_URL = os.getenv("REDIS_PUBLIC_URL") or os.getenv("REDIS_URL")

if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": REDIS_URL,
            "OPTIONS": {
                "CLIENT_CLASS": "django_redis.client.DefaultClient",
                "SOCKET_CONNECT_TIMEOUT": 2,
                "SOCKET_TIMEOUT": 2,
            },
        }
    }

    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [REDIS_URL]},
        },
    }

# ============================
# HOSTS
# ============================

DEFAULT_HOSTS = [
    "127.0.0.1",
    "localhost",
    ".railway.app",
    "sistemainventario.up.railway.app",
]

env_hosts = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()]
ALLOWED_HOSTS = list(dict.fromkeys(DEFAULT_HOSTS + env_hosts))

CSRF_TRUSTED_ORIGINS = [
    f"https://{host.lstrip('.')}"
    for host in ALLOWED_HOSTS
    if host not in ["127.0.0.1", "localhost"]
]

# ============================
# SECURITY
# ============================

# El TLS termina en el proxy de Railway, que avisa con X-Forwarded-Proto
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# HSTS solo para este host: up.railway.app no es nuestro, sin subdominios ni preload
SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", str(30 * 24 * 3600)))
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

# Railway ya redirige HTTP a HTTPS; en Django rompería el healthcheck, que entra por HTTP interno
SECURE_SSL_REDIRECT = False

# W005 y W021 avisan de los subdominios y el preload, descartados a propósito arriba
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W008", "security.W021"]

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# ============================
# LOGGING
# ============================

from .logging import LOGGING  # noqa: E402,F401
