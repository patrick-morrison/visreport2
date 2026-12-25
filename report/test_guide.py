from datetime import date
from unittest.mock import patch
from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from weather.models import SiteWeather
from .models import GuidePreferences, Region, Site


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class GuideTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('diver', 'diver@example.org', 'original')
        region = Region.objects.create(slug='perth', name='Perth', date_added=date.today(),
                                       location={'type': 'Polygon', 'coordinates': []})
        for slug in ('MET', 'CMT', 'WOO', 'PPR', 'SCR', 'KGT'):
            site = Site.objects.create(slug=slug, region1=region, name=slug, date_added=date.today(),
                                       location={'type': 'Point', 'coordinates': [115, -32]})
            SiteWeather.objects.create(site=site, slug=slug.lower())

    def test_saved_forecast_and_search_are_in_page(self):
        from django.utils import timezone
        from weather.tests import forecast
        GuidePreferences.objects.create(user=self.user, sites=['MET', 'CMT', 'WOO'])
        SiteWeather.objects.filter(site_id='WOO').update(
            weather=forecast(48, lambda h: (10, 90), lambda h: 1.2), weather_updated=timezone.now())
        self.assertEqual(self.client.get('/guide').context['guide_options']['forecasts'], {})
        self.client.force_login(self.user)
        page = self.client.get('/guide')
        self.assertContains(page, 'value="SCR"')
        charts = page.context['guide_options']['forecasts']
        self.assertEqual(list(charts), ['WOO'])
        self.assertEqual(len(charts['WOO'].splitlines()), 49)

    def test_exposed_site_conditions(self):
        from .guide_sites import conditions
        wind = 'angle,wind,score\n' + ''.join(
            f'{angle},{speed},{0 if speed < 10 else 2}\n'
            for angle in range(0, 360, 45) for speed in (0, 5, 10, 15))
        self.assertEqual(conditions('KXI', 'K XI Submarine wreck', '1.2', wind),
                         'K XI needs swell of 1.2 m or less and light winds.')

    def test_save_from_site(self):
        self.assertContains(self.client.get('/WOO'), 'Save to guide')
        def add(code):
            return self.client.post('/guide', {'add_site': code}, follow=True).context['guide_options']
        self.assertEqual(add('WOO')['selection']['site'], 'WOO')
        self.assertFalse(GuidePreferences.objects.exists())
        self.client.force_login(self.user)
        self.assertEqual(add('WOO')['tabs'], ['MET', 'CMT', 'WOO'])
        self.assertTrue(add('WOO')['selection']['saved'])
        self.assertFalse(add('SCR')['selection']['saved'])
        self.assertEqual(GuidePreferences.objects.get().sites, ['MET', 'CMT', 'WOO'])
        self.assertEqual(self.client.post('/guide', {'add_site': 'XXX'}).status_code, 400)

    def test_password_returns_to_guide_once(self):
        change = '/guide?save=add.WOO'
        login = self.client.get('/accounts/login/', {'next': change})
        self.assertContains(login, 'name="next" value="/guide?save=add.WOO"', count=2)
        self.assertContains(login, 'save <strong>WOO</strong>')
        self.assertFalse(GuidePreferences.objects.exists())
        response = self.client.post('/accounts/login/', {
            'username': 'diver', 'password': 'original', 'next': change}, follow=True)
        self.assertRedirects(response, '/guide')
        options = response.context['guide_options']
        self.assertEqual(options['tabs'], ['MET', 'CMT', 'WOO'])
        self.assertEqual(options['selection'], {'site': 'WOO', 'saved': True})
        self.assertIsNone(self.client.get('/guide').context['guide_options']['selection'])

    def test_email_on_another_device(self):
        cache.clear()
        self.addCleanup(cache.clear)
        with patch('report.email_login._mailer.submit', side_effect=lambda f, *args: f(*args)):
            self.client.post('/accounts/email/', {'email': self.user.email, 'next': '/guide?save=MET.PPR'}, secure=True)
        path = urlsplit(next(line for line in mail.outbox[0].body.splitlines() if line.startswith('https://'))).path
        other = Client(enforce_csrf_checks=True)
        clean = other.get(path, secure=True).url
        self.assertContains(other.get(clean, secure=True), 'save <strong>PPR</strong>')
        self.assertFalse(GuidePreferences.objects.exists())
        result = other.post(clean, {'csrfmiddlewaretoken': other.cookies['csrftoken'].value},
                            secure=True, HTTP_ORIGIN='https://testserver', follow=True)
        self.assertRedirects(result, '/guide')
        self.assertEqual(result.context['guide_options']['tabs'], ['PPR', 'CMT'])
        self.assertEqual(result.context['guide_options']['selection']['site'], 'PPR')

    def test_all_three_editable_and_private(self):
        self.assertEqual(self.client.post('/guide', {'next': '/guide?save=add.WOO'}).status_code, 401)
        self.client.force_login(self.user)
        for change in ('add.WOO', 'MET.PPR', 'CMT.SCR', 'WOO.KGT'):
            response = self.client.post('/guide', {'next': '/guide?save=' + change})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['tabs'], ['PPR', 'SCR', 'KGT'])
        for change in ('add.MET', 'KGT.XXX', 'KGT.SCR'):
            self.client.post('/guide', {'next': '/guide?save=' + change})
        self.assertEqual(GuidePreferences.objects.get().sites, ['PPR', 'SCR', 'KGT'])
        self.assertEqual(Client().get('/guide').context['guide_options']['tabs'], ['MET', 'CMT'])
        self.assertEqual(self.client.get('/guide?save=KGT.MET').context['guide_options']['tabs'], ['PPR', 'SCR', 'KGT'])

    @patch('report.forms.ReCaptchaField.clean', return_value=True)
    def test_signup_returns_to_original_destination(self, captcha):
        for index, target in enumerate(('/guide?save=add.WOO', '/MET#reports')):
            browser = Client()
            url = '/accounts/signup?next=' + target.replace('#', '%23')
            self.assertContains(browser.get(url), 'autocomplete="email"')
            response = browser.post(url, {
                'username': f'newdiver{index}', 'email': 'new@example.org',
                'password1': 'A-synthetic-test-25', 'password2': 'A-synthetic-test-25',
            })
            self.assertRedirects(response, '/guide' if not index else target, fetch_redirect_response=False)
        self.assertEqual(GuidePreferences.objects.get().sites, ['MET', 'CMT', 'WOO'])

    def test_single_date_time_pair(self):
        self.client.force_login(self.user)
        response = self.client.get('/MET')
        for name in ('date_0','date_1','visibility','conditions','comments'):
            self.assertContains(response, f'name="{name}"', count=1)
