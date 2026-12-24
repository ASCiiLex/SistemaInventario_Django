"""Ciclo de vida de las demos públicas: una organización temporal por visita."""
import secrets
from datetime import timedelta

from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from organizations.models import Membership, Organization

from .sample_data import populate

DEMO_TTL = timedelta(hours=24)
MAX_ACTIVE_DEMOS = 50
# Borrar una demo son unas 70 consultas: cada visita limpia solo la caducada más antigua y el resto
# cae en las visitas siguientes (o con purge_demos), para que nadie espere por un día de demos caducadas.
PURGE_PER_DEMO = 1
DEMO_USER_PREFIX = "demo-"
DEMO_ORG_NAME = "Ferretería Demo"


def create_demo():
    """Limpia una caducada, respeta el tope de activas y crea una demo con datos. Devuelve (org, propietario)."""
    purge_expired_demos(limit=PURGE_PER_DEMO)
    _make_room()

    token = secrets.token_hex(4)
    with transaction.atomic():
        owner = _demo_user(token, "", "Visitante", "Demo")
        manager = _demo_user(token, "-marta", "Marta", "Ibáñez")
        staff = _demo_user(token, "-jorge", "Jorge", "Salas")

        org = Organization.objects.create(
            name=DEMO_ORG_NAME,
            slug=f"demo-{token}",
            owner=owner,
            demo_expires_at=timezone.now() + DEMO_TTL,
        )
        Membership.objects.bulk_create([
            Membership(user=owner, organization=org, role=Membership.Roles.OWNER),
            Membership(user=manager, organization=org, role=Membership.Roles.MANAGER),
            Membership(user=staff, organization=org, role=Membership.Roles.STAFF),
        ])

        populate(org, owner, manager, staff)

    return org, owner


def _demo_user(token, suffix, first_name, last_name):
    user = User(
        username=f"{DEMO_USER_PREFIX}{token}{suffix}",
        first_name=first_name,
        last_name=last_name,
        email=f"{first_name.lower()}.{token}@demo.example.com",
    )
    # Nadie puede entrar con contraseña: solo el botón de la demo abre la sesión
    user.set_unusable_password()
    user.save()
    return user


def delete_demos(organizations):
    """
    Borra esas organizaciones de demo con todos sus datos y sus usuarios de demo.
    Un usuario solo se borra si es de demo y no pertenece a ninguna otra organización.
    """
    deleted = 0
    for org in Organization.objects.filter(pk__in=[o.pk for o in organizations], demo_expires_at__isnull=False):
        with transaction.atomic():
            user_ids = list(
                User.objects
                .filter(
                    memberships__organization=org,
                    username__startswith=DEMO_USER_PREFIX,
                    password__startswith=UNUSABLE_PASSWORD_PREFIX,
                    is_staff=False,
                    is_superuser=False,
                )
                .exclude(memberships__organization__in=Organization.objects.exclude(pk=org.pk))
                .values_list("pk", flat=True)
            )
            org.delete()
            User.objects.filter(pk__in=user_ids).delete()
        deleted += 1
    return deleted


def purge_expired_demos(now=None, limit=None):
    """Borra las demos caducadas, las más antiguas primero; con limit, como mucho esas."""
    expired = Organization.objects.filter(demo_expires_at__lte=now or timezone.now()).order_by("demo_expires_at", "pk")
    return delete_demos(list(expired[:limit] if limit else expired))


def _make_room():
    """Con el tope alcanzado, borra las demos activas más antiguas para dejar sitio a una."""
    active = Organization.objects.filter(demo_expires_at__gt=timezone.now()).order_by("created_at", "pk")
    excess = active.count() - MAX_ACTIVE_DEMOS + 1
    if excess > 0:
        delete_demos(list(active[:excess]))
