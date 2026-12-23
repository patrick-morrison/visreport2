"""One set of hourly scores for the chart and the visibility outlook."""
import csv
import io
import math
from datetime import datetime, timedelta


def _period(time):
    when = datetime.strptime(time, '%Y-%m-%d %H:%M:%S')
    for start, end, period in [(6, 11, 'morning'), (12, 13, 'lunchtime'),
                               (14, 16, 'afternoon'), (17, 20, 'evening')]:
        if start <= when.hour < end:
            return f'{when:%A} {period}'
    return 'NA'


def scored_hours(site_weather):
    table = {(int(r['angle']), int(r['wind'])): int(r['score'])
             for r in csv.DictReader(io.StringIO(site_weather.wind)) if r['score'] != ''}
    forecasts = site_weather.weather['forecasts']
    wind = (e for day in forecasts['wind']['days'] for e in day['entries'])
    waves = {e['dateTime']: e for day in forecasts['swell']['days'] for e in day['entries']}
    last_wave = max(waves, default='')
    marginal, worst = float(site_weather.swell_marginal), float(site_weather.swell_max)
    wave = None
    for e in wind:
        time = e['dateTime']
        wave = waves.get(time, wave)
        # Fill between swell samples, never extrapolate beyond the forecast.
        if wave is None or time > last_wave:
            continue
        # Later swell samples are three hours apart, including across midnight.
        if datetime.fromisoformat(time) - datetime.fromisoformat(wave['dateTime']) >= timedelta(hours=3):
            continue
        height = wave['height']
        speed = e['speed'] * 0.54
        knots = min(max(5 * math.floor(speed / 5), 0), 15)
        angle = 45 * round(e['direction'] / 45) % 360
        wind_score = table.get((angle, knots))
        if wind_score is None:
            continue
        # The site's maximum is the first red value. Compare like units and types.
        swell_score = 2 if height >= worst else 1 if height > marginal else 0
        yield dict(time=time, swell=height, weekday=_period(time),
                   swell_dir_text=wave['directionText'], wind=round(speed, 1),
                   wind_dir=e['direction'], wind_dir_text=e['directionText'],
                   swell_score=swell_score, wind_score=wind_score,
                   total_score=min(wind_score + swell_score, 2))


def daily_roughness(rows):
    """Only rate days with wind and swell scores for all 13 hours from 6am to 6pm."""
    by_day = {}
    for row in rows:
        time = row['time']
        hour = int(time[11:13])
        if 6 <= hour <= 18:
            by_day.setdefault(time[:10], {})[hour] = row['total_score']
    return {day: sum(score == 2 for score in hours.values()) >= 7
            for day, hours in by_day.items() if len(hours) == 13}
