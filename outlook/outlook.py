"""Build the 7-day outlook from stored conditions and the site's own reports."""
import logging
from dataclasses import dataclass
from datetime import timedelta

from django.core.cache import cache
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


logger = logging.getLogger(__name__)


def refresh_if_stale(forecast_age=timedelta(hours=3), history_lag=timedelta(days=8)):
    """Fetch new data if what is stored is old, for hosts with no scheduler (like App Platform).

    Called from the outlook request, which the page loads after it has drawn, never from the page
    itself. One refresh at a time; if Open-Meteo fails, the last good data is kept and it waits 15
    minutes. History ships with the code (loaded by a migration) and is topped up from ERA5 when its
    latest day is more than 8 days old (ERA5 runs about 5 days behind).
    """
    if cache.get('outlook-wait') or not cache.add('outlook-refreshing', True, 120):
        return
    try:
        now, today = timezone.now(), timezone.localdate()
        forecast_updated = Conditions.objects.filter(source=Conditions.FORECAST).aggregate(Max('updated'))['updated__max']
        history_latest = Conditions.objects.filter(source=Conditions.HISTORY).aggregate(Max('date'))['date__max']
        if forecast_updated is None or now - forecast_updated > forecast_age:
            store(Conditions.FORECAST, sources.forecast())
        if history_latest is None or today - history_latest > history_lag:
            store(Conditions.HISTORY, sources.era5(today - timedelta(days=60), today - timedelta(days=1)))
    except Exception:
        logger.exception('Outlook refresh failed; keeping the last good data, trying again in 15 minutes')
        cache.set('outlook-wait', True, 15 * 60)
    finally:
        cache.delete('outlook-refreshing')


def archive_willyweather(site_slug, weather_json):
    """Keep North Mole's WillyWeather forecast, one row per day, for calibrating against ERA5.

    Called whenever the site saves a new WillyWeather forecast; never lets a problem reach the weather.
    """
    if site_slug != 'NMF':
        return
    try:
        store(Conditions.WILLYWEATHER, sources.willyweather(weather_json))
    except Exception:
        logger.exception('Could not archive the WillyWeather forecast')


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


def past_reports(history, sites=rules.RIVER_MOUTH, scale_to=None):
    """Visibility of each past report at these sites, per group of conditions.

    With `scale_to` (a site with enough reports of its own), each report is scaled to that site's usual
    visibility: the report, times that site's normal, over its own site's normal.
    """
    rows = list(Report.objects.filter(site__in=sites).values_list('site', 'date', 'visibility'))
    by_site = {}
    for site, _, visibility in rows:
        by_site.setdefault(site, []).append(visibility)
    normals = {site: rules.site_normal(v) for site, v in by_site.items()}
    scaled = scale_to and len(by_site.get(scale_to, [])) >= rules.MIN_SITE_REPORTS
    reports = {}
    for site, when, visibility in rows:
        conditions = rules.conditions(history, timezone.localtime(when).date())
        if conditions:
            factor = normals[scale_to] / normals[site] if scaled else 1
            reports.setdefault(rules.group(*conditions), []).append(visibility * factor)
    return reports


@dataclass
class Day:
    date: object
    wind: float
    swell: float
    swell_today: float
    visibilities: list
    rough: bool | None = False     # the weather graph rates most of the day's daylight hours bad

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
    place: str = 'the river mouth'   # the water body whose past days are used

    @property
    def best(self):
        """The days with the best odds of 8 m+, leaving out rough days (never recommend one)."""
        candidates = [d for d in self.days if d.rough is False]
        if not candidates:
            return []
        top = max(d.good or 0 for d in candidates)
        return [d for d in candidates if (d.good or 0) == top]

    @property
    def headline(self):
        if not self.best:
            if any(d.rough is None for d in self.days):
                return 'No recommendation with incomplete weather data'
            return 'Rough all week: check the wind and swell'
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
            'place': self.place,
            'days': [{
                'date': d.date.isoformat(), 'range': d.range, 'counts': d.counts, 'reports': d.reports,
                'quality': d.quality, 'wind': d.wind_words, 'swell': round(d.swell, 1),
                'swell_today': round(d.swell_today, 1), 'arriving': d.arriving,
                'great': d.great, 'top': d.top, 'often_great': d.often_great, 'rough': d.rough,
            } for d in self.days],
        }

    @property
    def reason(self):
        if not self.best:
            if any(d.rough is None for d in self.days):
                return 'Some days are missing local wind or swell data.'
            return 'The graph above rates wind or swell bad for diving on every day.'
        wind, size = self.best[0].group
        if (wind, size) == ('easterly', 'small'):
            return 'Easterlies and small swell: the setup for the clearest days.'
        if wind == 'easterly':
            return 'Easterlies forecast, but the swell stays up.'
        if size == 'small':
            return 'Swell easing, but no easterlies forecast. They make the clearest days.'
        return f'Westerlies and swell. Wait for easterlies with swell under {rules.SWELL_CUTS[0]:.1f} m.'


def week(today=None, max_age=timedelta(hours=24), rough=None, site='NMF'):
    """The next 7 days at a site, or None if it has no water body, or the forecast is missing, stale or
    can't be checked.

    `rough` maps dates to local weather flags. Missing days cannot be recommended.
    """
    place = rules.water_body(site)
    if place is None:
        return None
    today = today or timezone.localdate()
    updated = Conditions.objects.filter(source=Conditions.FORECAST).aggregate(Max('updated'))['updated__max']
    if not updated or timezone.now() - updated > max_age:
        return None
    history, forecast = load(Conditions.HISTORY), load(Conditions.FORECAST)
    shift = offset(history, forecast)
    if shift is None:
        return None
    calibrated = {d: (w - shift[0], s - shift[1]) for d, (w, s) in forecast.items()}
    reports = past_reports(history, sites=rules.WATER_BODIES[place], scale_to=site)
    days = []
    for k in range(7):
        conditions = rules.conditions(calibrated, today + timedelta(days=k))
        if conditions is None:
            return None
        day = today + timedelta(days=k)
        flag = rough.get(day.isoformat()) if rough is not None else False
        days.append(Day(day, *conditions, reports.get(rules.group(*conditions), []), rough=flag))
    return Week(days, updated, shift, group_table(reports, {d.group for d in days}), place)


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
