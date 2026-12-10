from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from cios.models import AuditEvent, LibraryEntry


class Command(BaseCommand):
    help = "Remove expired memory references and references to permanently ended read grants."

    @transaction.atomic
    def handle(self, *args, **options):
        now = timezone.now()
        ended = (Q(expires_at__lte=now) | Q(grant__expires_at__lte=now) |
                 Q(grant__revoked_at__isnull=False) | Q(grant__issuer__ended_at__isnull=False) |
                 Q(grant__recipient__ended_at__isnull=False))
        count, _ = LibraryEntry.objects.filter(ended).delete()
        AuditEvent.objects.create(action="library.prune", status=200)
        self.stdout.write(str(count))
