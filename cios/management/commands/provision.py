from getpass import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from cios.models import AuditEvent, Space


class Command(BaseCommand):
    help = "Create a local account and one private space. Prompts for a password."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, username, **options):
        password = getpass("Password: ")
        if password != getpass("Repeat password: "):
            raise CommandError("Passwords differ")
        user = get_user_model()(username=username)
        try:
            user.full_clean(exclude=["password"])
            validate_password(password, user)
            user.set_password(password)
            with transaction.atomic():
                user.save(force_insert=True)
                space = Space.objects.create(owner=user)
                AuditEvent.objects.create(action="account.provision", space_ref=space.pk, status=201)
        except (ValidationError, IntegrityError) as exc:
            raise CommandError("Account not created: " + str(exc)) from exc
        self.stdout.write(str(space.pk))
