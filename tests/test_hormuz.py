"""Pre-registered Hormuz runners (docs/preregistration-hormuz.md), on synthetic data only.

Nothing here touches the real database: every Event, price and label below is made up.
"""

import json
import math

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from tremor import cli, gdelt, hormuz, shocks
from tremor.config import load_config
from tremor.events import Event, save_events
from tremor.shocks import compare
from tremor.storage import connect
from tremor.taxonomy import default_taxonomy

from .test_shocks import prices

CFG = load_config()
VERSION = default_taxonomy().first_slice().version


def ev(i, d, region="hormuz", etype="shipping_attack"):
    return Event(id=f"{region}-{i}", title="t", event_type=etype, region=region, occurred_on=d,
                 reported_at=d.isoformat(), source_url=f"{region}-u{i}", license="commercial")


def days(n, start="2013-06-03", step=30, offset=0):
    return [(pd.Timestamp(start) + pd.offsets.BDay(step * i + offset)).date() for i in range(n)]


# ---------------------------------------------------------------- compare(): section 7


def test_welch_matches_scipy_and_reports_ci_and_mde():
    rng = np.random.default_rng(0)
    a, b = rng.normal(0.02, 0.03, 20), rng.normal(0.0, 0.05, 15)
    c = compare(a, b)
    assert c.p_value == pytest.approx(stats.ttest_ind(a, b, equal_var=False).pvalue)
    se = math.sqrt(a.var(ddof=1) / 20 + b.var(ddof=1) / 15)
    assert c.se == pytest.approx(se)
    assert c.mde == pytest.approx(2.8 * se)
    assert c.ci_low < c.diff < c.ci_high
    assert (c.n_a, c.n_b) == (20, 15) and c.diff == pytest.approx(a.mean() - b.mean())


def test_one_sample_matches_scipy():
    a = np.random.default_rng(1).normal(0.01, 0.02, 12)
    c = compare(a)
    assert c.p_value == pytest.approx(stats.ttest_1samp(a, 0).pvalue)
    lo, hi = stats.t.interval(0.95, 11, loc=a.mean(), scale=stats.sem(a))
    assert (c.ci_low, c.ci_high) == (pytest.approx(lo), pytest.approx(hi))
    assert math.isnan(c.mean_b) and c.n_b == 0


def test_below_minimum_sample_is_p_one_but_still_reported():
    c = compare([0.1, 0.2, 0.15], [0.0, 0.01, -0.01, 0.02])
    assert c.p_value == 1.0 and "fewer than 8" in c.note
    assert np.isfinite(c.ci_low) and np.isfinite(c.mde)


# ---------------------------------------------------------------- Family B


def test_family_b_runs_on_hormuz_events_only_with_ci_and_mde():
    hz = [ev(i, d) for i, d in enumerate(days(40))]
    rs = [ev(i, d, region="red_sea") for i, d in enumerate(days(40, offset=15))]
    feats = {e.source_url: {"vessel_damaged": 0.9 if i % 2 else 0.1, "energy_target": 0.5,
                            "escalation": 0.1} for i, e in enumerate(hz + rs)}
    px = prices()
    res = shocks.run(hz + rs, feats, px, CFG, region="hormuz")
    h1 = [r for r in res if r.hypothesis == "H1"]
    assert len(res) == 11 and all(r.n_yes + r.n_no == 40 for r in h1)
    for r in h1:
        assert r.ci_low < r.diff < r.ci_high and r.mde > 0
        assert r.diff == pytest.approx(r.mean_yes - r.mean_no)
    red = shocks.run(hz + rs, feats, px, CFG)  # default stays the Red Sea
    assert [r.p_value for r in red] != [r.p_value for r in res]


