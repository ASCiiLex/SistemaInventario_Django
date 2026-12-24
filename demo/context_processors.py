from django.conf import settings


def demo(request):
    return {"demo_enabled": settings.DEMO_ENABLED}
