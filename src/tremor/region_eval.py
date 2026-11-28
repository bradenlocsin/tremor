"""A Region's precision eval: a random sample of its Events, labeled by the author.

The question it answers: of the Events TREMOR keeps for a Region, what share are right?
Three yes/no fields per Event:

* real     - a real incident in the Region (not noise, not elsewhere, not background)
* type_ok  - the Event type is right (asked only when real)
* date_ok  - the date is within one day of when it happened (asked only when real)

The sample is stratified by year with proportional allocation, so every Event has (almost)
the same chance of being drawn and a plain share is a fair estimate for the whole set. Only Event
IDs and the author's answers are stored; article text is never written to disk.
"""

from __future__ import annotations

import csv
import math
import random
from collections import defaultdict
from pathlib import Path

FIELDS = ("real", "type_ok", "date_ok")
LABEL_COLUMNS = ("event_id", *FIELDS, "labeled_at")


def allocate(counts: dict[str, int], n: int) -> dict[str, int]:
    """Split n draws across strata in proportion to their size (largest remainder).

    Proportional allocation keeps the sample self-weighting: each Event's chance of being drawn
    is about n / total whatever its year, so no reweighting is needed when scoring."""
    total = sum(counts.values())
    if n > total:
        raise ValueError(f"asked for {n} but only {total} Events")
    exact = {k: n * c / total for k, c in counts.items()}
    out = {k: math.floor(v) for k, v in exact.items()}
    left = n - sum(out.values())
    for k in sorted(exact, key=lambda k: (out[k] - exact[k], k))[:left]:
        out[k] += 1
    return out


def draw(events: list[tuple[str, str]], n: int = 100, seed: int = 20261128) -> list[str]:
    """events: (event_id, occurred_on ISO date). Returns n IDs, stratified by year.

    Sorting before shuffling makes the draw depend only on the seed and the set of Events,
    not on the order the database returns them in."""
    by_year: dict[str, list[str]] = defaultdict(list)
    for eid, day in sorted(events):
        by_year[day[:4]].append(eid)
    take = allocate({y: len(v) for y, v in by_year.items()}, n)
    rng = random.Random(seed)
    picked = []
    for year in sorted(by_year):
        picked += rng.sample(by_year[year], take[year])
    rng.shuffle(picked)  # label in random order, so fatigue isn't tied to one year
    return picked


def read_labels(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(newline="") as f:
        return {r["event_id"]: r for r in csv.DictReader(f)}


def append_label(path: Path, row: dict[str, str]) -> None:
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LABEL_COLUMNS)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in LABEL_COLUMNS})


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for k successes in n. Unlike the textbook p +/- 1.96 SE, it
    stays inside [0, 1] and keeps its coverage when the share is near 100%, where we expect
    precision to be."""
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def score(labels: list[dict[str, str]]) -> dict[str, dict]:
    """Precision per field. type_ok and date_ok are shares of the real Events; 'all_ok' is the
    share of all labeled Events that are real with both type and date right."""
    yes = lambda r, f: r.get(f, "").strip().lower() == "y"  # noqa: E731
    real = [r for r in labels if yes(r, "real")]
    parts = {
        "real": (len(real), len(labels)),
        "type_ok": (sum(yes(r, "type_ok") for r in real), len(real)),
        "date_ok": (sum(yes(r, "date_ok") for r in real), len(real)),
        "all_ok": (sum(yes(r, "type_ok") and yes(r, "date_ok") for r in real), len(labels)),
    }
    out = {}
    for name, (k, n) in parts.items():
        lo, hi = wilson(k, n)
        out[name] = {"k": k, "n": n, "share": k / n if n else math.nan, "ci95": (lo, hi)}
    return out
