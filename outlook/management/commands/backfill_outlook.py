from datetime import date

from django.core.management.base import BaseCommand
from django.utils import timezone

from outlook import sources
from outlook.models import Conditions
from outlook.outlook import store


class Command(BaseCommand):
    help = 'Load ERA5 history for matching past reports. Run once; safe to re-run.'

    def add_arguments(self, parser):
        parser.add_argument('--since', default='2019-11-01', type=date.fromisoformat)

    def handle(self, *args, since, **options):
        today = timezone.localdate()
        for year in range(since.year, today.year + 1):
            start, end = max(since, date(year, 1, 1)), min(today, date(year, 12, 31))
            daily = sources.era5(start, end)
            store(Conditions.HISTORY, daily)
            self.stdout.write(f'{year}: {len(daily)} days')
