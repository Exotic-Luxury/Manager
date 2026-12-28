from django.core.management.base import BaseCommand

from apps.recurring_transactions.services import process_due


class Command(BaseCommand):
    help = "Genera borradores recurrentes vencidos."

    def handle(self, *args, **options):
        count = 0
        while process_due():
            count += 1
        self.stdout.write(str(count))
