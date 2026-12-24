import logging
import time

from django.db import OperationalError, connection
from django.http import HttpResponse

logger = logging.getLogger("inventory.domain")


class DatabaseWakeMiddleware:
    """
    Abre la conexión antes que nada y la reintenta unos segundos si falla.
    En el plan gratuito la base de datos se duerme sin tráfico y tarda en aceptar la primera conexión.
    """

    DELAYS = (0.5, 1, 2, 3, 4)  # segundos entre intentos: unos 10 en total
    EXEMPT_PREFIXES = ("/health/", "/static/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith(self.EXEMPT_PREFIXES) and not self._connect():
            response = HttpResponse(
                "La base de datos se está despertando. Vuelve a cargar la página en unos segundos.",
                status=503,
                content_type="text/plain; charset=utf-8",
            )
            response["Retry-After"] = "5"
            return response
        return self.get_response(request)

    def _connect(self):
        for delay in (*self.DELAYS, None):
            try:
                connection.ensure_connection()
                return True
            except OperationalError:
                connection.close()
                if delay is None:
                    logger.error("db.wake.failed")
                    return False
                logger.warning("db.wake.retry", extra={"delay": delay})
                time.sleep(delay)
