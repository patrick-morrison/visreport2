"""Load the ERA5 history (daily wind and swell, Nov 2019 to Nov 2026) that ships with the code,
so the outlook works straight after deploying. Newer days are added by the outlook's own refresh."""
import csv
from datetime import date
from pathlib import Path

from django.db import migrations

HISTORY_FILE = Path(__file__).resolve().parent.parent / 'data' / 'era5_history.csv'


def load(apps, schema_editor):
    Conditions = apps.get_model('outlook', 'Conditions')
    with open(HISTORY_FILE, newline='') as f:
        rows = [Conditions(source='history', date=date.fromisoformat(r['date']), wind=float(r['wind']), swell=float(r['swell']))
                for r in csv.DictReader(f)]
    Conditions.objects.bulk_create(rows, ignore_conflicts=True)


def unload(apps, schema_editor):
    apps.get_model('outlook', 'Conditions').objects.filter(source='history').delete()


class Migration(migrations.Migration):
    dependencies = [('outlook', '0002_willyweather_archive')]
    operations = [migrations.RunPython(load, unload)]
