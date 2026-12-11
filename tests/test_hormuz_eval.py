import json
import sqlite3
from collections import Counter

from tremor import hormuz_eval as hz
from tremor.taxonomy import load_taxonomy

TAX = load_taxonomy()
ARTICLE = ("<html><head><title>Tanker seized near Hormuz</title></head><body><p>"
           + "Iranian forces seized the tanker Stena Impero in the Strait of Hormuz on Friday. "
           * 20 + "</p></body></html>")


def db(tmp_path, n_per=(("shipping_attack", "2019", 30), ("shipping_attack", "2026", 40),
                        ("military_strike", "2026", 25), ("chokepoint_disruption", "2017", 3))):
    conn = sqlite3.connect(tmp_path / "t.sqlite")
    conn.executescript("""
        CREATE TABLE events (id TEXT PRIMARY KEY, event_type TEXT, region TEXT, occurred_on TEXT,
                             source_url TEXT, origin TEXT);
        CREATE TABLE candidates (source_url TEXT, region TEXT, event_date TEXT, actor1 TEXT,
                                 actor2 TEXT, place TEXT);""")
    k = 0
    for etype, year, count in n_per:
        for i in range(count):
            url = f"https://n.example/{etype}-{year}-{i}"
            conn.execute("INSERT INTO events VALUES (?,?,?,?,?,?)",
                         (f"e{k}", etype, "hormuz", f"{year}-06-0{1 + i % 9}", url, "gdelt"))
            conn.execute("INSERT INTO candidates VALUES (?,?,?,?,?,?)",
                         (url, "hormuz", f"{year}-06-01", "IRAN", "UK", "Bandar Abbas"))
            k += 1
    conn.execute("INSERT INTO events VALUES ('x','shipping_attack','red_sea','2024-01-01','u','gdelt')")
    conn.commit()
    return conn


def test_sample_is_stratified_matched_and_deterministic(tmp_path):
    conn = db(tmp_path)
    rows = hz.sample(conn, n=50, seed=1)
    assert len(rows) == 50 and len({r["source_url"] for r in rows}) == 50
    assert all("red_sea" not in r["source_url"] for r in rows)
    strata = Counter((r["event_type"], r["period"]) for r in rows)
    assert strata[("chokepoint_disruption", "2015-18")] >= 1  # small strata are kept
    by_batch = Counter(r["batch"] for r in rows)
    assert abs(by_batch["A"] - by_batch["B"]) <= 1
    for key in strata:  # each stratum splits evenly between the batches
        a = sum(1 for r in rows if (r["event_type"], r["period"]) == key and r["batch"] == "A")
        assert abs(2 * a - strata[key]) <= 1
    assert hz.sample(conn, n=50, seed=1) == rows


def test_write_sample_refuses_to_redraw(tmp_path):
    p = tmp_path / "s.jsonl"
    hz.write_sample([{"a": 1}], p)
    try:
        hz.write_sample([{"a": 2}], p)
        raise AssertionError("should refuse")
    except FileExistsError:
        pass


def test_items_are_blind_to_codex(tmp_path):
    conn = db(tmp_path)
    rows = hz.sample(conn, n=10, seed=1)
    items = hz.build_items(conn, TAX, rows, "A", fetch=lambda u: ARTICLE)
    assert len(items) == sum(r["batch"] == "A" for r in rows)
    it = items[0]
    assert it["fidelity"] == "full" and "Stena Impero" in it["article"]
    assert it["gdelt_place"] == "Bandar Abbas"
    assert not {"event_type", "event_id", "title", "summary"} & set(it)


LABEL = {"is_real_event": True, "event_type": "shipping_attack", "region": "hormuz",
         "confidence": "high", "reason": "r",
         "evidence_quote": "Iranian forces seized the tanker Stena Impero in the Strait of Hormuz"}
CHECK = {"agrees": True, "is_real_event": True, "event_type": "shipping_attack",
         "region": "hormuz", "confidence": "high", "argument": "a", "summary": "s"}
ITEM = {"headline": "Tanker seized", "fidelity": "full",
        "article": "Iranian forces seized the tanker  Stena Impero in the Strait of Hormuz on Friday."}


def test_tiers():
    assert hz.check(ITEM, LABEL, CHECK, None, None)["tier"] == "auto"
    assert hz.check(ITEM, LABEL, {**CHECK, "confidence": "medium"}, None, None)["tier"] == "spot"
    assert hz.check({**ITEM, "fidelity": "lower"}, LABEL, CHECK, None, None)["tier"] == "spot"
    # disagreement, an invented quote, a 'not in Region' label, inspector fail, line failure
    r = hz.check(ITEM, LABEL, {**CHECK, "region": "none", "agrees": False}, None, None)
    assert r["tier"] == "human" and "disagree on region" in r["flags"][0]
    bad = hz.check(ITEM, {**LABEL, "evidence_quote": "Iran sank a ship in the Gulf of Oman"},
                   CHECK, None, None)
    assert bad["tier"] == "human"
    no = {**LABEL, "region": "none"}
    assert hz.check(ITEM, no, {**CHECK, "region": "none"}, None, None)["tier"] == "human"
    assert hz.check(ITEM, LABEL, CHECK, {"pass": False, "issues": ["x"]}, "inspection")["tier"] == "human"
    assert hz.check(ITEM, None, None, None, "label")["tier"] == "human"
    incons = hz.check(ITEM, {**LABEL, "event_type": "none"}, CHECK, None, None)
    assert incons["tier"] == "human"


