"""A Region's precision eval: draw the sample, label it in the terminal, score it.

  uv run python scripts/region_eval.py sample hormuz      # once: writes evals/hormuz/sample.csv
  uv run python scripts/region_eval.py label hormuz       # resumable; q to stop, answers saved as you go
  uv run python scripts/region_eval.py score hormuz       # only after every sampled Event is labeled

Files hold Event IDs and answers only (no article text), so they can be committed.
"""

import argparse
import csv
import sys
import webbrowser
from datetime import UTC, datetime
from pathlib import Path

from tremor import region_eval as rev
from tremor.config import REPO_ROOT, load_config
from tremor.storage import connect


def paths(region: str) -> tuple[Path, Path]:
    d = REPO_ROOT / "evals" / region
    return d / "sample.csv", d / "labels.csv"


def sample(conn, region: str, n: int, seed: int) -> None:
    sample_path, _ = paths(region)
    if sample_path.exists():
        sys.exit(f"{sample_path.relative_to(REPO_ROOT)} exists; the sample is drawn once.")
    events = conn.execute("SELECT id, occurred_on FROM events WHERE region = ?",
                          (region,)).fetchall()
    ids = rev.draw(events, n, seed)
    year = dict(events)
    sample_path.parent.mkdir(parents=True, exist_ok=True)
    with sample_path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["order", "event_id", "year"])
        for i, eid in enumerate(ids, 1):
            w.writerow([i, eid, year[eid][:4]])
    print(f"drew {len(ids)} of {len(events):,} {region} Events (seed {seed}) "
          f"-> {sample_path.relative_to(REPO_ROOT)}")


def ask(prompt: str, allowed: str) -> str:
    while True:
        a = input(f"  {prompt} [{'/'.join(allowed)}] ").strip().lower()
        if a in allowed:
            return a


def label(conn, region: str) -> None:
    sample_path, labels_path = paths(region)
    with sample_path.open(newline="") as f:
        ids = [r["event_id"] for r in csv.DictReader(f)]
    done = rev.read_labels(labels_path)
    todo = [e for e in ids if e not in done]
    print(f"{len(done)}/{len(ids)} labeled. y = yes, n = no, o = open the article, "
          "s = skip for now, q = quit.\n")
    for i, eid in enumerate(todo, len(done) + 1):
        title, kind, day, summary, actors, url = conn.execute(
            "SELECT title, event_type, occurred_on, summary, actors, source_url FROM events"
            " WHERE id = ?", (eid,)).fetchone()
        print(f"--- {i}/{len(ids)}  {eid}")
        print(f"  headline: {title}")
        print(f"  summary:  {summary}")
        print(f"  type: {kind}    date: {day}    actors: {actors}")
        print(f"  source:   {url}")
        row = {"event_id": eid}
        a = ask("real incident in the Hormuz Region?", "ynosq")
        while a == "o":
            webbrowser.open(url)
            a = ask("real incident in the Hormuz Region?", "ynsq")
        if a == "q":
            break
        if a == "s":
            continue
        row["real"] = a
        if a == "y":  # type and date only mean something for a real incident
            row["type_ok"] = ask(f"type '{kind}' correct?", "yn")
            row["date_ok"] = ask(f"date {day} within +/-1 day?", "yn")
        row["labeled_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        rev.append_label(labels_path, row)
    n = len(rev.read_labels(labels_path))
    print(f"\n{n}/{len(ids)} labeled, saved to {labels_path.relative_to(REPO_ROOT)}")


def score(region: str, partial: bool) -> None:
    sample_path, labels_path = paths(region)
    with sample_path.open(newline="") as f:
        ids = [r["event_id"] for r in csv.DictReader(f)]
    labels = rev.read_labels(labels_path)
    missing = [e for e in ids if e not in labels]
    if missing and not partial:
        sys.exit(f"{len(missing)} of {len(ids)} sampled Events are not labeled yet; "
                 "finish labeling first (skipping hard ones would bias the result).")
    res = rev.score([labels[e] for e in ids if e in labels])
    names = {"real": "real incident in Region", "type_ok": "type correct (of real)",
             "date_ok": "date within 1 day (of real)", "all_ok": "fully right (of all)"}
    print(f"{region} precision, {len(ids) - len(missing)} labeled Events, 95% Wilson intervals")
    for k, r in res.items():
        lo, hi = r["ci95"]
        print(f"  {names[k]:<30} {r['k']:>3}/{r['n']:<3}  {r['share']:6.1%}  [{lo:.1%}, {hi:.1%}]")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("action", choices=["sample", "label", "score"])
    p.add_argument("region")
    p.add_argument("--n", type=int, default=100)
    p.add_argument("--seed", type=int, default=20261128)
    p.add_argument("--partial", action="store_true", help="score: allow unlabeled Events")
    a = p.parse_args()
    if a.action == "score":
        return score(a.region, a.partial)
    conn = connect(load_config().storage_path)
    sample(conn, a.region, a.n, a.seed) if a.action == "sample" else label(conn, a.region)


if __name__ == "__main__":
    main()
