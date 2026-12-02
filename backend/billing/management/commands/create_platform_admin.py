import getpass

from django.core.management.base import BaseCommand, CommandError

from accounts.models import User


class Command(BaseCommand):
    help = "Create a Ciron platform administrator (signs in with an empty shop address)."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--email", default="")
        parser.add_argument("--password", default=None, help="Omit to be prompted")

    def handle(self, username, email, password, **opts):
        if User.objects.filter(business__isnull=True, username__iexact=username).exists():
            raise CommandError("A platform user with that username already exists.")
        password = password or getpass.getpass("Password: ")
        if len(password) < 10:
            raise CommandError("Use at least 10 characters for a platform admin password.")
        User.objects.create_user(username=username, password=password, email=email, business=None, role="super_admin",
                                 full_name="Platform admin", is_staff=True, is_superuser=True)
        self.stdout.write(self.style.SUCCESS(f"Platform admin '{username}' created. Sign in with an empty shop address."))
