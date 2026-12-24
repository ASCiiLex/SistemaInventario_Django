from django.core.management.base import BaseCommand

from demo.services import purge_expired_demos


class Command(BaseCommand):
    help = "Borra las demos caducadas con sus datos y sus usuarios de demo"

    def handle(self, *args, **options):
        deleted = purge_expired_demos()
        self.stdout.write(self.style.SUCCESS(f"Demos caducadas borradas: {deleted}"))
