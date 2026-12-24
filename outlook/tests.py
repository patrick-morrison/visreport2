from datetime import date, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from report.models import Region, Report, Site
from . import rules, sources
from .models import Conditions
from .outlook import Day, Week, archive_willyweather, offset, past_reports, refresh_if_stale, store, week

PERTH = ZoneInfo('Australia/Perth')
TODAY = date(2026, 12, 5)


class RulesTest(TestCase):
    def test_bands_match_the_report_table(self):
        self.assertEqual([rules.band(v) for v in (0, 2, 3, 7, 8, 15, 16, 25)], [0, 0, 1, 1, 2, 2, 3, 3])

    def test_tally_and_share(self):
        counts = rules.tally([1, 4, 8, 9, 20])
        self.assertEqual(counts, [1, 1, 2, 1])
        self.assertEqual(rules.share_good(counts), 60)
        self.assertIsNone(rules.share_good([0, 0, 0, 0]))

    def test_groups(self):
        self.assertEqual(rules.group(-3, 1.8), ('easterly', 'small'))
        self.assertEqual(rules.group(-2, 2.12), ('not easterly', 'medium'))
        self.assertEqual(rules.group(4, 2.49), ('not easterly', 'big'))

    def test_likely_range_is_the_middle_half(self):
        self.assertEqual(rules.likely_range([1, 2, 3, 4, 5, 6, 7, 8]), (3, 6))
        self.assertIsNone(rules.likely_range([10, 12]))

    def test_the_really_good_days(self):
        v = [5, 8, 8, 9, 10, 12, 14, 15, 16, 20]
        self.assertEqual(rules.great_days(v), 3)
        self.assertEqual(rules.top_of_range(v), 16)
        day = Day(TODAY, -3, 1.5, 1.5, v)
        self.assertTrue(day.often_great)                       # 3 of 10
        self.assertFalse(Day(TODAY, -3, 1.5, 1.5, v[:8]).often_great)   # 1 of 8

    def test_quality(self):
        self.assertEqual([rules.quality(p) for p in (None, 10, 35, 59, 60)], ['poor', 'poor', 'fair', 'fair', 'good'])

    def test_conditions_need_all_three_days(self):
        daily = {TODAY: (1, 2), TODAY - timedelta(1): (2, 3), TODAY - timedelta(2): (3, 4)}
        self.assertEqual(rules.conditions(daily, TODAY), (2, 3, 2))
        self.assertIsNone(rules.conditions(daily, TODAY + timedelta(1)))

    def test_big_swell_arriving_on_the_day_counts_as_big(self):
        self.assertEqual(rules.group(-3, 1.5, 1.8), ('easterly', 'small'))
        self.assertEqual(rules.group(-3, 1.5, 2.7), ('easterly', 'big'))
        self.assertTrue(rules.arriving(1.5, 2.7))
        self.assertFalse(rules.arriving(2.6, 2.7))   # already big: nothing new arriving
        self.assertFalse(rules.arriving(2.48, 2.5))  # big today, but it has been about that for days


def hourly(days, **columns):
    """A fake Open-Meteo 'hourly' block: each column repeats one value per day for 24 hours."""
    times = [f'{d.isoformat()}T{h:02d}:00' for d in days for h in range(24)]
    return {'time': times, **{k: [v for v in vals for _ in range(24)] for k, vals in columns.items()}}


