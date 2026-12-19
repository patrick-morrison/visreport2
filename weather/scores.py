"""The weather graph's comfort scores, in plain Python, for use outside the graph.

Each forecast hour scores 0 (good), 1 (marginal) or 2 (bad), from the site's wind rose (wind speed and
direction) and its swell thresholds: the same rules as `weather_csv`, which colours the graph.
"""
import csv
import io
import math


def hourly_scores(site_weather):
    """[(time 'YYYY-MM-DD HH:MM:SS', total score 0-2), ...] for the stored forecast."""
    table = {(int(r['angle']), int(r['wind'])): int(r['score'])
             for r in csv.DictReader(io.StringIO(site_weather.wind)) if r['score'] != ''}
    forecasts = site_weather.weather['forecasts']
    wind = [e for day in forecasts['wind']['days'] for e in day['entries']]
    swell = {e['dateTime']: e['height'] for day in (forecasts.get('swell') or {}).get('days', []) for e in day['entries']}
    marginal, worst = float(site_weather.swell_marginal), float(site_weather.swell_max)
    scores, height = [], None
    for e in wind:
        height = swell.get(e['dateTime'], height)          # carry the last swell forward, as the graph does
        knots = min(max(5 * math.floor(e['speed'] * 0.54 / 5), 0), 15)
        angle = 45 * round(e['direction'] / 45) % 360
        wind_score = table.get((angle, knots))
        if height is None or wind_score is None:
            continue
        swell_score = 0 if height <= marginal else 1 if height <= worst else 2
        scores.append((e['dateTime'], min(wind_score + swell_score, 2)))
    return scores


def rough_days(site_weather, first_hour=6, last_hour=18):
    """Dates where most daylight hours score bad (2): days the graph shows red."""
    by_day = {}
    for time, score in hourly_scores(site_weather):
        if first_hour <= int(time[11:13]) <= last_hour:
            by_day.setdefault(time[:10], []).append(score)
    return {day for day, s in by_day.items() if sum(x == 2 for x in s) * 2 > len(s)}
