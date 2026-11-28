import random
from datetime import date, timedelta

import pandas as pd

from tremor.events import Event
from tremor.pooled import (one_region_per_article, pooled_shocks, region_shocks)
from tremor.shocks import FIRST_SLICE

CAL = pd.bdate_range("2019-01-01", "2020-12-31")
SPOT = {"red_sea": (15.0, 42.0), "hormuz": (26.5, 56.0)}


def ev(i, region, day, kind="shipping_attack", url=None, where=None):
    lat, lon = SPOT[where or region]
    return Event(id=f"e{i}", title=str(i), event_type=kind, region=region, occurred_on=day,
                 source_url=url or f"u{i}", lat=lat, lon=lon)


def no_day_twice(shocks):
    days = [int(CAL.searchsorted(pd.Timestamp(e.occurred_on))) for e in shocks]
    return len(days) == len(set(days))


def test_no_trading_day_appears_twice_in_any_pooled_set():
    """The pre-registered rule: in a pooled comparison every trading day counts once, even when
    both Regions, several Event types and the same article all land on it."""
    rng = random.Random(1)
    days = [d.date() for d in CAL[:60]]
    events, feats = [], {}
    for i in range(3000):  # ~50 Events per trading day: collisions everywhere
        region = rng.choice(("red_sea", "hormuz"))
        url = f"u{rng.randrange(1500)}"  # many articles reused, some across Regions
        events.append(ev(i, region, rng.choice(days), rng.choice(FIRST_SLICE), url))
        feats[url] = {"vessel_damaged": rng.random(), "energy_target": rng.random(),
                      "escalation": rng.random()}
    for feature, types in (("vessel_damaged", ("shipping_attack",)),
                           ("energy_target", ("shipping_attack",)),
                           ("escalation", FIRST_SLICE)):
        yes, no = pooled_shocks(events, feats, feature, types, CAL)
        assert yes and no
        assert no_day_twice(yes + no), feature
        assert len({e.source_url for e in yes + no}) == len(yes + no)
    by_region = region_shocks(events, ("shipping_attack",), CAL)
    assert no_day_twice(by_region["red_sea"] + by_region["hormuz"])


def test_an_article_in_both_regions_stays_where_its_coordinates_are():
    d = date(2019, 6, 13)
    both = [ev(1, "red_sea", d, url="same", where="hormuz"), ev(2, "hormuz", d, url="same")]
    assert [e.region for e in one_region_per_article(both)] == ["hormuz"]


def test_a_shared_day_goes_to_the_region_with_more_events():
    d = date(2019, 6, 13)
    events = [ev(1, "red_sea", d), ev(2, "hormuz", d), ev(3, "hormuz", d)]
    feats = {e.source_url: {"vessel_damaged": 0.9} for e in events}
    yes, no = pooled_shocks(events, feats, "vessel_damaged", ("shipping_attack",), CAL)
    assert [e.region for e in yes] == ["hormuz"] and no == []
    tie = events[:2]
    yes, _ = pooled_shocks(tie, feats, "vessel_damaged", ("shipping_attack",), CAL)
    assert [e.region for e in yes] == ["red_sea"]  # tie: the first-listed Region


def test_shocks_stay_five_trading_days_apart_within_a_group():
    start = date(2019, 3, 4)
    events = [ev(i, "hormuz", start + timedelta(days=i)) for i in range(30)]
    feats = {e.source_url: {"vessel_damaged": 0.9} for e in events}
    yes, _ = pooled_shocks(events, feats, "vessel_damaged", ("shipping_attack",), CAL)
    t = sorted(int(CAL.searchsorted(pd.Timestamp(e.occurred_on))) for e in yes)
    assert all(b - a >= 5 for a, b in zip(t, t[1:]))