class SourcesTest(TestCase):
    def test_daily_means_and_easterly_sign(self):
        days = [TODAY, TODAY + timedelta(1)]
        wind = hourly(days, wind_speed_10m=[5, 4], wind_direction_10m=[90, 270])   # from east, then west
        swell = hourly(days, wave_height=[1.5, 2.5])
        responses = [mock.Mock(json=lambda w=wind: {'hourly': w}), mock.Mock(json=lambda s=swell: {'hourly': s})]
        with mock.patch.object(sources.requests, 'get', side_effect=responses):
            daily = sources.forecast()
        self.assertAlmostEqual(daily[TODAY][0], -5)          # easterly is negative
        self.assertAlmostEqual(daily[TODAY + timedelta(1)][0], 4)
        self.assertEqual(daily[TODAY][1], 1.5)

    def test_willyweather_daily_means(self):
        entries = lambda **e: [{'dateTime': f'2026-12-05 {h:02d}:00:00', **e} for h in range(24)]
        response = {'forecasts': {'wind': {'days': [{'entries': entries(speed=18.0, direction=90)}]},
                                  'swell': {'days': [{'entries': entries(height=1.9)}]}}}
        self.assertAlmostEqual(sources.willyweather(response)[TODAY][0], -5)      # 18 km/h from the east
        self.assertAlmostEqual(sources.willyweather(response)[TODAY][1], 1.9)

    def test_days_with_missing_hours_are_dropped(self):
        self.assertEqual(sources._daily_mean(['2026-12-05T00:00'] * 10, [1] * 10), {})


def make_reports(visibilities, when, site='NMF'):
    user = User.objects.get_or_create(username='diver')[0]
    for v in visibilities:
        Report.objects.create(site_id=site, date=datetime(when.year, when.month, when.day, 9, tzinfo=PERTH),
                              visibility=v, user=user)


