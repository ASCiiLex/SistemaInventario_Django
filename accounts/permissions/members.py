from .core import is_admin


def can_manage_members(user, organization=None):
    return is_admin(user, organization)
