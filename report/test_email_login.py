from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from .email_login import _signer


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class EmailLoginTests(TestCase):
    email = 'diver@example.org'

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user('diver', self.email, 'original')
        self.enterContext(patch('report.email_login._mailer.submit', side_effect=lambda f, *a: f(*a)))

    def request_email(self, address=None):
        return self.client.post(reverse('email_login'), {'email': address or self.email}, secure=True)

    def links(self):
        lines = mail.outbox[0].body.splitlines()
        return {lines[i-1]: urlsplit(line).path for i, line in enumerate(lines)
                if line.startswith('https://testserver/')}

    def test_shared_inbox_and_single_use(self):
        other = User.objects.create_user('buddy', self.email.upper(), 'different')
        self.request_email(self.email.upper())
        self.assertEqual(len(mail.outbox), 1)
        links = self.links()
        self.assertEqual(set(links), {'diver', 'buddy'})
        for user in [other, self.user]:
            link = links[user.username]
            browser = Client(enforce_csrf_checks=True)
            first = browser.get(link, secure=True)
            self.assertEqual(first['Referrer-Policy'], 'no-referrer')
            clean = first.url
            self.assertNotIn('login:', clean)
            page = browser.get(clean, secure=True)
            self.assertNotContains(page, 'umami.padmorrison.com')
            self.assertContains(page, 'navbar-brand')
            self.assertContains(page, user.username)
            self.assertEqual(page['Referrer-Policy'], 'same-origin')
            self.assertIn('no-store', page['Cache-Control'])
            self.assertNotIn('_auth_user_id', browser.session)
            self.assertEqual(browser.post(clean, secure=True, HTTP_ORIGIN='https://testserver').status_code, 403)
            result = browser.post(clean, {'csrfmiddlewaretoken': browser.cookies['csrftoken'].value},
                                  secure=True, HTTP_ORIGIN='https://testserver')
            self.assertRedirects(result, '/', fetch_redirect_response=False)
            self.assertEqual(browser.session['_auth_user_id'], str(user.pk))
            self.assertContains(browser.get('/'), "window.trackNavigation?.('login_email_success')")
            self.assertContains(self.client.get(link, follow=True), 'already used')
            self.assertNotIn('_auth_user_id', self.client.session)

    def test_generic_response_and_cooldown(self):
        unknown = self.request_email('unknown@example.org')
        self.assertEqual(len(mail.outbox), 0)
        for response in [unknown, self.request_email(), self.request_email(self.email.upper())]:
            self.assertContains(response, 'Check your email')
            self.assertNotContains(response, self.email)
        self.assertEqual(len(mail.outbox), 1)

    def test_ineligible_accounts(self):
        User.objects.create_user('disabled', self.email, 'test', is_active=False)
        User.objects.create_user('staff', self.email, 'test', is_staff=True)
        User.objects.create_user('unusable', self.email)
        self.request_email()
        self.assertEqual(set(self.links()), {'diver'})

    def test_changed_or_expired_link(self):
        with patch('django.core.signing.time.time', return_value=1000000000):
            self.request_email()
        link = self.links()['diver']
        self.assertContains(self.client.get(link, follow=True), 'expired')
        with patch('django.core.signing.time.time', return_value=1000000010):
            self.assertContains(self.client.get(link.replace('login:', 'wrong:'), follow=True), 'invalid')
            for field, value in [('email', 'new@example.org'), ('password', 'changed'),
                                 ('is_active', False), ('is_staff', True)]:
                User.objects.filter(pk=self.user.pk).update(**{field: value})
                self.assertContains(self.client.get(link, follow=True), 'invalid')
                self.user.save()
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_return_to_site_after_login(self):
        destination = '/NMF#reports'
        page = self.client.get(reverse('login'), {'next': destination})
        self.assertContains(page, 'name="next" value="/NMF#reports"', count=2)
        self.client.post(reverse('email_login'), {'email': self.email, 'next': destination}, secure=True)
        clean = self.client.get(self.links()['diver']).url
        self.assertRedirects(self.client.post(clean), destination, fetch_redirect_response=False)
        response = Client().post(reverse('login'), {'username': 'diver', 'password': 'original',
                                                   'next': destination})
        self.assertRedirects(response, destination, fetch_redirect_response=False)

    def test_password_outcomes(self):
        invalid = self.client.post(reverse('login'), {'username': 'diver', 'password': 'wrong'})
        self.assertContains(invalid, "window.trackNavigation?.('login_password_invalid')")
        result = self.client.post(reverse('login'), {'username': 'diver', 'password': 'original'}, follow=True)
        self.assertContains(result, "window.trackNavigation?.('login_password_success')", count=1)
        self.assertNotContains(self.client.get('/'), "window.trackNavigation?.('login_password_success')")

    def test_password_login_still_works_and_revokes_link(self):
        self.request_email()
        self.assertContains(self.client.get(reverse('login')), 'Email me a login link')
        result = self.client.post(reverse('login'), {'username': 'DIVER', 'password': 'original'})
        self.assertRedirects(result, '/', fetch_redirect_response=False)
        self.assertContains(Client().get(self.links()['diver'], follow=True), 'invalid')


class ConcurrentLoginTests(TransactionTestCase):
    def test_simultaneous_confirmation(self):
        if connection.vendor != 'postgresql':
            self.skipTest('Requires PostgreSQL row locks')
        user = User.objects.create_user('buddy', 'buddy@example.org', 'original')
        url = reverse('email_confirm', args=[user.pk, _signer(user).sign('login')])
        ready = Barrier(2)

        def redeem():
            try:
                browser = Client()
                clean = browser.get(url).url
                ready.wait(timeout=5)
                return browser.post(clean).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(redeem) for _ in range(2)]
            self.assertEqual(sorted(task.result() for task in results), [200, 302])
