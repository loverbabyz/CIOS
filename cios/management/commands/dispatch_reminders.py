import time

from django.core.management.base import BaseCommand

from cios_app.family.reminders import deliver_due


class Command(BaseCommand):
    help = "Deliver due notices to private CIOS inboxes. Default: run one batch and exit."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true", help="Run in the foreground and check every five seconds")

    def handle(self, *args, watch=False, **options):
        if not watch:
            self.stdout.write(str(deliver_due()))
            return
        try:
            while True:
                count = deliver_due()
                if count:
                    self.stdout.write(str(count))
                    self.stdout.flush()
                time.sleep(5)
        except KeyboardInterrupt:
            return
