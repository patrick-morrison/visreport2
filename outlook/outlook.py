"""Build the 7-day outlook from stored conditions and the site's own reports."""
from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Max
from django.utils import timezone

from report.models import Report
from . import rules, sources
from .models import Conditions


def update(today=None):
    """Fetch recent history and the latest forecast. Run on a schedule, never in a page request."""
    today = today or timezone.localdate()
    store(Conditions.HISTORY, sources.era5(today - timedelta(days=60), today - timedelta(days=1)))
    store(Conditions.FORECAST, sources.forecast())


def store(source, daily):
    Conditions.objects.bulk_create(
        [Conditions(source=source, date=day, wind=w, swell=s) for day, (w, s) in daily.items()],
        update_conflicts=True, unique_fields=['source', 'date'], update_fields=['wind', 'swell', 'updated'])


def load(source):
    return {c.date: (c.wind, c.swell) for c in Conditions.objects.filter(source=source)}


def offset(history, forecast, min_days=10):
    """Mean (wind, swell) difference, forecast minus history, over days both have."""
    both = history.keys() & forecast.keys()
    if len(both) < min_days:
        return None
    return tuple(sum(forecast[d][i] - history[d][i] for d in both) / len(both) for i in (0, 1))


def past_counts(history):
    """Band counts of past river-mouth reports, per group of conditions."""
    counts = {}
    for when, visibility in Report.objects.filter(site__in=rules.RIVER_MOUTH).values_list('date', 'visibility'):
        conditions = rules.three_day(history, timezone.localtime(when).date())
        if conditions:
            counts.setdefault(rules.group(*conditions), [0, 0, 0, 0])[rules.band(visibility)] += 1
    return counts


@dataclass
class Day:
    date: object
    wind: float
    swell: float
    counts: list

    @property
    def good(self):
        return rules.share_good(self.counts)

    @property
    def reports(self):
        return sum(self.counts)

    @property
    def bands(self):
        return list(zip(self.counts, rules.BANDS, range(4)))

    @property
    def wind_words(self):
        return rules.wind_words(self.wind)

    @property
    def group(self):
        return rules.group(self.wind, self.swell)


@dataclass
class Week:
    days: list
    updated: object

    @property
    def best(self):
        top = max(d.good or 0 for d in self.days)
        return [d for d in self.days if (d.good or 0) == top]

    @property
    def headline(self):
        top, names = self.best[0].good or 0, _span(self.best)
        if top >= 60:
            return f'Best: {names}. Expect 8 m+'
        if top >= 35:
            return f'Best chance: {names}'
        likely = rules.BANDS[max(range(4), key=lambda i: self.days[0].counts[i])]
        return f'Not a good week. Expect {likely}'

    @property
    def reason(self):
        wind, size = self.best[0].group
        if (wind, size) == ('easterly', 'small'):
            return 'Easterlies with small swell: the setup for the best days at the river mouth.'
        if wind == 'easterly':
            return 'Easterlies are forecast, but the swell stays up.'
        if size == 'small':
            return 'The swell drops, but no run of easterlies is forecast, and that is what makes the great days.'
        return f'Wait for 3 days of easterlies with swell under {rules.SWELL_CUTS[0]:.1f} m.'


def week(today=None, max_age=timedelta(hours=24)):
    """The next 7 days, or None if the forecast is missing, stale or can't be checked."""
    today = today or timezone.localdate()
    updated = Conditions.objects.filter(source=Conditions.FORECAST).aggregate(Max('updated'))['updated__max']
    if not updated or timezone.now() - updated > max_age:
        return None
    history, forecast = load(Conditions.HISTORY), load(Conditions.FORECAST)
    shift = offset(history, forecast)
    if shift is None:
        return None
    calibrated = {d: (w - shift[0], s - shift[1]) for d, (w, s) in forecast.items()}
    counts = past_counts(history)
    days = []
    for k in range(7):
        conditions = rules.three_day(calibrated, today + timedelta(days=k))
        if conditions is None:
            return None
        days.append(Day(today + timedelta(days=k), *conditions, counts.get(rules.group(*conditions), [0, 0, 0, 0])))
    return Week(days, updated)


def _span(days):
    """'Mon', 'Mon–Wed' for a run of days, or 'Mon, Wed' otherwise."""
    names = [d.date.strftime('%a') for d in days]
    run = all((b.date - a.date).days == 1 for a, b in zip(days, days[1:]))
    if run and len(names) > 1:
        return f'{names[0]}–{names[-1]}'
    return ', '.join(names)
