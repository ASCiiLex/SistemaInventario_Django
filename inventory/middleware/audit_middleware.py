from .audit_user import set_current_user


class AuditUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        set_current_user(getattr(request, "user", None))
        try:
            return self.get_response(request)
        finally:
            # El hilo se reutiliza: sin limpiar, el siguiente trabajo heredaría este usuario
            set_current_user(None)
