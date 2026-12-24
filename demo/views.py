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
    # El proxy de la plataforma añade la IP real al final: las anteriores las pone el cliente
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR", "")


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