def test_shock_tests_migration_keeps_red_sea_rows(tmp_path):
    conn = connect(tmp_path / "t.db")
    conn.execute("""CREATE TABLE shock_tests (
        run_at TEXT, hypothesis TEXT, feature TEXT, asset TEXT, day INTEGER, n_yes INTEGER,
        n_no INTEGER, mean_yes REAL, mean_no REAL, p_value REAL, q_value REAL,
        significant INTEGER, note TEXT)""")
    conn.execute("INSERT INTO shock_tests VALUES ('2026-11-21', 'H1', 'vessel_damaged', 'BNO',"
                 " 5, 10, 10, 0.01, 0.0, 0.5, 0.955, 0, '')")
    cli.ensure_shock_tests(conn)
    cli.ensure_shock_tests(conn)  # idempotent
    cols = {r[1] for r in conn.execute("PRAGMA table_info(shock_tests)")}
    assert {"region", "diff", "ci_low", "ci_high", "mde", "n_events", "noisy"} <= cols
    assert conn.execute("SELECT region, q_value FROM shock_tests").fetchall() == \
        [("red_sea", 0.955)]


# ---------------------------------------------------------------- freeze guard and eval gate


def write_eval(d, n_sampled=100, n_labeled=100, n_real=90):
    """Same shape as `tremor hormuz-eval sample` / `import` write (PR #90)."""
    d.mkdir(parents=True, exist_ok=True)
    with (d / "sample.jsonl").open("w") as f:
        for i in range(n_sampled):
            f.write(json.dumps({"task_id": f"t{i:03d}", "event_id": f"hz-{i}",
                                "source_url": f"https://x/{i}", "batch": "A"}) + "\n")
    with (d / "labels.jsonl").open("w") as f:
        for i in range(n_labeled):
            real = i < n_real
            # every other non-real label is a real incident outside the Region: not a pass either
            f.write(json.dumps({"task_id": f"t{i:03d}", "event_id": f"hz-{i}",
                                "is_real_event": real or i % 2 == 0,
                                "region": "hormuz" if real else "red_sea",
                                "labeled_by": "line+author"}) + "\n")


def add_candidate(conn, i, region="hormuz", status="refined", queued=False, day="2026-03-02"):
    url = f"{region}-c{i}"
    conn.execute(
        "INSERT INTO candidates (gdelt_id, event_date, event_code, candidate_types, region,"
        " source_url, date_added, ingested_from, license, status, refined_tax, num_articles)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (f"{region}{i}", day, "190", json.dumps(["shipping_attack"]), region, url,
         day.replace("-", "") + "120000", "f", "commercial", status,
         VERSION if status != "new" else None, 1))
    if queued:
        conn.execute("INSERT INTO jev_queue VALUES (?)", (url,))


def frozen_db(path):
    conn = connect(path)
    gdelt.ensure_schema(conn)
    for i in range(5):
        add_candidate(conn, i, queued=True)
    add_candidate(conn, 9, region="red_sea", status="new", queued=True)  # other Region's work
    conn.commit()
    return conn


def test_frozen_when_queue_refined_and_eval_labeled(tmp_path):
    conn = frozen_db(tmp_path / "t.db")
    write_eval(tmp_path / "ev")
    st = hormuz.freeze_status(conn, tmp_path / "ev")
    assert st.frozen and st.queued == 5 and st.queue_left == 0
    assert st.lines()[0] == "frozen: true"


def test_not_frozen_with_unrefined_queue_items(tmp_path):
    conn = frozen_db(tmp_path / "t.db")
    add_candidate(conn, 7, status="new", queued=True)
    write_eval(tmp_path / "ev")
    st = hormuz.freeze_status(conn, tmp_path / "ev")
    assert not st.frozen and st.queue_left == 1
    assert st.lines()[0] == "frozen: false"


def test_not_frozen_before_the_queue_is_built(tmp_path):
    conn = connect(tmp_path / "t.db")
    gdelt.ensure_schema(conn)
    add_candidate(conn, 1)
    write_eval(tmp_path / "ev")
    st = hormuz.freeze_status(conn, tmp_path / "ev")
    assert not st.frozen and any("not been built" in r for r in st.reasons)


@pytest.mark.parametrize("sampled,labeled", [(100, 99), (0, 0), (99, 99)])
def test_not_frozen_until_eval_is_100_of_100(tmp_path, sampled, labeled):
    conn = frozen_db(tmp_path / "t.db")
    if sampled:
        write_eval(tmp_path / "ev", sampled, labeled)
    st = hormuz.freeze_status(conn, tmp_path / "ev")
    assert not st.frozen and any("eval set" in r for r in st.reasons)


