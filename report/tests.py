from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from .models import Region, Report, Site


class ReportPagesTest(TestCase):
    """The report lists fetch each report's site and user with the reports, not one by one."""

    def setUp(self):
        region = Region.objects.create(slug='perth', name='Perth', date_added=date(2020, 1, 1),
                                       location={'type': 'Polygon', 'coordinates': [[[115, -32], [116, -32], [116, -31], [115, -32]]]})
        for slug in ('NMF', 'RNN'):
            Site.objects.create(slug=slug, name=slug, date_added=date(2020, 1, 1), region1=region,
                                location={'type': 'Point', 'coordinates': [115.74, -32.05]})
        for k in range(30):
            user = User.objects.create(username=f'diver{k}')
            Report.objects.create(site_id='NMF' if k % 2 else 'RNN', user=user, visibility=5,
                                  date=datetime(2026, 12, 1 + k % 28, 9, tzinfo=timezone.utc))

    def test_report_outcomes(self):
        data = {'date_0': str(date.today()), 'date_1': '08', 'conditions': 'Fair', 'visibility': '26'}
        expired = self.client.post('/NMF', data, follow=True)
        self.assertContains(expired, "window.trackNavigation?.('report_login_required')")
        self.client.force_login(User.objects.first())
        invalid = self.client.post('/NMF', data)
        self.assertContains(invalid, "window.trackNavigation?.('report_invalid')")
        self.assertContains(invalid, 'Report not saved')
        self.assertEqual(Report.objects.count(), 30)
        saved = self.client.post('/NMF', {**data, 'visibility': '10'}, follow=True)
        self.assertContains(saved, "window.trackNavigation?.('report_saved')", count=1)
        self.assertEqual(Report.objects.count(), 31)
        self.assertNotContains(self.client.get('/NMF'), "window.trackNavigation?.('report_saved')")

    def queries(self, page):
        with CaptureQueriesContext(connection) as q:
            self.assertEqual(self.client.get(page).status_code, 200)
        return len(q)

    def test_list_does_not_query_per_report(self):
        self.assertLess(self.queries('/list'), 10)

    def test_report_pages_handle_tied_dates(self):
        sample = Report.objects.first()
        Report.objects.bulk_create([
            Report(site=sample.site, user=sample.user, date=sample.date, visibility=5)
            for _ in range(75)
        ])
        first = self.client.get('/list')
        last = self.client.get('/list?page=2')
        self.assertContains(first, 'All 105 reports')
        self.assertContains(first, 'js/report-scroll.js')
        self.assertNotContains(last, 'js/report-scroll.js')
        self.assertContains(first, 'id="report-', count=101)  # 100 rows plus status
        self.assertContains(first, 'href="?page=2"')
        self.assertContains(last, 'href="?page=1"')
        ids = [r.pk for page in (first, last) for r in page.context['object_list']]
        self.assertEqual(len(first.context['object_list']), 100)
        self.assertEqual(ids, list(Report.objects.order_by('-date', '-pk').values_list('pk', flat=True)))
        self.assertEqual(self.client.get('/list?page=3').status_code, 404)

    def test_site_report_prompt(self):
        now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
        reports = Report.objects.filter(site_id='NMF')
        reports.update(date=now - timedelta(days=7))
        with patch('report.views.timezone.now', return_value=now):
            page = self.client.get('/NMF')
            self.assertContains(page, 'No reports here in the last 7 days.')
            self.assertContains(page, 'nearly 1,000 people', count=1)
            self.assertContains(page, '/accounts/login/?next=/NMF%23reports')
            self.client.force_login(User.objects.first())
            page = self.client.get('/NMF')
            self.assertContains(page, 'At the height of summer')
            self.assertNotContains(page, 'Log in to add a report')
            reports.update(date=now - timedelta(days=7, seconds=-1))
            recent = self.client.get('/NMF')
            self.assertNotContains(recent, 'At the height of summer')
            self.assertNotContains(recent, 'nearly 1,000 people')
            reports.delete()
            self.assertContains(self.client.get('/NMF'), 'No reports here yet.')

    def test_site_page_does_not_query_per_report(self):
        self.assertLess(self.queries('/NMF'), 15)


class GuideTest(TestCase):
    def test_guide_shows_mettams_outlook_by_default(self):
        plain = self.client.get('/guide')
        preview = self.client.get('/guide?outlook=1')
        for page in (plain, preview):
            self.assertContains(page, '/sites_weather/met/weather_csv/', count=1)
            self.assertContains(page, 'id="wind_plot"', count=1)
            self.assertContains(page, '/outlook/MET.json', count=1)
            self.assertNotContains(page, 'Better windows at')
            self.assertContains(page, 'var graphHeight = 278')

    def test_no_reports_this_week_invites_one(self):
        page = self.client.get('/guide').content.decode()
        self.assertIn('No reports this week.', page)
        self.assertNotIn('Log in to make your own reports.', page)
        self.assertLess(page.index('Log in to add a report'), page.index('nearly 1,000 people'))
        self.assertIn('nearly 1,000 people', page)
        self.assertIn('Log in to add a report</a>', page)
        User.objects.create_user('diver', password='a-long-test-password-1')
        self.client.login(username='diver', password='a-long-test-password-1')
        self.assertIn('Add a report</a>', self.client.get('/guide').content.decode())
