"""The pre-registered Hormuz market tests (docs/preregistration-hormuz.md).

* Family A: does the market react to Hormuz Events? Episode starts (ADR-0020), a one-sample
  cross-sectional t-test of mean CAR for 3 Event types x 5 Assets x days +5 / +20 (30 tests),
  Benjamini-Hochberg within each type (10 tests) and, stricter, across all 30, plus the ADR-0028
  placebo on 1,000 sets of pseudo-event dates.
* Family B is `tremor.shocks.run(..., region="hormuz")`, unchanged.
* Family C: H1-H3 on the pooled Red Sea + Hormuz shocks (`tremor.pooled`) and H4, Hormuz vs
  Red Sea shipping attacks on BNO (signed CAR, Welch): 13 tests, one BH family.

The tests run once, after the data freeze: freeze_status() must report frozen before any of
them may run on the real database. Every choice below is fixed by the pre-registration and must
not be tuned after seeing results.
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from tremor.config import REPO_ROOT, Config
from tremor.episodes import build_episodes, episode_starts
from tremor.event_study import daily_returns, study
from tremor.events import Event
from tremor.pooled import POOLED_REGIONS, pooled_shocks, region_shocks
from tremor.robustness import DECISION_DAYS, bh_qvalues, placebo
from tremor.shocks import FIRST_SLICE, HYPOTHESES, _cars, compare

REGION = "hormuz"
ASSETS = ("BNO", "GLD", "ITA", "BDRY", "UUP")
EVAL_DIR = REPO_ROOT / "evals" / REGION
EVAL_SIZE = 100
EVAL_GATE = 0.70  # lower end of the 95% Wilson interval for "real incident in the Region"
NOISY = "noisy events"  # every result is marked with this, and none feeds a trade rule

# ---------------------------------------------------------------- freeze and eval gate


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for k successes in n (the same interval as the eval scorer,
    src/tremor/region_eval.py on the hormuz-eval branch)."""
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@dataclass(frozen=True)
class EvalGate:
    sampled: int
    labeled: int     # sampled articles with an imported label
    real: int
    lower: float     # Wilson lower bound of real / labeled
    upper: float

    @property
    def complete(self) -> bool:
        return self.sampled == EVAL_SIZE and self.labeled == self.sampled

    @property
    def noisy(self) -> bool:
        """The pre-registered gate: below 70% (or not computable) means noisy Events."""
        return not (self.lower >= EVAL_GATE)


def eval_gate(eval_dir: Path | None = None) -> EvalGate:
    """Reads evals/<region>/sample.jsonl (task_id, event_id, ...) and labels.jsonl (task_id,
    is_real_event, region, ...), the files `tremor hormuz-eval sample` and `import` write (PR #90).
    "Real" is the gate metric: a real incident inside the Hormuz Region."""
    eval_dir = EVAL_DIR if eval_dir is None else eval_dir
    tasks = [r["task_id"] for r in _read_jsonl(eval_dir / "sample.jsonl")]
    labels = {r["task_id"]: r for r in _read_jsonl(eval_dir / "labels.jsonl")}
    answers = [labels[t] for t in tasks if t in labels]
    k = sum(bool(a.get("is_real_event")) and a.get("region") == REGION for a in answers)
    lo, hi = wilson(k, len(answers))
    return EvalGate(len(tasks), len(answers), k, lo, hi)


@dataclass(frozen=True)
class FreezeStatus:
    events: int          # Hormuz Events of the three first-slice types
    queued: int          # Hormuz Candidate URLs in the Jev queue
    queue_left: int      # of those, still to refine
    refine_left: int     # every Hormuz Candidate the refinement would still pick (top 3 + queue)
    eval: EvalGate
    reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def frozen(self) -> bool:
        return not self.reasons

    def lines(self) -> list[str]:
        g = self.eval
        out = [
            f"frozen: {str(self.frozen).lower()}",
            f"Hormuz Events (first-slice types): {self.events:,}",
            f"Jev queue (Hormuz): {self.queued:,} queued, {self.queue_left:,} still to refine",
            (f"Hormuz Candidates still to refine (top 3 per day and type + queue): "
            f"{self.refine_left:,}"),
            (f"eval set (evals/{REGION}): {g.labeled}/{g.sampled} labeled "
            f"(needs {EVAL_SIZE}/{EVAL_SIZE})"),
        ]
        if g.complete:
            out.append(f"eval gate: real {g.real}/{g.labeled}, 95% Wilson [{g.lower:.1%}, "
                       f"{g.upper:.1%}] -> " + (f"{NOISY.upper()} (lower < 70%): no result "
                                               "feeds a trade rule" if g.noisy else "passes"))
        out += [f"not frozen: {r}" for r in self.reasons]
        return out