def test_eval_gate_marks_noisy_events_below_70_percent(tmp_path):
    write_eval(tmp_path / "ok", n_real=90)
    write_eval(tmp_path / "bad", n_real=75)  # 75% observed, Wilson lower ~0.66
    ok, bad = hormuz.eval_gate(tmp_path / "ok"), hormuz.eval_gate(tmp_path / "bad")
    assert ok.lower == pytest.approx(0.8256, abs=1e-3) and not ok.noisy
    assert bad.lower < 0.70 and bad.noisy
    assert hormuz.eval_gate(tmp_path / "missing").noisy  # unknown precision is not a pass


def test_runners_refuse_before_freeze_and_never_load_prices(tmp_path, monkeypatch, capsys):
    db = tmp_path / "t.db"
    frozen_db(db).close()
    write_eval(tmp_path / "ev", n_labeled=50)
    monkeypatch.setenv("TREMOR_DB", str(db))
    monkeypatch.setattr(hormuz, "EVAL_DIR", tmp_path / "ev")

    def boom(*a, **k):
        raise AssertionError("prices loaded before the freeze")

    monkeypatch.setattr("tremor.prices.load_prices", boom)
    for argv in (["hormuz", "a", "--final"], ["hormuz", "c", "--final"],
                 ["shocks", "--region", "hormuz", "--final"]):
        assert cli.main(argv) == 2
        assert "Refusing to run before the data freeze" in capsys.readouterr().out
    assert cli.main(["hormuz", "--freeze-status"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("frozen: false") and "50/100 labeled" in out
    assert cli.main(["shocks", "--region", "hormuz", "--freeze-status"]) == 0
    assert "frozen: false" in capsys.readouterr().out


def test_no_override_flag_exists():
    for argv in (["hormuz", "a", "--final", "--force"], ["shocks", "--anyway"]):
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(argv)


# ---------------------------------------------------------------- Family A


def family_a_fixture():
    """20 Hormuz shipping-attack Episodes with a planted BNO effect, 5 military strikes (too few)
    and no chokepoint disruptions. 100 trading days apart, so placebo dates remain."""
    d = days(20, start="2012-09-03", step=100)
    evs = [ev(i, x) for i, x in enumerate(d)]
    evs += [ev(100 + i, x, etype="military_strike") for i, x in enumerate(d[:5])]
    # A follow-up attack 3 trading days later is in the same Episode: not a new start.
    evs += [ev(200 + i, (pd.Timestamp(x) + pd.offsets.BDay(3)).date()) for i, x in
            enumerate(d[:4])]
    evs += [ev(300, d[3], region="red_sea")]  # another Region: ignored
    return evs, prices(effect_days=d, n_days=2200)


def test_family_a_thirty_tests_bh_per_type_and_placebo():
    evs, px = family_a_fixture()
    res = hormuz.family_a(evs, px, CFG, draws=200)
    assert len(res) == 30
    by = {(r.test, r.asset, r.day): r for r in res}
    for t in shocks.FIRST_SLICE:
        assert sum(r.test == t for r in res) == 10
    bno = by[("shipping_attack", "BNO", 5)]
    assert bno.n_a == 20  # Episode starts, not the 24 Events
    assert bno.mean_a == pytest.approx(0.05, abs=0.015)
    assert bno.significant and bno.q_value < 0.05 and bno.placebo_p < 0.05
    assert bno.ci_low < bno.mean_a < bno.ci_high and bno.mde > 0
    # within-type BH (10 tests) is never stricter than BH across all 30
    assert all(r.q_value <= r.q_all + 1e-12 for r in res)
    strikes = [r for r in res if r.test == "military_strike"]
    assert all(r.p_value == 1.0 and r.n_a == 5 and not r.significant for r in strikes)
    choke = [r for r in res if r.test == "chokepoint_disruption"]
    assert all(r.n_a == 0 and r.p_value == 1.0 for r in choke)
    assert sum(r.significant for r in res) <= 3  # noise Assets stay quiet


def test_family_a_needs_the_placebo_too():
    evs, px = family_a_fixture()
    res = hormuz.family_a([e for e in evs if e.event_type == "shipping_attack"], px, CFG,
                          draws=50)
    assert all(r.placebo_p is not None for r in res if r.test == "shipping_attack")
    no_placebo = [r for r in res if r.placebo_p is None]
    assert no_placebo and not any(r.significant for r in no_placebo)


# ---------------------------------------------------------------- Family C


def family_c_fixture():
    hz_days, rs_days = days(30, offset=0), days(30, offset=15)
    hz = [ev(i, d) for i, d in enumerate(hz_days)]
    rs = [ev(i, d, region="red_sea") for i, d in enumerate(rs_days)]
    rs.append(ev(99, hz_days[2], region="red_sea"))  # a shared day, 1-1: the Red Sea wins
    feats = {e.source_url: {"vessel_damaged": 0.9 if i % 2 else 0.1, "energy_target": 0.1,
                            "escalation": 0.5} for i, e in enumerate(hz + rs)}
    return hz + rs, feats, prices(effect_days=hz_days)  # oil moves after Hormuz attacks only


def test_family_c_thirteen_tests_one_family_and_h4():
    evs, feats, px = family_c_fixture()
    res = hormuz.family_c(evs, feats, px, CFG)
    assert len(res) == 13
    assert [r.test for r in res].count("H4") == 2
    assert {r.test for r in res} == {"H1p", "H2p", "H3p", "H4"}
    h4 = {r.day: r for r in res if r.test == "H4"}
    assert h4[5].n_a == 29 and h4[5].n_b == 31  # the tied day went to the Red Sea only
    assert h4[5].significant and h4[5].diff > 0.03
    assert h4[5].ci_low < h4[5].diff < h4[5].ci_high
    h3 = [r for r in res if r.test == "H3p"]
    assert all(r.p_value == 1.0 and r.n_a == 0 for r in h3)  # every escalation answer unsure
    h2 = [r for r in res if r.test == "H2p"]
    assert all(r.n_a == 0 and r.n_b > 0 for r in h2)


def test_family_c_end_to_end_after_freeze_records_date_count_and_gate(
        tmp_path, monkeypatch, capsys):
    """The whole CLI path on a synthetic, frozen database whose eval gate fails."""
    db = tmp_path / "t.db"
    conn = frozen_db(db)
    evs, feats, px = family_c_fixture()
    save_events(conn, evs)
    conn.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?)",
                     [(t, d.date().isoformat(), float(v), "synthetic", "commercial", "x")
                      for t in px.columns for d, v in px[t].items()])
    from tremor import jev
    conn.executescript(jev.SCHEMA)
    conn.executemany("INSERT INTO jev_answers VALUES (?, 'features', 'm', ?, 0, 'x')",
                     [(u, json.dumps(f)) for u, f in feats.items()])
    conn.commit()
    write_eval(tmp_path / "ev", n_real=60)
    monkeypatch.setenv("TREMOR_DB", str(db))
    monkeypatch.setattr(hormuz, "EVAL_DIR", tmp_path / "ev")
    assert cli.main(["hormuz", "c"]) == 2  # frozen, but --final not given
    assert "Pass --final" in capsys.readouterr().out
    assert cli.main(["hormuz", "c", "--final"]) == 0
    out = capsys.readouterr().out
    assert "Family C, run 20" in out and "30 red_sea, 30 hormuz" not in out
    assert "31 red_sea" in out and "30 hormuz" in out and "NOISY EVENTS" in out
    rows = conn.execute("SELECT family, n_events, noisy, run_at FROM hormuz_tests").fetchall()
    assert len(rows) == 13 and {r[:3] for r in rows} == {("C", 61, 1)}
    assert cli.main(["shocks", "--region", "hormuz", "--final"]) == 0
    out = capsys.readouterr().out
    assert "hormuz: 30 Events" in out and "95% CI" in out and "MDE" in out
    got = conn.execute("SELECT DISTINCT region, n_events, noisy FROM shock_tests").fetchall()
    assert got == [("hormuz", 30, 1)]
