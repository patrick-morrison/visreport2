"""Opt-in transactional mail settings. Never embed credentials in the image."""
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import validate_email


def resend_settings(env):
    def required(name):
        value = env.get(name, '').strip()
        if not value:
            raise ImproperlyConfigured(f'{name} is required for Resend')
        return value

    sender = required('RESEND_FROM_EMAIL')
    reply = required('RESEND_REPLY_TO')
    try:
        validate_email(sender)
        validate_email(reply)
    except ValidationError:
        raise ImproperlyConfigured('Resend requires plain sender and reply email addresses') from None

    return {
        'EMAIL_BACKEND': 'anymail.backends.resend.EmailBackend',
        'DEFAULT_FROM_EMAIL': f'Vis Report <{sender}>',
        'ANYMAIL': {
            'RESEND_API_KEY': required('RESEND_API_KEY'),
            'REQUESTS_TIMEOUT': 10,
            'RESEND_SEND_DEFAULTS': {'reply_to': [reply]},
        },
    }
