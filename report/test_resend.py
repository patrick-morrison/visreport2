import json
import re
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from requests import Response

from visreport2.resend import resend_settings

CONFIG = {
    'RESEND_FROM_EMAIL': 'noreply@mail.example.org',
    'RESEND_REPLY_TO': 'contact@example.org',
    'RESEND_API_KEY': 'test-only',
}


@override_settings(**resend_settings(CONFIG), ALLOWED_HOSTS=['example.org'])
class ResendTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('test-diver', 'diver@example.org', 'initial-test-password')
        self.client.defaults['HTTP_HOST'] = 'example.org'

    def reset(self, email):
        return self.client.post('/accounts/password_reset/', {'email': email}, secure=True)

    def test_requires_credentials_and_valid_addresses(self):
        for key in CONFIG:
            with self.assertRaises(ImproperlyConfigured):
                resend_settings({**CONFIG, key: ''})
        with self.assertRaises(ImproperlyConfigured):
            resend_settings({**CONFIG, 'RESEND_REPLY_TO': 'invalid'})

    @patch('requests.Session.send')
    def test_reset_message_and_one_time_link(self, send):
        result = Response()
        result.status_code = 200
        result._content = b'{"id":"synthetic-message"}'
        send.return_value = result
        self.assertEqual(self.reset(self.user.email).status_code, 302)
        send.assert_called_once()
        request = send.call_args.args[0]
        self.assertEqual(request.url, 'https://api.resend.com/emails')
        self.assertEqual(request.method, 'POST')
        self.assertEqual(request.headers['Authorization'], 'Bearer test-only')
        self.assertEqual(send.call_args.kwargs['timeout'], 10)
        message = json.loads(request.body)
        self.assertEqual(message['from'], 'Vis Report <noreply@mail.example.org>')
        self.assertEqual(message['to'], [self.user.email])
        self.assertIn(CONFIG['RESEND_REPLY_TO'], message['reply_to'])
        link = re.search(r'https://example.org(/accounts/reset/[^\s]+)', message['text'])[1]
        landing = self.client.get(link, secure=True)
        self.assertEqual(landing.status_code, 302)
        new = 'new-password-for-unit-test-only!'
        response = self.client.post(landing.url, {'new_password1': new, 'new_password2': new}, secure=True)
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new))
        self.assertFalse(self.client.get(link, secure=True).context['validlink'])

    @patch('requests.Session.send')
    def test_unknown_address_does_not_send(self, send):
        self.assertEqual(self.reset('missing@example.org').status_code, 302)
        send.assert_not_called()

    @patch('requests.Session.send')
    def test_rejection_preserves_generic_response(self, send):
        result = Response()
        result.status_code = 403
        result._content = b'{"message":"Denied"}'
        send.return_value = result
        with self.assertLogs('django.contrib.auth', level='ERROR') as logs:
            response = self.reset(self.user.email)
        self.assertEqual(response.url, self.reset('missing@example.org').url)
        self.assertNotIn('/accounts/reset/', str(logs.output))
        self.assertNotIn('test-only', str(logs.output))
        send.assert_called_once()
