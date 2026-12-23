import logging

from django.http import HttpResponse, JsonResponse

from weather.models import SiteWeather
from weather.scores import daily_roughness, scored_hours
from . import rules
from .models import Switch
from .outlook import refresh_if_stale, week

logger = logging.getLogger(__name__)


def rough_days_for(slug):
    """Days the site's own weather graph rates bad for diving; none if it has no forecast yet."""
    try:
        return daily_roughness(scored_hours(SiteWeather.objects.get(site=slug)))
    except SiteWeather.DoesNotExist:
        return {}
    except (KeyError, TypeError, ValueError, AttributeError):
        logger.warning('No usable weather scores for %s', slug)
        return {}


def outlook_json(request, slug):
    """The week ahead for the site's weather graph, or 204 if there is nothing to show.

    A 204 says why in its X-Outlook header: no-rule (not a river-mouth site), off (switched off in the
    admin), not-ready (no fresh, checkable forecast yet) or error (logged).
    """
    if rules.water_body(slug) is None:
        return _nothing('no-rule')
    try:
        if not Switch.is_on():
            return _nothing('off')
        refresh_if_stale()
        outlook = week(rough=rough_days_for(slug), site=slug)
    except Exception:   # e.g. before the migration has run: no outlook, and nothing else breaks
        logger.exception('Outlook unavailable')
        return _nothing('error')
    if outlook is None:
        return _nothing('not-ready')
    return JsonResponse(outlook.as_dict())


def _nothing(reason):
    response = HttpResponse(status=204)
    response['X-Outlook'] = reason
    return response
