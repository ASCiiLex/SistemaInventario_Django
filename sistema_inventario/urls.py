from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.shortcuts import redirect

from django.contrib.auth.views import LoginView, LogoutView

from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST


def metrics_view(request):
    # Métricas internas de Prometheus: solo para superusuarios
    if not request.user.is_superuser:
        raise PermissionDenied
    return HttpResponse(generate_latest(), content_type=CONTENT_TYPE_LATEST)


def health_view(request):
    # Para el healthcheck de la plataforma: sin sesión ni base de datos
    return HttpResponse("ok", content_type="text/plain")


urlpatterns = [
    path('admin/', admin.site.urls),

    path('health/', health_view, name='health'),
    path('demo/', include('demo.urls')),

    # 🔐 AUTH
    path('login/', LoginView.as_view(template_name='auth/login.html'), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),

    # ROOT
    path('', lambda request: redirect('dashboard') if request.user.is_authenticated else redirect('login')),

    path('dashboard/', include('dashboard.urls')),

    path("accounts/", include("accounts.urls")),

    path('inventory/', include('inventory.urls')),
    path('categorias/', include('categories.urls')),
    path('proveedores/', include('suppliers.urls')),
    path('productos/', include('products.urls')),

    path('organization/', include('organizations.urls')),

    path("movimientos/", lambda r: redirect("/stock-movements/")),
    path("stock-movements/", lambda r: redirect("/inventory/stock-movements/")),

    path('notificaciones/', include(('notifications.urls', 'notifications'), namespace='notifications')),

    path('metrics/', metrics_view, name='metrics'),
    path("observability/", include("observability.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)