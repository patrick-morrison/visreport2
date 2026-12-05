"""The river-mouth rule, in plain Python.

Everything a diver sees in the outlook comes from these few lines and from the
site's own reports. No fitted model: each day is put in one of six groups by the
3 days of wind and offshore swell before it, and the outlook shows what divers
reported on past days in the same group.

Analysis and cut-offs: github.com/patrick-morrison/vispredict26 (FINDINGS.md).
Cut-offs were set on ERA5 daily means at 32S 115E (swell) and 32S 115.25E (wind).
"""
import statistics
from datetime import timedelta

# North Mole, Port Beach, South Fremantle and South Cottesloe share one rule.
RIVER_MOUTH = ('NMF', 'PRT', 'FRE', 'SCR')

EASTERLY = -2.0             # 3-day mean east-west wind (m/s) below this = easterly
SWELL_CUTS = (2.12, 2.49)   # 3-day mean offshore swell (m): small | medium | big

# Same colour bands as the report table (table-danger, -warning, -success, -primary).
BANDS = ('under 3 m', '3–7 m', '8–15 m', '16 m+')
GOOD = 8                    # "good" means 8 m or better
GREAT = 15                  # the really good days: 15 m or better


def band(visibility):
    """Index into BANDS for one report, matching the report table's thresholds."""
    if visibility >= 16:
        return 3
    if visibility >= 8:
        return 2
    if visibility >= 3:
        return 1
    return 0


def tally(visibilities):
    """Count reports in each band: [under 3, 3-7, 8-15, 16+]."""
    counts = [0, 0, 0, 0]
    for v in visibilities:
        counts[band(v)] += 1
    return counts


def share_good(counts):
    """Percent of reports 8 m or better, or None with no reports."""
    n = sum(counts)
    return round(100 * (counts[2] + counts[3]) / n) if n else None


def likely_range(visibilities, min_reports=8):
    """The middle half of what divers reported, in whole metres, e.g. (8, 14). None if too few reports."""
    if len(visibilities) < min_reports:
        return None
    low, _, high = statistics.quantiles(visibilities, n=4, method='inclusive')
    return int(low + 0.5), int(high + 0.5)


def great_days(visibilities):
    """How many reports were 15 m or better."""
    return sum(v >= GREAT for v in visibilities)


def top_of_range(visibilities, min_reports=8):
    """What 1 day in 10 beat, in whole metres. None if too few reports."""
    if len(visibilities) < min_reports:
        return None
    return int(statistics.quantiles(visibilities, n=10, method='inclusive')[-1] + 0.5)


def conditions(daily, day):
    """(3-day mean wind, 3-day mean swell, swell on the day) from daily values, or None if a day is missing."""
    rows = [daily.get(day - timedelta(days=k)) for k in range(3)]
    if None in rows:
        return None
    return sum(r[0] for r in rows) / 3, sum(r[1] for r in rows) / 3, rows[0][1]


def group(wind, swell, swell_today=None):
    """The group a day belongs to, e.g. ('easterly', 'small').

    Big swell arriving on the day counts as big, even after calm days: it stirs the water at once.
    """
    small, big = SWELL_CUTS
    if swell_today is not None and swell_today >= big:
        swell = max(swell, big)
    size = 'small' if swell < small else 'medium' if swell < big else 'big'
    return ('easterly' if wind < EASTERLY else 'not easterly', size)


def arriving(swell, swell_today, jump=0.25):
    """True when big swell arrives on the day: big today, and clearly up on the 3 days before."""
    return swell < SWELL_CUTS[1] <= swell_today and swell_today - swell >= jump


def wind_words(wind):
    if wind < EASTERLY:
        return 'easterlies'
    if wind > -EASTERLY:
        return 'westerlies'
    return 'light or mixed winds'


def quality(share):
    """How a day's chance of 8 m+ reads: good (most days were), fair (about half), poor."""
    if share is None or share < 35:
        return 'poor'
    return 'good' if share >= 60 else 'fair'
