import secrets

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from demo.sample_data import populate
from organizations.models import Membership, Organization

LOCAL_SLUG = "local"


class Command(BaseCommand):
    help = "Datos de ejemplo para desarrollo local: superusuario y una organización con datos ficticios"

    def add_arguments(self, parser):
        parser.add_argument("--username", default="admin", help="Superusuario propietario (por defecto, admin)")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed solo se ejecuta en local (DEBUG=True).")

        if Organization.objects.filter(slug=LOCAL_SLUG).exists():
            self.stdout.write("La organización local ya existe: no se toca.")
            return

        with transaction.atomic():
            owner, password = self._superuser(options["username"])
            manager = self._member("marta", "Marta", "Ibáñez")
            staff = self._member("jorge", "Jorge", "Salas")

            org = Organization.objects.create(name="Ferretería Local", slug=LOCAL_SLUG, owner=owner)
            Membership.objects.create(user=owner, organization=org, role=Membership.Roles.OWNER)
            Membership.objects.create(user=manager, organization=org, role=Membership.Roles.MANAGER)
            Membership.objects.create(user=staff, organization=org, role=Membership.Roles.STAFF)

            populate(org, owner, manager, staff)

        if password:
            self.stdout.write(f"Superusuario {owner.username} creado con contraseña: {password}")
        self.stdout.write(self.style.SUCCESS(f"Organización «{org.name}» lista con datos de ejemplo."))

    def _superuser(self, username):
        user = User.objects.filter(username=username).first()
        if user:
            return user, None
        # Aleatoria y mostrada una vez: no hay contraseñas fijas en el repositorio
        password = secrets.token_urlsafe(16)
        return User.objects.create_superuser(username, password=password), password

    def _member(self, username, first_name, last_name):
        user, created = User.objects.get_or_create(
            username=username, defaults={"first_name": first_name, "last_name": last_name}
        )
        if created:
            user.set_unusable_password()
            user.save(update_fields=["password"])
        return user
