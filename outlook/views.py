from django.http import HttpResponse
from django.shortcuts import render

from . import rules
from .outlook import week


def outlook_block(request, slug):
    """The outlook as an HTML fragment, loaded into the site page after it renders.

    204 (nothing to show) for sites without a rule, or when the forecast is stale.
    """
    outlook = week() if slug in rules.RIVER_MOUTH else None
    if outlook is None:
        return HttpResponse(status=204)
    return render(request, 'outlook/week.html', {'week': outlook})