def freeze_status(conn: sqlite3.Connection, eval_dir: Path | None = None) -> FreezeStatus:
    """The data freeze of section 2. Reads only Event, Candidate and queue counts and the eval
    files: never prices, returns or test statistics, so it is safe on the real database."""
    from tremor.gdelt import FRESH_SQL
    from tremor.refine import pick_candidates
    from tremor.taxonomy import default_taxonomy

    version = default_taxonomy().first_slice().version
    events = conn.execute(
        f"SELECT COUNT(*) FROM events WHERE region = ? AND event_type IN "
        f"({','.join('?' * len(FIRST_SLICE))})", (REGION, *FIRST_SLICE)).fetchone()[0]
    queued, queue_left = conn.execute(
        f"""SELECT COUNT(*), COALESCE(SUM(todo), 0) FROM (
              SELECT c.source_url,
                     MAX((c.status = 'new' OR COALESCE(c.refined_tax, 0) < ?)
                         AND {FRESH_SQL}) AS todo
              FROM candidates c JOIN jev_queue q ON q.source_url = c.source_url
              WHERE c.region = ? GROUP BY c.source_url)""", (version, REGION)).fetchone()
    refine_left = len(pick_candidates(conn, REGION, 3, taxonomy_version=version))
    gate = eval_gate(eval_dir)
    reasons = []
    if not queued:
        reasons.append("the Hormuz Jev queue has not been built (no queued Hormuz Candidates)")
    if queue_left:
        reasons.append(f"{queue_left:,} queued Hormuz Candidates are not refined yet")
    if refine_left and refine_left != queue_left:
        reasons.append(f"{refine_left:,} Hormuz Candidates are still to refine in all")
    if not gate.complete:
        reasons.append(f"the Hormuz eval set is not fully labeled ({gate.labeled}/"
                       f"{gate.sampled} of {EVAL_SIZE})")
    return FreezeStatus(events, queued, queue_left, refine_left, gate, tuple(reasons))


# ---------------------------------------------------------------- results


@dataclass(frozen=True)
class Result:
    """One pre-registered test, with everything section 7 asks to report."""

    family: str          # "A" or "C"
    test: str            # Event type (A) or hypothesis id (C)
    feature: str         # C: the feature, or "region" for H4; A: ""
    asset: str
    day: int
    n_a: int             # A: Episode starts; C: yes shocks (H4: Hormuz)
    n_b: int             # A: 0; C: no shocks (H4: Red Sea)
    mean_a: float
    mean_b: float        # A: nan (compared with 0)
    diff: float
    ci_low: float
    ci_high: float
    mde: float
    p_value: float
    q_value: float
    significant: bool
    note: str = ""
    q_all: float = math.nan             # A: the stricter BH across all 30
    placebo_p: float | None = None      # A: ADR-0028 empirical p, None if it couldn't run
    chance_rate: float | None = None    # A: share of placebo draws with p < alpha


# ---------------------------------------------------------------- Family A


def family_a(events: list[Event], prices: pd.DataFrame, cfg: Config, draws: int = 1000,
             seed: int = 0) -> list[Result]:
    """30 tests: Episode starts of each first-slice type in the Hormuz Region.

    Placebo pseudo dates avoid every trading day within a window length plus the estimation gap
    of any Hormuz Event (all three types), as ADR-0028's placebo() does for the Events given."""
    es = cfg.event_study
    returns = daily_returns(prices, cfg.benchmark)
    cal = returns.index
    hormuz = [e for e in events if e.region == REGION and e.event_type in FIRST_SLICE]
    real_days = [e.occurred_on for e in hormuz]
    rows: list[dict] = []
    for t in FIRST_SLICE:
        starts = episode_starts(build_episodes(
            [e for e in hormuz if e.event_type == t], cal, es.episode_gap_trading_days))
        for asset in ASSETS:
            r = study(prices, starts, asset, cfg.benchmark, es)
            for d in DECISION_DAYS:
                c = compare(_cars(returns, starts, asset, cfg, d), None, es.min_comparables)
                pl = placebo(prices, r, real_days, asset, cfg.benchmark, es, d, draws, seed) \
                    if r.n >= 2 else None
                rows.append({"test": t, "asset": asset, "day": d, "c": c,
                                 "placebo_p": None if pl is None else pl.empirical_p,
                                 "chance": None if pl is None else pl.rejection_rate})
    q_all = bh_qvalues([r["c"].p_value for r in rows])
    out = []
    for t in FIRST_SLICE:
        idx = [i for i, r in enumerate(rows) if r["test"] == t]
        q_type = bh_qvalues([rows[i]["c"].p_value for i in idx])
        for i, q in zip(idx, q_type):
            r, c = rows[i], rows[i]["c"]
            sig = (q < es.significance_level and not c.note and r["placebo_p"] is not None
                   and r["placebo_p"] < es.significance_level)
            note = c.note or ("" if r["placebo_p"] is not None else "placebo could not run")
            out.append(Result("A", t, "", r["asset"], r["day"], c.n_a, 0, c.mean_a, math.nan,
                              c.diff, c.ci_low, c.ci_high, c.mde, c.p_value, q, sig, note,
                              q_all[i], r["placebo_p"], r["chance"]))
    return out


