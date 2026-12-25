from django.shortcuts import get_object_or_404, render, redirect
from django.views import generic
from .models import *
from report.models import *
import csv
from django.http import HttpResponse
from datetime import datetime, timedelta
from django.utils import timezone
from .scores import daily_roughness, scored_hours
import logging
import time
from django.db.models import Q
from django.views.decorators.cache import never_cache
from .provider import ForecastError, fetch
from outlook.outlook import archive_willyweather, week
from outlook.models import Switch
from outlook.views import rough_days_for
from outlook.rules import previewing, water_body

logger = logging.getLogger(__name__)

class site_weather_edit(generic.DetailView):
    model = SiteWeather
    template_name = 'weather/site_weather_edit.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if water_body(self.object.site.slug) is not None and previewing(self.request):
            try:
                context['outlook'] = (week(rough=rough_days_for(self.object.site.slug), site=self.object.site.slug)
                                      if Switch.is_on() else None)
            except Exception:   # e.g. before the migration has run: the page shows without it
                context['outlook'] = None
        return context
    def post(self, request, *args, **kwargs):
            siteweather = get_object_or_404(SiteWeather, slug=self.kwargs['slug'])
            siteweather.wind = request.POST['wind']
            siteweather.swell_marginal = request.POST['swell_marginal']
            siteweather.swell_max = request.POST['swell_max']
            siteweather.last_updated = datetime.today()
            siteweather.save(update_fields=['wind', 'swell_marginal', 'swell_max', 'last_updated'])
            return redirect('siteweatheredit', siteweather.slug)

class site_weather_display(generic.DetailView):
    model = SiteWeather
    template_name = 'weather/site_weather_display.html'
    

def wind_csv(request, slug):
    site_weather = get_object_or_404(SiteWeather, slug=slug)
    
    response = HttpResponse(
        content_type='text/csv',
        content=site_weather.wind,
    )

    return response

FRESH = timedelta(hours=3)
MAX_AGE = timedelta(hours=6)
RETRY = timedelta(seconds=60)


def _refresh(current):
    """Claim a short lease with one UPDATE. Never hold a row lock during HTTP."""
    now = timezone.now()
    if (current.weather and current.weather_updated >= now - FRESH
            and timezone.localdate(current.weather_updated) == timezone.localdate(now)):
        return current

    row = SiteWeather.objects.filter(pk=current.pk)
    claimed = row.filter(weather_updated=current.weather_updated).filter(
        Q(refresh_started__isnull=True) | Q(refresh_started__lte=now - RETRY)
    ).update(refresh_started=now)
    if not claimed:
        # Give a concurrent refresh time to finish, without tying up workers
        # throughout an outage. Failed leases expire automatically.
        current.refresh_from_db()
        deadline = time.monotonic() + 1.5
        while (current.refresh_started and
               timezone.now() - current.refresh_started < timedelta(seconds=2) and
               time.monotonic() < deadline):
            time.sleep(0.1)
            current.refresh_from_db()
        return current

    try:
        data, station = fetch(current.site)
    except ForecastError:
        logger.warning('Forecast refresh failed for site %s', current.pk)
        current.refresh_from_db()
        return current

    # A worker that outlives its lease must not replace a newer result.
    if row.filter(refresh_started=now, weather_updated=current.weather_updated).update(
        weather=data, weather_station=station, weather_updated=timezone.now(), refresh_started=None,
    ):
        archive_willyweather(current.site_id, data)
    current.refresh_from_db()
    return current


def _unavailable():
    return HttpResponse('Forecast temporarily unavailable.', status=503,
                        headers={'Retry-After': '60'}, content_type='text/plain')


@never_cache
def weather_csv(request, slug):
    current = _refresh(get_object_or_404(SiteWeather, slug=slug))
    now = timezone.now()
    age = now - current.weather_updated
    stale = age > FRESH or timezone.localdate(current.weather_updated) != timezone.localdate(now)
    chart = request.GET.get('chart') == '1'
    # Only the chart client knows how to label an older forecast.
    if not current.weather or age > MAX_AGE or (stale and not chart):
        return _unavailable()
    try:
        response = _render_csv(current, chart=chart)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, csv.Error):
        # Older cache rows may predate provider response validation.
        logger.warning('Cannot render forecast for site %s', current.pk)
        return _unavailable()
    if stale:
        response['X-Forecast-Cached-At'] = current.weather_updated.isoformat()
    return response


def _render_csv(site_weather, chart=False):
    hours = list(scored_hours(site_weather))
    if not hours:
        raise ValueError('No scored weather hours')
    if chart:
        # The chart uses weekday labels to suggest diving times.
        rough = daily_roughness(hours)
        for row in hours:
            if rough.get(row['time'][:10]) is not False:
                row['weekday'] = 'NA'
    response = HttpResponse(content_type='text/csv')
    writer = csv.writer(response, lineterminator='\n')
    # Retain the original CSV index and column order for existing clients.
    writer.writerow(['', *hours[0]])
    for index, row in enumerate(hours):
        writer.writerow([index, *row.values()])
    return response


def saved_charts(codes):
    """Reuse fresh cached charts on the guide without calling a provider."""
    now = timezone.now()
    charts = {}
    for row in SiteWeather.objects.filter(site_id__in=codes, weather_updated__gte=now - FRESH):
        if not row.weather or timezone.localdate(row.weather_updated) != timezone.localdate(now):
            continue
        try:
            charts[row.site_id] = _render_csv(row, chart=True).content.decode()
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, csv.Error):
            continue
    return charts
