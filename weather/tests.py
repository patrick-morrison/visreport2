import csv
import io
from datetime import datetime, timedelta

from django.test import TestCase
from django.utils import timezone

from report.models import Region, Site
from .models import SiteWeather
from .scores import scored_hours, daily_roughness

START = datetime(2026, 12, 5)


def forecast(hours, wind, swell):
    """A WillyWeather-shaped forecast: wind(h) -> (km/h, direction), swell(h) -> metres."""
    times = [(START + timedelta(hours=h)).strftime('%Y-%m-%d %H:%M:%S') for h in range(hours)]
    return {'forecasts': {
        'wind': {'days': [{'entries': [{'dateTime': t, 'speed': wind(h)[0], 'direction': wind(h)[1], 'directionText': 'X'}
                                       for h, t in enumerate(times)]}]},
        'swell': {'days': [{'entries': [{'dateTime': t, 'height': swell(h), 'period': 10, 'direction': 250, 'directionText': 'W'}
                                        for h, t in enumerate(times)]}]}}}


class ScoresTest(TestCase):
    def setUp(self):
        region = Region.objects.create(slug='perth', name='Perth', date_added=START.date(),
                                       location={'type': 'Polygon', 'coordinates': [[[115, -32], [116, -32], [116, -31], [115, -32]]]})
        site = Site.objects.create(slug='NMF', name='North Mole', date_added=START.date(), region1=region,
                                   location={'type': 'Point', 'coordinates': [115.74, -32.05]})
        # day 1 calm, day 2 a strong westerly with big swell
        self.weather = SiteWeather.objects.create(
            site=site, slug='nmf', weather_updated=timezone.now(), swell_marginal=1.2, swell_max=1.8,
            weather=forecast(48, wind=lambda h: (8 + h % 7 * 6, (h * 37) % 360) if h < 24 else (45, 270),
                             swell=lambda h: 0.9 + (h % 5) * 0.2 if h < 24 else 3.0))

    def test_scores_match_the_weather_graph(self):
        graph = {r['time']: int(float(r['total_score']))
                 for r in csv.DictReader(io.StringIO(self.client.get('/sites_weather/nmf/weather_csv/').content.decode()))
                 if r['total_score'] != ''}
        mine = {r['time']: r['total_score'] for r in scored_hours(self.weather)}
        self.assertEqual(len(mine), 48)
        self.assertEqual(mine, graph)

    def test_rough_days_are_mostly_bad_daylight(self):
        self.assertEqual(daily_roughness(scored_hours(self.weather)), {'2026-12-05': False, '2026-12-06': True})

    def test_north_mole_red_cutoff_and_incomplete_weather(self):
        # Two hours at the maximum and six above it gave 8 red hours on the
        # chart but only 6 in the old outlook.
        self.weather.weather = forecast(42, lambda h: (8, 90),
            lambda h: 1.8 if h in (6, 7) else 2.0 if 13 <= h <= 18 else 1.2)
        self.weather.save()
        self.weather.refresh_from_db()
        response = self.client.get('/sites_weather/nmf/weather_csv/')
        rows = list(csv.DictReader(io.StringIO(response.content.decode())))
        self.assertEqual([r['total_score'] for r in rows[6:19]].count('2'), 8)
        self.assertEqual(rows[8]['swell_score'], '0')
        self.assertEqual(daily_roughness(scored_hours(self.weather)), {'2026-12-05': True})
        chart = self.client.get('/sites_weather/nmf/weather_csv/?chart=1')
        self.assertTrue(all(r['weekday'] == 'NA' for r in csv.DictReader(io.StringIO(chart.content.decode()))))

    def test_swell_stopping_early_is_not_carried_into_the_next_day(self):
        waves = self.weather.weather['forecasts']['swell']['days'][0]['entries']
        del waves[24:]
        rows = list(scored_hours(self.weather))
        self.assertEqual(len(rows), 24)
        self.assertNotIn('2026-12-06', daily_roughness(rows))

    def test_three_hour_swell_interval_across_midnight(self):
        waves = self.weather.weather['forecasts']['swell']['days'][0]['entries']
        del waves[24:26]
        rows = list(scored_hours(self.weather))
        self.assertEqual(len(rows), 48)
        self.assertEqual(rows[24]['swell'], rows[23]['swell'])
        self.assertEqual(rows[25]['swell'], rows[23]['swell'])
        self.assertNotEqual(rows[26]['swell'], rows[23]['swell'])
