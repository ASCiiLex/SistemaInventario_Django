from .core import is_admin


def can_view_members(user, organization=None):
    return is_admin(user, organization)


def can_manage_members(user, organization=None):
    # En una demo pública no se invita ni se cambia a nadie: la invitación busca usuarios reales por email
    if organization is not None and organization.is_demo:
        return False
    return is_admin(user, organization)
