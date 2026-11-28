"""The pooled Red Sea + Hormuz shock series (docs/preregistration-hormuz.md, section 5).

Pooling two Regions can count one market day twice: an article GDELT placed in both Regions, or
two Events (one per Region) on the same trading day. Each comparison needs independent days, so
the rules below make every article and every trading day count once. They use only Event fields
and Jev answers, never prices or returns, so they can't be tuned to a result.

1. One article, one Region. If a source URL is an Event in both Regions, it stays in the Region
   whose box holds the Event's own coordinates; if neither or both do, in the Region listed first
   in POOLED_REGIONS.
2. One trading day, one Event per comparison. All Events of the comparison's types (all three
   first-slice types for H3) are grouped by their day 0 on the trading calendar. The day goes to
   the Region with the most Events that day (the Region the news was mainly about); a tie goes to
   the Region listed first. Within that Region the Event whose feature reads yes or no is
   preferred over one left out (0.3-0.7), then the earliest by (date, id), as in shocks.thin.
3. Then the usual split and spacing (ADR-0031): two groups (yes/no, or Hormuz/Red Sea for H4),
   each thinned to shocks at least 5 trading days apart, per Event type.
"""

from __future__ import annotations

from collections import defaultdict

import pandas as pd

from tremor.events import Event
from tremor.jev import flag
from tremor.shocks import thin
from tremor.taxonomy import Taxonomy, default_taxonomy

POOLED_REGIONS = ("red_sea", "hormuz")  # order is the tie-break: the established slice first


def one_region_per_article(events: list[Event], tax: Taxonomy | None = None) -> list[Event]:
    tax = tax or default_taxonomy()
    by_url: dict[str, list[Event]] = defaultdict(list)
    out = []
    for e in events:
        (by_url[e.source_url].append(e) if e.source_url else out.append(e))
    rank = {r: i for i, r in enumerate(POOLED_REGIONS)}
    for group in by_url.values():
        def key(e: Event):
            inside = (e.lat is not None and e.lon is not None
                      and tax.region(e.region).contains(e.lat, e.lon))
            return (not inside, rank.get(e.region, len(rank)), e.occurred_on, e.id)
        out.append(min(group, key=key))
    return out


def one_event_per_day(events: list[Event], calendar: pd.DatetimeIndex,
                      features: dict[str, dict[str, float]] | None = None,
                      feature: str | None = None) -> list[Event]:
    rank = {r: i for i, r in enumerate(POOLED_REGIONS)}
    by_day: dict[int, list[Event]] = defaultdict(list)
    for e in events:
        by_day[int(calendar.searchsorted(pd.Timestamp(e.occurred_on)))].append(e)
    out = []
    for day in sorted(by_day):
        group = by_day[day]
        counts = defaultdict(int)
        for e in group:
            counts[e.region] += 1
        region = min(counts, key=lambda r: (-counts[r], rank.get(r, len(rank))))
        mine = [e for e in group if e.region == region]
        undecided = (lambda e: flag(features[e.source_url][feature]) is None) if feature \
            else (lambda e: False)
        out.append(min(mine, key=lambda e: (undecided(e), e.occurred_on, e.id)))
    return out


def pooled_shocks(events: list[Event], features: dict[str, dict[str, float]], feature: str,
                  types: tuple[str, ...], calendar: pd.DatetimeIndex
                  ) -> tuple[list[Event], list[Event]]:
    """(yes shocks, no shocks) for one pooled comparison, every trading day used at most once."""
    pool = [e for e in one_region_per_article(
                [e for e in events if e.region in POOLED_REGIONS])
            if e.event_type in types and e.source_url in features]
    days = one_event_per_day(pool, calendar, features, feature)  # across all types at once
    yes, no = [], []
    for t in types:
        mine = [e for e in days if e.event_type == t]
        yes += thin([e for e in mine if flag(features[e.source_url][feature]) is True], calendar)
        no += thin([e for e in mine if flag(features[e.source_url][feature]) is False], calendar)
    return yes, no


def region_shocks(events: list[Event], types: tuple[str, ...], calendar: pd.DatetimeIndex
                  ) -> dict[str, list[Event]]:
    """Shocks per Region for H4 (Hormuz vs Red Sea), with the same one-article and one-day rules,
    so a day both Regions reported goes to one side only."""
    pool = [e for e in one_region_per_article(
                [e for e in events if e.region in POOLED_REGIONS]) if e.event_type in types]
    days = one_event_per_day(pool, calendar)
    return {r: [s for t in types for s in thin(
                [e for e in days if e.region == r and e.event_type == t], calendar)]
            for r in POOLED_REGIONS}
