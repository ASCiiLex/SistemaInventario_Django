import ipaddress

from django.conf import settings
from django.contrib.auth import login
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from core.security.rate_limit import RateLimiter
from organizations.middleware import OrganizationMiddleware

from .services import create_demo

demo_limiter = RateLimiter("demo", limit=5, window=3600)


def client_ip(request):
    """
    IP del visitante para los límites de la demo.
    Railway pone la del cliente en X-Real-IP; si falta, la última de X-Forwarded-For
    (las anteriores las puede poner el cliente) y, al final, REMOTE_ADDR. Solo vale una IP válida.
    """
    meta = request.META
    candidates = (
        meta.get("HTTP_X_REAL_IP", ""),
        meta.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1],
        meta.get("REMOTE_ADDR", ""),
    )
    for value in candidates:
        try:
            return str(ipaddress.ip_address(value.strip()))
        except ValueError:
            continue
    return ""


@require_POST
def demo_start(request):
    if not settings.DEMO_ENABLED:
        raise Http404

    org = getattr(request, "organization", None)
    if org is not None and org.is_demo:
        return redirect("dashboard")

    if not demo_limiter.is_allowed(client_ip(request)):
        return render(
            request,
            "auth/login.html",
            {"demo_error": "Se han creado demasiadas demos desde tu conexión. Prueba dentro de una hora."},
            status=429,
        )

    org, owner = create_demo()

    login(request, owner, backend="django.contrib.auth.backends.ModelBackend")
    request.session[OrganizationMiddleware.SESSION_KEY] = org.pk
    # La sesión no sobrevive a la demo
    request.session.set_expiry(org.demo_expires_at)

    return redirect("dashboard")
