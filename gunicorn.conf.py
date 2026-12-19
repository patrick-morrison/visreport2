"""Gunicorn settings, read automatically when gunicorn starts in this folder.

Runs the database migrations once as the site starts, before it serves anything, so every deploy brings
the database up to date. If a migration fails, the error is logged and the site starts anyway.
"""
import os


def on_starting(server):
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'visreport2.settings')
    try:
        import django
        from django.core.management import call_command
        django.setup()
        call_command('migrate', interactive=False, verbosity=1)
    except Exception:
        server.log.exception('Migrations did not run; starting the site anyway')
