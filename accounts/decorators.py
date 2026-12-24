from functools import wraps

from django.core.exceptions import PermissionDenied


def permission_required_custom(permission_func):
    """Comprueba el permiso en la organización activa; si no lo tiene, 403 (403.html)."""

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not permission_func(request.user, getattr(request, "organization", None)):
                raise PermissionDenied
            return view_func(request, *args, **kwargs)

        return _wrapped_view

    return decorator
