"""Three account tabs. Only the active tab is a device preference."""
import re

from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse

from weather.models import SiteWeather
from .models import GuidePreferences


def available():
    return SiteWeather.objects.exclude(site__region1_id='newcastle')


def choices():
    sites = {code: {'name': name, 'weather': slug} for code, name, slug in
             available().order_by('site__name').values_list('site_id', 'site__name', 'slug')}
    sites.setdefault('MET', {'name': 'Mettams Pool', 'weather': 'met'})
    sites.setdefault('CMT', {'name': 'Coogee Maritime Trail (Omeo Shipwreck)', 'weather': 'cmt'})
    return sites


def tabs(user, sites):
    saved = []
    if user.is_authenticated:
        saved = GuidePreferences.objects.filter(user=user).values_list('sites', flat=True).first() or []
    return [code for code in saved if code in sites] or ['MET', 'CMT']


def intent(path):
    # Never accept an arbitrary return URL or perform a write on GET.
    match = re.fullmatch(r'/guide[?]save=([-a-zA-Z0-9_]{1,3})[.]([-a-zA-Z0-9_]{1,3})', path or '')
    return match.groups() if match else None


def report_target(path):
    if re.fullmatch(r'/[-a-zA-Z0-9_]{1,3}#reports', path or ''):
        return path


def label(change):
    if change:
        return available().filter(site_id=change[1]).values_list('site__name', flat=True).first()


@transaction.atomic
def save(user, change):
    old, code = change
    sites = choices()
    if code not in sites:
        return None
    prefs, _ = GuidePreferences.objects.select_for_update().get_or_create(user=user)
    current = [key for key in prefs.sites if key in sites] or ['MET', 'CMT']
    if code not in current:
        if old in current:
            current[current.index(old)] = code
        elif len(current) < 3:
            current.append(code)
        else:
            # A returning account may already have all three slots in use.
            return None
        prefs.sites = current
        prefs.save(update_fields=['sites'])
    return current


def after_login(request, change):
    saved = save(request.user, change)
    request.session['guide_selection'] = {'site': change[1], 'saved': bool(saved)}
    return redirect(reverse('guide'))
