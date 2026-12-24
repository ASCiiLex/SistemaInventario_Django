from organizations.models import Membership


def get_membership(user, organization):
    """Membresía activa del usuario en esa organización (sin organización, ninguna)."""
    if not user or not user.is_authenticated or not organization:
        return None

    # La que ya resolvió OrganizationMiddleware en esta petición: evita una consulta por permiso
    active = getattr(user, "active_membership", None)
    if active is not None and active.organization_id == organization.id:
        return active

    return (
        user.memberships
        .filter(organization=organization, is_active=True)
        .first()
    )


def has_role(user, roles, organization=None):
    membership = get_membership(user, organization)
    if not membership:
        return False
    return membership.role in roles


def is_owner(user, organization=None):
    return has_role(user, [Membership.Roles.OWNER], organization)


def is_admin(user, organization=None):
    return has_role(user, [Membership.Roles.OWNER, Membership.Roles.ADMIN], organization)


def is_manager(user, organization=None):
    return has_role(
        user,
        [
            Membership.Roles.OWNER,
            Membership.Roles.ADMIN,
            Membership.Roles.MANAGER
        ],
        organization
    )


def is_staff(user, organization=None):
    return has_role(
        user,
        [
            Membership.Roles.OWNER,
            Membership.Roles.ADMIN,
            Membership.Roles.MANAGER,
            Membership.Roles.STAFF
        ],
        organization
    )