def _run_dir(tmp_path, shadow=True):
    run = tmp_path / "run"
    run.mkdir()
    items = [{"id": f"hz-{i}", "source_url": f"https://n.example/{i}", **ITEM} for i in range(6)]
    out = [{"id": it["id"], "input": it, "label": LABEL, "check": CHECK} for it in items[:4]]
    out[1]["check"] = {**CHECK, "agrees": False, "is_real_event": False, "event_type": "none"}
    defects = [{"id": "hz-4", "failed_at": "check", "error": "e",
                "payload": {"id": "hz-4", "input": items[4], "label": LABEL}},
               {"id": "hz-5", "failed_at": "inspection", "error": "bad",
                "payload": {"id": "hz-5", "input": items[5], "label": LABEL, "check": CHECK,
                            "_inspection": {"pass": False, "issues": ["bad"]}}}]
    (run / "output.jsonl").write_text("".join(json.dumps(o) + "\n" for o in out))
    (run / "defects.jsonl").write_text("".join(json.dumps(d) + "\n" for d in defects))
    (run / "events.jsonl").write_text("".join(
        json.dumps({"ts": "2026-12-04T09:00:00.000Z", "run": "A", "task_id": it["id"],
                    "station": "check", "event": "done"}) + "\n" for it in items))
    return run


def test_qc_shadow_sends_everything_to_the_author(tmp_path):
    run = _run_dir(tmp_path)
    counts = hz.qc_run(run, TAX, shadow=True)
    assert sum(counts.values()) == 6 and counts["human"] == 3
    q = hz.read_jsonl(run / "review_queue.jsonl")
    assert len(q) == 6 and all(r["tier"].startswith("shadow-") for r in q)
    assert "HEADLINE" in q[0]["card"] and "»Iranian forces" in q[0]["card"]
    ev = hz.read_jsonl(run / "events.jsonl")
    qc_queued = [e for e in ev if e["station"] == "qc" and e["event"] == "queued"]
    assert qc_queued[0]["ts"] == "2026-12-04T09:00:00.000Z"  # wait counts from the line's finish
    assert sum(e["station"] == "human" and e["event"] == "queued" for e in ev) == 6
    assert hz.qc_run(run, TAX) == {}  # rerun queues nothing twice


def test_qc_live_tiers_auto_approve(tmp_path):
    run = _run_dir(tmp_path)
    counts = hz.qc_run(run, TAX, shadow=False, seed=3)
    auto = counts.get("auto", 0)
    v = hz.read_jsonl(run / "verdicts.jsonl") if (run / "verdicts.jsonl").exists() else []
    assert len(v) == auto and all(x["verdict"] == "auto" for x in v)
    assert len(hz.read_jsonl(run / "review_queue.jsonl")) == 6 - auto


def test_import_labels_and_gate_numbers(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    sample = [{"task_id": f"t{i}", "event_id": f"e{i}", "source_url": f"u{i}",
               "event_type": "shipping_attack", "batch": "A"} for i in range(4)]
    good = {"is_real_event": True, "event_type": "shipping_attack", "region": "hormuz"}
    verdicts = [{"task_id": "t0", "verdict": "accept", "final": good},
                {"task_id": "t1", "verdict": "edit", "reason": "wrong",
                 "final": {**good, "region": "none"}},
                {"task_id": "t2", "verdict": "auto", "final": good},
                {"task_id": "t3", "verdict": "reject", "reason": "unclear_spec", "final": None}]
    (run / "verdicts.jsonl").write_text("".join(json.dumps(v) + "\n" for v in verdicts))
    out = tmp_path / "labels.jsonl"
    res = hz.import_labels(run, sample, out)
    assert res["imported"] == 3 and res["rework"] == ["t3"]
    s = res["summary"]
    assert s["n"] == 3 and s["real_in_region"] == 2
    assert s["by"] == {"author": 1, "line": 1, "line+author": 1}
    lo, hi = s["ci95"]
    assert 0 < lo < 2 / 3 < hi <= 1
    # a later label for the same article replaces the earlier one
    (run / "verdicts.jsonl").write_text(json.dumps({"task_id": "t1", "verdict": "accept",
                                                    "final": good}) + "\n")
    assert hz.import_labels(run, sample, out)["summary"]["real_in_region"] == 3


def test_line_is_rendered_from_the_taxonomy(tmp_path):
    out = hz.write_line(TAX, tmp_path / "line")
    spec = json.loads("\n".join(l for l in (out / "line.yaml").read_text().splitlines()
                                if not l.startswith("#")))
    label = spec["stations"][0]["output_schema"]["properties"]
    assert label["event_type"]["enum"][-1] == "none"
    assert len(label["event_type"]["enum"]) == len(TAX.event_types) + 1
    assert "Bandar Abbas" in (out / "prompts" / "label.md").read_text()
