from django.shortcuts import render

from .models import Membership


class OrganizationMiddleware:
    """
    Fija request.organization y request.membership a partir de la membresía activa.
    Un usuario autenticado sin ninguna membresía activa recibe un 403, salvo en las rutas exentas.
    """

    SESSION_KEY = "active_organization_id"

    # Rutas que no dependen de una organización (salir, admin y estáticos)
    EXEMPT_PREFIXES = ("/login/", "/logout/", "/admin/", "/static/", "/media/", "/metrics/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.organization = None
        request.membership = None

        user = getattr(request, "user", None)

        if not user or not user.is_authenticated:
            return self.get_response(request)

        memberships = (
            Membership.objects
            .select_related("organization")
            .filter(user=user, is_active=True)
            .order_by("id")
        )

        membership = None
        org_id = request.session.get(self.SESSION_KEY)
        if org_id:
            membership = memberships.filter(organization_id=org_id).first()
        if not membership:
            membership = memberships.first()

        if not membership:
            if request.path.startswith(self.EXEMPT_PREFIXES):
                return self.get_response(request)
            return render(
                request,
                "403.html",
                {"message": "Tu usuario no tiene acceso activo a ninguna organización. "
                            "Pide a un administrador que te dé acceso."},
                status=403,
            )

        if org_id != membership.organization_id:
            request.session[self.SESSION_KEY] = membership.organization_id

        request.organization = membership.organization
        request.membership = membership
        # request.user vive solo esta petición: los permisos la reutilizan sin cachearla entre peticiones
        user.active_membership = membership

        return self.get_response(request)
