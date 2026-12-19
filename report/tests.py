from datetime import date, datetime, timezone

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

    def queries(self, page):
        with CaptureQueriesContext(connection) as q:
            self.assertEqual(self.client.get(page).status_code, 200)
        return len(q)

    def test_list_does_not_query_per_report(self):
        self.assertLess(self.queries('/list'), 10)

    def test_site_page_does_not_query_per_report(self):
        self.assertLess(self.queries('/NMF'), 15)


class GuideTest(TestCase):
    def test_no_reports_this_week_invites_one(self):
        page = self.client.get('/guide').content.decode()
        self.assertIn('No reports this week.', page)
        self.assertIn('Log in to make one.</a>', page)
        User.objects.create_user('diver', password='a-long-test-password-1')
        self.client.login(username='diver', password='a-long-test-password-1')
        self.assertIn('Please make one!</a>', self.client.get('/guide').content.decode())
