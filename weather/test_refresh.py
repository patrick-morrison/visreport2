from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from unittest.mock import Mock, patch

import requests
from django.db import connection, connections
from django.test import Client, TransactionTestCase, override_settings
from django.utils import timezone

from report.models import Region, Site
from .models import SiteWeather
from .tests import forecast


@override_settings(WEATHER_API='fixture')
class RefreshTests(TransactionTestCase):
    url = '/sites_weather/nmf/weather_csv/'

    def setUp(self):
        region = Region.objects.create(slug='demo', name='Demo', date_added=timezone.localdate(),
                                       location={'type': 'Polygon', 'coordinates': []})
        site = Site.objects.create(slug='NMF', name='Demo', date_added=timezone.localdate(), region1=region,
                                   location={'type': 'Point', 'coordinates': [0, 0]})
        self.old = forecast(48, lambda h: (10, 90), lambda h: 1.2)
        self.saved = timezone.now() - timedelta(hours=4)
        self.row = SiteWeather.objects.create(site=site, slug='nmf', weather=self.old, weather_updated=self.saved)
        self.station = Mock(status_code=200)
        self.station.json.return_value = {'location': {'id': 1, 'name': 'Primary'}}
        self.new = forecast(48, lambda h: (20, 90), lambda h: 1.5)
        self.result = Mock(status_code=200)
        self.result.json.return_value = self.new

    @patch('weather.provider.requests.get')
    def test_outage_fallback_and_recovery(self, get):
        get.side_effect = requests.Timeout('private URL')
        with self.assertLogs('weather.views') as logs:
            result = self.client.get(self.url + '?chart=1')
        self.assertNotIn('private URL', str(logs.output))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result['X-Forecast-Cached-At'], self.saved.isoformat())
        self.assertIn('no-store', result['Cache-Control'])
        self.assertEqual(self.client.get(self.url).status_code, 503)
        self.row.refresh_from_db()
        self.assertEqual(self.row.weather, self.old)
        self.assertEqual(self.row.weather_updated, self.saved)
        self.assertEqual(get.call_count, 1)
        SiteWeather.objects.update(refresh_started=timezone.now() - timedelta(seconds=61))
        get.side_effect = [self.station, self.result]
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('X-Forecast-Cached-At', response)
        self.assertEqual(self.client.get(self.url).content, response.content)
        self.assertEqual(get.call_count, 3)
        self.assertTrue(all(c.kwargs['timeout'] == (1.5, 3) for c in get.call_args_list))
        self.row.refresh_from_db()
        self.assertEqual(self.row.weather, self.new)
        self.assertIsNone(self.row.refresh_started)

    @patch('weather.provider.requests.get')
    def test_missing_or_expired_cache(self, get):
        get.return_value = Mock(status_code=503)
        for cached in [None, self.old]:
            SiteWeather.objects.update(weather=cached, weather_updated=timezone.now() - timedelta(hours=7),
                                       refresh_started=None)
            response = self.client.get(self.url + '?chart=1')
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response['Retry-After'], '60')

    @patch('weather.provider.requests.get')
    def test_malformed_forecast_never_replaces_cache(self, get):
        self.result.json.return_value = {'forecasts': {'wind': {}, 'swell': {'days': []}}}
        get.side_effect = [self.station, self.result]
        self.assertEqual(self.client.get(self.url + '?chart=1').status_code, 200)
        self.row.refresh_from_db()
        self.assertEqual(self.row.weather, self.old)

    @patch('weather.provider.requests.get')
    def test_secondary_station(self, get):
        missing, alternate = Mock(status_code=200), Mock(status_code=200)
        missing.json.return_value = {'forecasts': {'swell': None}}
        alternate.json.return_value = {'swell': [{'id': 2, 'name': 'Alternate'}]}
        get.side_effect = [self.station, missing, alternate, self.result]
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.row.refresh_from_db()
        self.assertEqual(self.row.weather_station, 'Station 2: Alternate')
        self.assertEqual(get.call_count, 4)

    @patch('weather.provider.requests.get')
    def test_concurrent_cold_requests(self, get):
        if connection.vendor != 'postgresql':
            self.skipTest('Uses independent PostgreSQL connections')
        SiteWeather.objects.update(weather=None)
        started, release = Event(), Event()

        def provider(url, **kwargs):
            if url.endswith('search.json'):
                started.set()
                self.assertTrue(release.wait(5))
                return self.station
            return self.result

        def load():
            try:
                return Client().get(self.url)
            finally:
                connections.close_all()

        get.side_effect = provider
        with ThreadPoolExecutor(6) as pool:
            first = pool.submit(load)
            self.assertTrue(started.wait(5))
            others = [pool.submit(load) for _ in range(5)]
            from time import sleep
            sleep(0.3)
            release.set()
            responses = [task.result() for task in [first, *others]]
        self.assertEqual([r.status_code for r in responses], [200] * 6)
        self.assertEqual(len({r.content for r in responses}), 1)
        self.assertEqual(get.call_count, 2)

    def test_chart_clients_display_failure_and_suppress_stale_advice(self):
        for path in ('/NMF', '/guide'):
            response = self.client.get(path)
            self.assertContains(response, 'id="forecast-status"', count=1)
            self.assertContains(response, 'id="weather-section" hidden', count=1)
            self.assertNotContains(response, 'Weather forecast temporarily unavailable')
            self.assertContains(response, 'X-Forecast-Cached-At')
            self.assertContains(response, 'if (cached) return;')
            self.assertContains(response, '.catch(forecastUnavailable)')

    @patch('weather.provider.requests.get')
    def test_late_response_cannot_overwrite_newer_refresh(self, get):
        def delayed(url, **kwargs):
            if url.endswith('search.json'):
                return self.station
            SiteWeather.objects.update(weather_updated=timezone.now(), weather_station='Newer', refresh_started=None)
            return self.result
        get.side_effect = delayed
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.row.refresh_from_db()
        self.assertEqual(self.row.weather_station, 'Newer')
        self.assertEqual(self.row.weather, self.old)

    @patch('weather.provider.requests.get')
    def test_broken_cache_during_outage(self, get):
        get.return_value = Mock(status_code=503)
        SiteWeather.objects.update(weather={'forecasts': {}})
        response = self.client.get(self.url + '?chart=1')
        self.assertEqual(response.status_code, 503)
