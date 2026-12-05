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


def past_reports(history):
    """Visibility of each past river-mouth report, per group of conditions."""
    reports = {}
    for when, visibility in Report.objects.filter(site__in=rules.RIVER_MOUTH).values_list('date', 'visibility'):
        conditions = rules.conditions(history, timezone.localtime(when).date())
        if conditions:
            reports.setdefault(rules.group(*conditions), []).append(visibility)
    return reports


@dataclass
class Day:
    date: object
    wind: float
    swell: float
    swell_today: float
    visibilities: list

    @property
    def arriving(self):
        return rules.arriving(self.swell, self.swell_today)

    @property
    def counts(self):
        return rules.tally(self.visibilities)

    @property
    def range(self):
        return rules.likely_range(self.visibilities)

    @property
    def great(self):
        return rules.great_days(self.visibilities)

    @property
    def top(self):
        return rules.top_of_range(self.visibilities)

    @property
    def often_great(self):
        """At least 1 in 5 similar days were 15 m or better."""
        return self.reports >= 8 and self.great * 5 >= self.reports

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
    def squares(self):
        """One entry per matching past report, worst to best: the band index of each."""
        return [i for i, n in enumerate(self.counts) for _ in range(n)]

    @property
    def group_name(self):
        return GROUP_NAMES[self.group]

    @property
    def wind_words(self):
        return rules.wind_words(self.wind)

    @property
    def quality(self):
        return rules.quality(self.good)

    @property
    def group(self):
        return rules.group(self.wind, self.swell, self.swell_today)


@dataclass
class Week:
    days: list
    updated: object
    shift: tuple = (0.0, 0.0)     # how far the forecast read from ERA5 this month (wind m/s, swell m)
    groups: list = None           # every group, for the details page

    @property
    def best(self):
        top = max(d.good or 0 for d in self.days)
        return [d for d in self.days if (d.good or 0) == top]

    @property
    def headline(self):
        top = self.best[0]
        every_day = len(self.best) == len(self.days)
        expect = f'. Expect {top.range[0]}–{top.range[1]} m' if top.range else ''
        if top.range and top.often_great:
            expect += f', and 1 in {round(top.reports / top.great)} days like this were {rules.GREAT} m+'
        if top.quality == 'good':
            return ('Good all week' if every_day else f'Best: {_span(self.best, today=self.days[0].date)}') + expect
        if top.quality == 'fair':
            return ('A fair chance all week' if every_day else f'Best chance: {_span(self.best, today=self.days[0].date)}') + expect
        return 'Not a good week' + expect

    def as_dict(self):
        return {
            'headline': self.headline,
            'reason': self.reason,
            'updated': self.updated.isoformat(),
            'days': [{
                'date': d.date.isoformat(), 'range': d.range, 'counts': d.counts, 'reports': d.reports,
                'quality': d.quality, 'wind': d.wind_words, 'swell': round(d.swell, 1),
                'swell_today': round(d.swell_today, 1), 'arriving': d.arriving,
                'great': d.great, 'top': d.top, 'often_great': d.often_great,
            } for d in self.days],
        }

    @property
    def reason(self):
        wind, size = self.best[0].group
        if (wind, size) == ('easterly', 'small'):
            return 'Easterlies and small swell: the setup for the clearest days.'
        if wind == 'easterly':
            return 'Easterlies forecast, but the swell stays up.'
        if size == 'small':
            return 'Swell easing, but no easterlies forecast. They make the clearest days.'
        return f'Westerlies and swell. Wait for easterlies with swell under {rules.SWELL_CUTS[0]:.1f} m.'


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
    reports = past_reports(history)
    days = []
    for k in range(7):
        conditions = rules.conditions(calibrated, today + timedelta(days=k))
        if conditions is None:
            return None
        days.append(Day(today + timedelta(days=k), *conditions, reports.get(rules.group(*conditions), [])))
    return Week(days, updated, shift, group_table(reports, {d.group for d in days}))


GROUP_NAMES = {
    ('easterly', 'small'): 'Easterlies, small swell', ('easterly', 'medium'): 'Easterlies, medium swell',
    ('easterly', 'big'): 'Easterlies, big swell', ('not easterly', 'small'): 'No easterlies, small swell',
    ('not easterly', 'medium'): 'No easterlies, medium swell', ('not easterly', 'big'): 'No easterlies, big swell',
}


def group_table(reports, this_week=()):
    """One row per group, clearest first: what divers reported on days in it."""
    rows = []
    for key, name in GROUP_NAMES.items():
        v = reports.get(key, [])
        counts = rules.tally(v)
        rows.append({'name': name, 'reports': len(v), 'range': rules.likely_range(v), 'great': rules.great_days(v),
                     'good': rules.share_good(counts), 'bands': list(zip(counts, rules.BANDS, range(4))),
                     'this_week': key in this_week})
    return sorted(rows, key=lambda r: -(r['good'] or 0))


def _span(days, today=None):
    """'Mon', 'Mon–Wed' for a run of days, or 'Mon, Wed' otherwise. Today is 'today'."""
    names = ['today' if d.date == today else d.date.strftime('%a') for d in days]
    run = all((b.date - a.date).days == 1 for a, b in zip(days, days[1:]))
    if run and len(names) > 1:
        return f'{names[0]}–{names[-1]}'
    return ', '.join(names)
