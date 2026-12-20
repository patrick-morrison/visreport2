from django.shortcuts import render
from django.shortcuts import get_object_or_404, render, redirect
from django.views import generic
from .models import *
from report.models import *
import csv, json
from django.http import HttpResponse
from datetime import datetime, timedelta
from django.utils import timezone
import pandas as pd
import numpy as np
import logging
import time
from django.db.models import Q
from django.views.decorators.cache import never_cache
from .provider import ForecastError, fetch
import io
from djgeojson.fields import PointField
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
    if current.weather and current.weather_updated >= now - FRESH:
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
    age = timezone.now() - current.weather_updated
    # Only the chart client knows how to label an older forecast.
    if not current.weather or age > MAX_AGE or (age > FRESH and request.GET.get('chart') != '1'):
        return _unavailable()
    try:
        response = _render_csv(current)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        # Older cache rows may predate provider response validation.
        logger.warning('Cannot render forecast for site %s', current.pk)
        return _unavailable()
    if age > FRESH:
        response['X-Forecast-Cached-At'] = current.weather_updated.isoformat()
    return response


def _render_csv(site_weather):
    con = pd.read_csv(io.StringIO(site_weather.wind)).drop('label', axis=1)

    wind_data = pd.json_normalize(site_weather.weather['forecasts']['wind']['days'], record_path='entries'
    ).rename(columns={"speed": "wind", "direction": "wind_dir", "directionText": "wind_dir_text"})

    swell_data = pd.json_normalize(site_weather.weather['forecasts']['swell']['days'], record_path='entries'
    ).drop(['period', 'direction'], axis=1, errors='ignore'
    ).rename(columns={"height": "swell", "directionText": "swell_dir_text"})

    weather = pd.merge(
    wind_data,
     swell_data, how="left", on=['dateTime']
     ).ffill()

    def clamp(n, maxn=15):
        return max(min(maxn, n), 0)
    
    rounded = pd.DataFrame({
        'wind': pd.to_numeric(
            5*((weather['wind']*0.54/5
        ).apply(np.floor)), downcast='integer'
        ).apply(clamp),
        'angle': pd.to_numeric(45*((weather['wind_dir']/45).apply(np.round)), downcast='integer').replace([360],0),
    })

    wind = pd.merge(
        rounded,
        con, how="left", on=["angle", "wind"]
    ).rename({'score': 'wind_score'}, axis=1)

    def swell_calc(swell, marginal, max):
        if swell <= marginal:
            score = 0
        elif swell <= max:
            score = 1
        else:
            score = 2
        return score

    swell = weather['swell'].apply(swell_calc, marginal=site_weather.swell_marginal, max = site_weather.swell_max)

    def week_describe(when):
        def time_of_day(dt):
            hour = dt.hour
            day = when.strftime('%A')
            if 6 <= hour < 11:
                return f"{day} morning"
            elif 12 <= hour < 13:
                return f"{day} lunchtime"
            elif 14 <= hour < 16:
                return f"{day} afternoon"
            elif 17 <= hour < 20:
                return f"{day} evening"
            else:
                return "NA"

        when = datetime.strptime(when, "%Y-%m-%d %H:%M:%S")
        time = time_of_day(when)

        return time

    weekday = weather['dateTime'].apply(week_describe)

    def cap(n):
        return min(n, 2)

    scores = pd.DataFrame({
        'time': weather['dateTime'],
        'swell': weather['swell'],
        'weekday' : weekday,
        'swell_dir_text' : weather['swell_dir_text'],
        'wind': (weather['wind']*0.54).round(decimals = 1),
        'wind_dir': weather['wind_dir'],
        'wind_dir_text' : weather['wind_dir_text'],
        'swell_score': swell,
        'wind_score': wind['wind_score'],
        'total_score': (swell+wind['wind_score']).apply(cap),
    })

    csv_file = scores.to_csv()
    
    response = HttpResponse(
        content_type='text/csv',
        content=csv_file,
    )

    return response
