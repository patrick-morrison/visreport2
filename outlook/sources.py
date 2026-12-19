"""Daily wind and swell from Open-Meteo, as {date: (wind, swell)} in Perth time.

wind  = daily mean east-west wind at 10 m (m/s); negative is easterly, i.e. offshore.
swell = daily mean significant wave height offshore (m).
Points match the analysis: swell at 32S 115E, wind at 32S 115.25E.
"""
import math
from collections import defaultdict
from datetime import date

import requests

SWELL_AT = {'latitude': -32.0, 'longitude': 115.0}
WIND_AT = {'latitude': -32.0, 'longitude': 115.25}
WIND = 'wind_speed_10m,wind_direction_10m'


def era5(start, end):
    """Reanalysis history between two dates. Lags real time by about 5 days."""
    span = {'start_date': start.isoformat(), 'end_date': end.isoformat()}
    wind = _hourly('https://archive-api.open-meteo.com/v1/archive', **WIND_AT, **span,
                   models='era5', hourly=WIND, wind_speed_unit='ms')
    swell = _hourly('https://marine-api.open-meteo.com/v1/marine', **SWELL_AT, **span,
                    models='era5_ocean', hourly='wave_height')
    return _combine(wind, swell)


def forecast(past_days=31, days=8):
    """The week ahead, plus recent days to compare with history."""
    span = {'past_days': past_days, 'forecast_days': days}
    wind = _hourly('https://api.open-meteo.com/v1/forecast', **WIND_AT, **span,
                   hourly=WIND, wind_speed_unit='ms')
    swell = _hourly('https://marine-api.open-meteo.com/v1/marine', **SWELL_AT, **span,
                    hourly='wave_height')
    return _combine(wind, swell)


def _hourly(url, **params):
    response = requests.get(url, params={'timezone': 'Australia/Perth', **params}, timeout=15)
    response.raise_for_status()
    return response.json()['hourly']


def _combine(wind, swell):
    east_west = [None if s is None or d is None else -s * math.sin(math.radians(d))
                 for s, d in zip(wind['wind_speed_10m'], wind['wind_direction_10m'])]
    w = _daily_mean(wind['time'], east_west)
    s = _daily_mean(swell['time'], swell['wave_height'])
    return {day: (w[day], s[day]) for day in sorted(w.keys() & s.keys())}


def _daily_mean(times, values, min_hours=18):
    by_day = defaultdict(list)
    for t, v in zip(times, values):
        if v is not None:
            by_day[date.fromisoformat(t[:10])].append(v)
    return {day: sum(v) / len(v) for day, v in by_day.items() if len(v) >= min_hours}


def willyweather(weather_json):
    """Daily means from a WillyWeather weather.json response (as the site stores it), in the same form.

    Wind comes in km/h with the direction it blows from; swell height in metres.
    """
    forecasts = weather_json['forecasts']
    entries = lambda kind: [e for day in (forecasts.get(kind) or {}).get('days', []) for e in day['entries']]
    wind_entries, swell_entries = entries('wind'), entries('swell')
    east_west = [-e['speed'] / 3.6 * math.sin(math.radians(e['direction'])) for e in wind_entries]
    w = _daily_mean([e['dateTime'] for e in wind_entries], east_west, min_hours=12)
    s = _daily_mean([e['dateTime'] for e in swell_entries], [e['height'] for e in swell_entries], min_hours=4)
    return {day: (w[day], s[day]) for day in sorted(w.keys() & s.keys())}
