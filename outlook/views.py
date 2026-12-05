from django.http import HttpResponse, JsonResponse

from . import rules
from .outlook import week


def outlook_json(request, slug):
    """The week ahead for the site's weather graph, or 204 if there is nothing to show
    (a site without a rule, or a forecast that is stale or can't be checked)."""
    outlook = week() if slug in rules.RIVER_MOUTH else None
    if outlook is None:
        return HttpResponse(status=204)
    return JsonResponse(outlook.as_dict())
