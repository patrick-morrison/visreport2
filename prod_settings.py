from visreport2.settings import *
DEBUG = False
ALLOWED_HOSTS = ['vis.report']
CSRF_TRUSTED_ORIGINS = ['https://vis.report']
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO','https')
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
TIME_ZONE = 'Australia/Perth'
if 'whitenoise.middleware.WhiteNoiseMiddleware' not in MIDDLEWARE:
    MIDDLEWARE.insert(1,'whitenoise.middleware.WhiteNoiseMiddleware')
if not DEVELOPMENT_MODE:
    SECRET_KEY = os.environ['DJANGO_SECRET_KEY']
    if not (len(SECRET_KEY)>=50 and DATABASES['default']['HOST']=='db' and WEATHER_API and RECAPTCHA_PRIVATE_KEY and RECAPTCHA_PUBLIC_KEY and EMAIL_BACKEND=='anymail.backends.resend.EmailBackend'):
        raise RuntimeError('Incomplete production settings')