# ---------------------------------------------------------------- Family C


def family_c(events: list[Event], features: dict[str, dict[str, float]], prices: pd.DataFrame,
             cfg: Config) -> list[Result]:
    """13 tests on the pooled Red Sea + Hormuz shocks, every article and trading day once."""
    es = cfg.event_study
    returns = daily_returns(prices, cfg.benchmark)
    cal = returns.index
    rows: list[tuple] = []
    for h in HYPOTHESES:
        yes, no = pooled_shocks(events, features, h.feature, h.types, cal)
        for asset in h.assets:
            for d in h.days:
                a = np.asarray(_cars(returns, yes, asset, cfg, d))
                b = np.asarray(_cars(returns, no, asset, cfg, d))
                if h.absolute:
                    a, b = np.abs(a), np.abs(b)
                rows.append((f"{h.id}p", h.feature, asset, d,
                             compare(a, b, es.min_comparables)))
    by_region = region_shocks(events, ("shipping_attack",), cal)
    for d in (5, 20):
        a = _cars(returns, by_region[REGION], "BNO", cfg, d)
        b = _cars(returns, by_region["red_sea"], "BNO", cfg, d)
        rows.append(("H4", "region", "BNO", d, compare(a, b, es.min_comparables)))
    qs = bh_qvalues([r[4].p_value for r in rows])
    return [Result("C", t, f, asset, d, c.n_a, c.n_b, c.mean_a, c.mean_b, c.diff, c.ci_low,
                   c.ci_high, c.mde, c.p_value, q, q < es.significance_level and not c.note,
                   c.note)
            for (t, f, asset, d, c), q in zip(rows, qs)]


def pooled_event_count(events: list[Event]) -> dict[str, int]:
    return {r: sum(e.region == r and e.event_type in FIRST_SLICE for e in events)
            for r in POOLED_REGIONS}


# ---------------------------------------------------------------- storage and printing

SCHEMA = """CREATE TABLE IF NOT EXISTS hormuz_tests (
    run_at TEXT, family TEXT, test TEXT, feature TEXT, asset TEXT, day INTEGER,
    n_a INTEGER, n_b INTEGER, mean_a REAL, mean_b REAL, diff REAL, ci_low REAL, ci_high REAL,
    mde REAL, p_value REAL, q_value REAL, q_all REAL, placebo_p REAL, chance_rate REAL,
    significant INTEGER, noisy INTEGER, n_events INTEGER, note TEXT)"""


def save(conn: sqlite3.Connection, results: list[Result], run_at: str, n_events: int,
         noisy: bool) -> None:
    conn.execute(SCHEMA)
    conn.executemany(
        "INSERT INTO hormuz_tests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(run_at, r.family, r.test, r.feature, r.asset, r.day, r.n_a, r.n_b, r.mean_a, r.mean_b,
          r.diff, r.ci_low, r.ci_high, r.mde, r.p_value, r.q_value, r.q_all, r.placebo_p,
          r.chance_rate, int(r.significant), int(noisy), n_events, r.note) for r in results])
    conn.commit()


def _pct(x: float | None) -> str:
    return "–" if x is None or not np.isfinite(x) else f"{x:+.2%}"


def format_result(r: Result) -> str:
    if r.family == "A":
        groups = f"n={r.n_a:<3d} mean {_pct(r.mean_a)}"
        extra = (f" q_all={r.q_all:.3f} placebo p="
                 + ("–" if r.placebo_p is None else f"{r.placebo_p:.3f}"))
    else:
        groups = (f"a {_pct(r.mean_a)} (n={r.n_a})  b {_pct(r.mean_b)} (n={r.n_b})  "
                  f"diff {_pct(r.diff)}")
        extra = ""
    ci = f"[{_pct(r.ci_low)}, {_pct(r.ci_high)}]"
    return (f"{r.family} {r.test:21s} {r.feature:14s} {r.asset:5s} +{r.day:<2d} {groups}  "
            f"95% CI {ci}  MDE {_pct(r.mde).lstrip('+')}  p={r.p_value:.3f} "
            f"q={r.q_value:.3f}{extra} {'SIGNIFICANT' if r.significant else ''} {r.note}")