class OutlookTest(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        # Every test here runs on 5 Dec 2026, and none may reach the network.
        for patcher in (mock.patch.object(timezone, 'localdate', return_value=TODAY),
                        mock.patch.object(sources.requests, 'get', side_effect=AssertionError('no network in tests'))):
            patcher.start()
            self.addCleanup(patcher.stop)
        region = Region.objects.create(slug='perth', name='Perth', date_added=TODAY,
                                       location={'type': 'Polygon', 'coordinates': [[[115, -32], [116, -32], [116, -31], [115, -32]]]})
        for slug in ('NMF', 'PRT', 'FRE', 'SCR', 'RNN', 'XYZ'):
            Site.objects.create(slug=slug, name=slug, date_added=TODAY, region1=region,
                                location={'type': 'Point', 'coordinates': [115.74, -32.05]})
        # A month of history: easterlies with small swell. The forecast reads 0.5 m high.
        past = [TODAY - timedelta(k) for k in range(1, 31)]
        store(Conditions.HISTORY, {d: (-3.0, 1.5) for d in past})
        store(Conditions.FORECAST, {d: (-3.0, 2.0) for d in past + [TODAY + timedelta(k) for k in range(7)]})
        make_reports([12, 10, 9, 5], TODAY - timedelta(10))      # good days, at the river mouth
        make_reports([2], TODAY - timedelta(10), site='RNN')     # Rottnest: its own water body

    def test_offset(self):
        history, forecast = {TODAY: (0, 1)}, {TODAY: (1, 1.5)}
        self.assertIsNone(offset(history, forecast))
        self.assertEqual(offset(history, forecast, min_days=1), (1, 0.5))

    def test_past_reports_are_per_water_body(self):
        history = {c.date: (c.wind, c.swell) for c in Conditions.objects.filter(source=Conditions.HISTORY)}
        self.assertEqual(past_reports(history), {('easterly', 'small'): [12, 10, 9, 5]})
        self.assertEqual(past_reports(history, sites=rules.WATER_BODIES['Rottnest and the islands']),
                         {('easterly', 'small'): [2]})

    def test_past_reports_are_scaled_to_the_site(self):
        history = {c.date: (c.wind, c.swell) for c in Conditions.objects.filter(source=Conditions.HISTORY)}
        make_reports([4] * 10, TODAY - timedelta(12), site='PRT')    # Port Beach usually sees 4 m
        make_reports([8] * 10, TODAY - timedelta(12), site='FRE')    # South Fremantle usually sees 8 m
        reports = past_reports(history, scale_to='FRE')[('easterly', 'small')]
        self.assertEqual([round(v, 6) for v in reports].count(8), 20)                    # Port Beach's 4 m reads as 8 m here
        self.assertEqual(sorted(past_reports(history, scale_to='SCR')[('easterly', 'small')])[:10], [4] * 10)  # too few: unscaled

    def test_every_site_has_at_most_one_water_body(self):
        sites = [s for group in rules.WATER_BODIES.values() for s in group]
        self.assertEqual(len(sites), len(set(sites)))
        self.assertIsNone(rules.water_body('XYZ'))

    def test_week_is_calibrated_to_history(self):
        with mock.patch.object(timezone, 'localdate', return_value=TODAY):
            outlook = week()
        self.assertEqual(len(outlook.days), 7)
        self.assertAlmostEqual(outlook.days[0].swell, 1.5)        # 2.0 forecast minus 0.5 offset: still small swell
        self.assertEqual(outlook.days[0].good, 75)
        self.assertIsNone(outlook.days[0].range)                 # 4 reports: too few for a range
        self.assertEqual(outlook.headline, 'Good all week')

    def test_headline_names_the_best_days_and_their_range(self):
        fair = [2, 4, 5, 6, 8, 9, 10, 12]          # 4 of 8 were 8 m+
        good = [6, 8, 9, 10, 12, 14, 15, 20]       # 7 of 8
        days = [Day(TODAY + timedelta(k), 0, 1, 1, good if k in (2, 3) else fair) for k in range(7)]
        self.assertEqual(Week(days, timezone.now()).headline,
                         'Best: Mon–Tue. Expect 9–14 m, and 1 in 4 days like this were 15 m+')
        days[0].visibilities = good
        self.assertEqual(Week(days, timezone.now()).headline,
                         'Best: today, Mon, Tue. Expect 9–14 m, and 1 in 4 days like this were 15 m+')

    def test_rough_days_are_never_suggested(self):
        good = [6, 8, 9, 10, 12, 14, 15, 20]
        fair = [2, 4, 5, 6, 8, 9, 10, 12]
        days = [Day(TODAY + timedelta(k), 0, 1, 1, good if k in (2, 3) else fair, rough=k == 2) for k in range(7)]
        self.assertEqual(Week(days, timezone.now()).headline, 'Best: Tue. Expect 9–14 m, and 1 in 4 days like this were 15 m+')
        for d in days:
            d.rough = True
        self.assertEqual(Week(days, timezone.now()).headline, 'Rough all week: check the wind and swell')

    def test_short_weather_week_keeps_visibility_without_recommending_missing_day(self):
        flags = {(TODAY + timedelta(k)).isoformat(): False for k in range(6)}
        result = week(today=TODAY, rough=flags)
        self.assertEqual(len(result.best), 6)
        self.assertEqual(len(result.days), 7)
        self.assertIsNone(result.days[-1].rough)
        self.assertNotIn(result.days[-1], result.best)
        self.assertEqual(result.days[-1].reports, 4)

    def test_no_outlook_when_forecast_is_stale(self):
        Conditions.objects.filter(source=Conditions.FORECAST).update(updated=timezone.now() - timedelta(days=2))
        self.assertIsNone(week(today=TODAY))

    def test_no_outlook_without_history_to_check_against(self):
        Conditions.objects.filter(source=Conditions.HISTORY).delete()
        self.assertIsNone(week(today=TODAY))

    def test_json_for_the_graph(self):
        with mock.patch.object(timezone, 'localdate', return_value=TODAY):
            data = self.client.get('/outlook/NMF.json').json()
        self.assertIn('incomplete weather', data['headline'])
        self.assertEqual(len(data['days']), 7)
        self.assertEqual(data['days'][0]['counts'], [0, 1, 3, 0])
        self.assertIsNone(data['days'][0]['rough'])
        self.assertEqual(self.client.get('/outlook/XYZ.json')['X-Outlook'], 'no-rule')
        with mock.patch.object(timezone, 'localdate', return_value=TODAY):
            data = self.client.get('/outlook/RNN.json').json()
        self.assertEqual(data['place'], 'Rottnest and the islands')
        self.assertEqual(data['days'][0]['counts'], [1, 0, 0, 0])

    def test_refresh_only_when_stale_and_keep_data_on_failure(self):
        with mock.patch.object(sources, 'forecast') as forecast, mock.patch.object(sources, 'era5') as era5:
            refresh_if_stale()                                   # everything is fresh
            forecast.assert_not_called(); era5.assert_not_called()
            Conditions.objects.update(updated=timezone.now() - timedelta(days=2))
            forecast.side_effect = sources.requests.ConnectionError('offline')
            era5.return_value = {}
            refresh_if_stale()                                   # stale: tries, fails, keeps what it had
            forecast.assert_called_once()
            refresh_if_stale()                                   # and waits before trying again
            forecast.assert_called_once()
        self.assertTrue(Conditions.objects.filter(source=Conditions.FORECAST).exists())

    def test_site_page_shows_the_outlook_by_default(self):
        from weather.models import SiteWeather
        SiteWeather.objects.create(site_id='NMF', slug='nmf')
        SiteWeather.objects.create(site_id='XYZ', slug='xyz')
        self.assertNotContains(self.client.get('/XYZ'), 'drawOutlook')
        self.assertContains(self.client.get('/NMF'), 'drawOutlook')
        self.assertContains(self.client.get('/NMF?outlook=1'), 'drawOutlook')

    def test_history_ships_with_the_code(self):
        self.assertGreater(Conditions.objects.filter(source=Conditions.HISTORY, date__lt=date(2026, 11, 1)).count(), 2500)

    def test_willyweather_is_archived_for_north_mole_only(self):
        with mock.patch.object(sources, 'willyweather', return_value={TODAY: (1.0, 1.9)}):
            archive_willyweather('RNN', {})
            archive_willyweather('NMF', {})
        self.assertEqual(list(Conditions.objects.filter(source=Conditions.WILLYWEATHER).values_list('swell', flat=True)), [1.9])
        with mock.patch.object(sources, 'willyweather', side_effect=KeyError('forecasts')):
            archive_willyweather('NMF', {})      # a bad response is logged, never raised

    def test_outlook_never_breaks_the_page(self):
        with mock.patch('outlook.views.week', side_effect=RuntimeError('no table')):
            self.assertEqual(self.client.get('/outlook/NMF.json')['X-Outlook'], 'error')

    def test_switch_hides_the_outlook_everywhere(self):
        from weather.models import SiteWeather
        from .models import Switch
        SiteWeather.objects.create(site_id='NMF', slug='nmf')
        self.assertEqual(self.client.get('/outlook/NMF.json').status_code, 200)
        Switch.objects.update(show_outlook=False)
        for path in ('/guide', '/NMF', '/NMF?outlook=1'):
            self.assertNotContains(self.client.get(path), 'drawOutlook')
        self.assertEqual(self.client.get('/outlook/NMF.json')['X-Outlook'], 'off')
        self.assertNotContains(self.client.get('/sites_weather/nmf/edit/?outlook=1'), 'Days like this')

    def test_weather_details_page(self):
        from weather.models import SiteWeather
        SiteWeather.objects.create(site_id='NMF', slug='nmf')
        SiteWeather.objects.create(site_id='RNN', slug='rnn')
        with mock.patch.object(timezone, 'localdate', return_value=TODAY):
            page = self.client.get('/sites_weather/nmf/edit/?outlook=1')
        self.assertContains(page, 'Days like this')
        self.assertNotContains(self.client.get('/sites_weather/nmf/edit/'), 'Days like this')   # public view
        self.assertContains(page, 'Easterlies, small swell')
        with mock.patch.object(timezone, 'localdate', return_value=TODAY):
            self.assertContains(self.client.get('/sites_weather/rnn/edit/?outlook=1'), 'Every past report in Rottnest')
