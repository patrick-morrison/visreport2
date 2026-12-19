from django.core.management.base import BaseCommand

from outlook.outlook import update, week


class Command(BaseCommand):
    help = 'Fetch recent history and the latest forecast for the outlook. Run every few hours from cron.'

    def handle(self, *args, **options):
        update()
        outlook = week()
        if outlook is None:
            self.stderr.write('Updated, but the outlook cannot be shown yet (not enough history to check the forecast?)')
        else:
            self.stdout.write(f'{outlook.headline}: ' + ', '.join(f"{d.date:%a} {d.good}%" for d in outlook.days))
