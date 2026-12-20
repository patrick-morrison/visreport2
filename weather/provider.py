"""Fetch one station forecast without changing the stored copy."""
import math
from datetime import datetime

import requests
from django.conf import settings
from django.utils import timezone


class ForecastError(Exception):
    pass


def _get(path, **params):
    if not settings.WEATHER_API:
        raise ForecastError
    response = requests.get(
        f'https://api.willyweather.com.au/v2/{settings.WEATHER_API}/{path}',
        params=params, timeout=(1.5, 3), allow_redirects=False,
    )
    if response.status_code != 200:
        raise ForecastError
    return response.json()


def _station(station):
    return _get(
        f"locations/{int(station['id'])}/weather.json",
        forecasts='wind,swell', days=7, startDate=timezone.localdate().isoformat(),
    )


def _validate(data):
    series = []
    for kind, fields in [('wind', ('speed', 'direction')), ('swell', ('height',))]:
        times = set()
        for day in data['forecasts'][kind]['days']:
            for row in day['entries']:
                timestamp = datetime.strptime(row['dateTime'], '%Y-%m-%d %H:%M:%S')
                if timestamp in times or not isinstance(row['directionText'], str):
                    raise ForecastError
                times.add(timestamp)
                if not all(math.isfinite(row[field]) for field in fields):
                    raise ForecastError
        series.append(times)
    if not series[0].intersection(series[1]):
        raise ForecastError


def fetch(site):
    lon, lat = site.location['coordinates']
    try:
        station = _get('search.json', lat=lat, lng=lon, range=20, distance='km')['location']
        data = _station(station)
        if not data['forecasts'].get('swell'):
            station = _get('search/closest.json', id=station['id'], weatherTypes='swell', distance='km')['swell'][0]
            data = _station(station)
        _validate(data)
        label = f"Station {station['id']}: {station['name']}"
        if len(label) > 255:
            raise ForecastError
        return data, label
    except (requests.RequestException, KeyError, ValueError, IndexError, TypeError, AttributeError, OverflowError):
        # Provider exception messages can contain the key in the URL.
        raise ForecastError from None
