"""The pre-registered shock-feature tests (ADR-0031). Run once, on the complete history.

Every choice below is fixed by ADR-0031 and must not be tuned after seeing results: the
features and the 0.7 / 0.3 reading of Jev's answers, the hypotheses, the Assets and days, the
5-trading-day spacing of shocks, Welch's t-test, and Benjamini–Hochberg across all 11 tests.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

from tremor.config import Config
from tremor.event_study import daily_returns, event_car
from tremor.events import Event
from tremor.jev import flag
from tremor.robustness import bh_qvalues

SPACING = 5  # trading days between shocks in one series, so +5-day windows don't overlap
FIRST_SLICE = ("shipping_attack", "military_strike", "chokepoint_disruption")


@dataclass(frozen=True)
class Hypothesis:
    id: str
    feature: str
    types: tuple[str, ...]
    assets: tuple[str, ...]
    days: tuple[int, ...]
    absolute: bool  # compare |CAR| (size of the move) rather than signed CAR


# The family of 11 tests, exactly as pre-registered.
HYPOTHESES = (
    Hypothesis("H1", "vessel_damaged", ("shipping_attack",), ("BNO", "BDRY"), (5, 20), False),
    Hypothesis("H2", "energy_target", ("shipping_attack",), ("BNO",), (5, 20), False),
    Hypothesis("H3", "escalation", FIRST_SLICE, ("BNO", "GLD", "ITA", "BDRY", "UUP"), (5,), True),
)


@dataclass(frozen=True)
class TestResult:
    hypothesis: str
    feature: str
    asset: str
    day: int
    n_yes: int
    n_no: int
    mean_yes: float
    mean_no: float
    p_value: float
    q_value: float
    significant: bool
    note: str = ""
    # Section 7 of docs/preregistration-hormuz.md: the difference (yes - no) with its 95%
    # confidence interval, and the minimum detectable effect (about 2.8 standard errors).
    diff: float = math.nan
    ci_low: float = math.nan
    ci_high: float = math.nan
    mde: float = math.nan


@dataclass(frozen=True)
class Comparison:
    """A two-sample (Welch) or one-sample comparison of mean CARs, with everything section 7
    of the Hormuz pre-registration asks to report for every test, effect or not."""

    n_a: int
    n_b: int
    mean_a: float
    mean_b: float
    diff: float
    se: float
    ci_low: float
    ci_high: float
    mde: float
    p_value: float
    note: str = ""


MDE_FACTOR = 2.8  # z(0.975) + z(0.80) = 1.96 + 0.84: detected 80% of the time at alpha = 0.05


def _mean(x: np.ndarray) -> float:
    return float(x.mean()) if len(x) else math.nan


def compare(a, b=None, min_n: int = 8, level: float = 0.95) -> Comparison:
    """Welch's t-test of mean(a) - mean(b), or a one-sample t-test of mean(a) = 0 when `b` is
    None. Below `min_n` in either group the p-value is 1 (kept in its family, never dropped);
    the interval and MDE are still shown when they can be computed."""
    a = np.asarray(a, dtype=float)
    one = b is None
    b = np.asarray([] if one else b, dtype=float)
    ma, mb = _mean(a), (0.0 if one else _mean(b))
    diff = ma - mb
    if one:
        se = float(a.std(ddof=1) / math.sqrt(len(a))) if len(a) > 1 else math.nan
        df = len(a) - 1
    elif len(a) > 1 and len(b) > 1:
        va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
        se = float(math.sqrt(va + vb))
        df = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1)) \
            if va + vb > 0 else math.nan
    else:
        se, df = math.nan, math.nan
    if np.isfinite(se) and se > 0 and np.isfinite(df):
        half = float(stats.t.ppf(0.5 + level / 2, df)) * se
        p = float(2 * stats.t.sf(abs(diff / se), df))
    else:
        half, p = math.nan, math.nan
    small = len(a) < min_n or (not one and len(b) < min_n)
    note = ""
    if small:
        p, note = 1.0, f"fewer than {min_n} shocks"
    elif not np.isfinite(p):
        p, note = 1.0, "no variation"
    return Comparison(len(a), len(b), ma, (math.nan if one else mb), diff, se, diff - half,
                      diff + half, MDE_FACTOR * se, p, note)


def thin(events: list[Event], calendar: pd.DatetimeIndex, spacing: int = SPACING) -> list[Event]:
    """Shocks: walk Events by date; keep one when it is >= `spacing` trading days after the
    previously kept one."""
    out, last = [], None
    for e in sorted(events, key=lambda e: (e.occurred_on, e.id)):
        t = int(calendar.searchsorted(pd.Timestamp(e.occurred_on)))
        if last is None or t - last >= spacing:
            out.append(e)
            last = t
    return out


def _cars(returns, events, asset, cfg, day) -> list[float]:
    out = []
    for e in events:
        r = event_car(returns, e, asset, cfg.benchmark, cfg.event_study)
        if not isinstance(r, str) and r.complete and day in r.car.index:
            out.append(float(r.car.loc[day]))
    return out


def run(events: list[Event], features: dict[str, dict[str, float]], prices: pd.DataFrame,
        cfg: Config, region: str = "red_sea") -> list[TestResult]:
    returns = daily_returns(prices, cfg.benchmark)
    cal = returns.index
    rows = []
    for h in HYPOTHESES:
        pool = [e for e in events if e.region == region and e.event_type in h.types
                and e.source_url in features]
        yes = [e for e in pool if flag(features[e.source_url][h.feature]) is True]
        no = [e for e in pool if flag(features[e.source_url][h.feature]) is False]
        # Shocks are built within each group, and per Event type for H3 (ADR-0031).
        yes_s = [s for t in h.types for s in thin([e for e in yes if e.event_type == t], cal)]
        no_s = [s for t in h.types for s in thin([e for e in no if e.event_type == t], cal)]
        for asset in h.assets:
            for day in h.days:
                a = np.asarray(_cars(returns, yes_s, asset, cfg, day))
                b = np.asarray(_cars(returns, no_s, asset, cfg, day))
                if h.absolute:
                    a, b = np.abs(a), np.abs(b)
                # Too few shocks: kept in the family as p = 1 (conservative), never dropped.
                c = compare(a, b, cfg.event_study.min_comparables)
                rows.append([h.id, h.feature, asset, day, c.n_a, c.n_b, c.mean_a, c.mean_b,
                             c.p_value, c])
    qs = bh_qvalues([r[8] for r in rows])
    alpha = cfg.event_study.significance_level
    return [TestResult(*r[:9], q_value=q, significant=q < alpha and not r[9].note,
                       note=r[9].note, diff=r[9].diff, ci_low=r[9].ci_low,
                       ci_high=r[9].ci_high, mde=r[9].mde)
            for r, q in zip(rows, qs)]
