"""Command-line entry point: `tremor <command>`."""

from __future__ import annotations

import argparse
import json
import sys

from tremor.config import load_config, load_dotenv


def cmd_info(args: argparse.Namespace) -> int:
    cfg = load_config()
    print(f"storage:   {cfg.storage_path}")
    print(f"benchmark: {cfg.benchmark}")
    print("assets:    " + ", ".join(a.ticker for a in cfg.assets))
    print(f"models:    refinement={cfg.refinement_model}  rationale={cfg.rationale_model}")
    return 0


def cmd_prices(args: argparse.Namespace) -> int:
    from tremor.prices import YFinanceSource, first_trade_dates, update_prices
    from tremor.storage import connect

    cfg = load_config()
    conn = connect(cfg.storage_path)
    added = update_prices(conn, YFinanceSource(), cfg.tickers)
    firsts = first_trade_dates(conn)
    for t in cfg.tickers:
        print(f"{t:5} +{added[t]:5} rows   history from {firsts.get(t, '-')}")
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    from tremor.events import load_seed_events, save_events
    from tremor.storage import connect

    cfg = load_config()
    n = save_events(connect(cfg.storage_path), load_seed_events())
    print(f"loaded {n} seed Events")
    return 0


def cmd_chart(args: argparse.Namespace) -> int:
    from pathlib import Path

    from tremor.analysis import analyze_group
    from tremor.charts import plot_study, save
    from tremor.events import load_events
    from tremor.prices import load_prices
    from tremor.storage import connect
    from tremor.taxonomy import default_taxonomy

    cfg = load_config()
    tax = default_taxonomy()
    conn = connect(cfg.storage_path)
    prices = load_prices(conn, cfg.tickers)
    events = load_events(conn)
    by_asset = analyze_group(args.type, args.region, events, prices, cfg)
    results = [by_asset[a.ticker] for a in cfg.assets]
    title = f"{tax.event_type(args.type).name}s, {tax.region(args.region).name}: average CAR at Episode starts"
    names = {a.ticker: a.category for a in cfg.assets}
    out = Path(args.out)
    for theme in ("light", "dark"):
        path = out.with_name(f"{out.stem}-{theme}{out.suffix}")
        save(plot_study(results, title, names, theme), path)
        print(f"wrote {path}")
    return 0


def cmd_gdelt(args: argparse.Namespace) -> int:
    from datetime import date, timedelta

    from tremor import gdelt
    from tremor.storage import connect
    from tremor.taxonomy import default_taxonomy

    cfg = load_config()
    conn = connect(cfg.storage_path)
    gdelt.ensure_schema(conn)
    tax = default_taxonomy() if args.all else default_taxonomy().first_slice()
    scope = None
    if getattr(args, "region", None):  # a new Region's own pass over the files
        tax = default_taxonomy().for_region(args.region)
        scope = args.region
    if args.action == "backfill":
        start = date.fromisoformat(args.start)
        end = date.fromisoformat(args.end) if args.end else date.today() - timedelta(days=1)
        print(f"backfilling GDELT 1.0 daily files {start} → {end}")
        print(f"kept {gdelt.backfill(conn, tax, start, end, workers=args.workers, scope=scope)} Candidates")
    elif args.action == "pull":
        print(f"kept {gdelt.pull_latest(conn, tax)} Candidates from GDELT 2.0")
    for region, types, n, urls in gdelt.candidate_counts(conn):
        print(f"{region:16} {types:60} {n:7} rows {urls:7} urls")
    return 0


def cmd_refine(args: argparse.Namespace) -> int:
    import os

    from tremor import gdelt
    from tremor.refine import ClaudeRefiner, FakeRefiner, refine_candidates
    from tremor.storage import connect
    from tremor.taxonomy import default_taxonomy

    cfg = load_config()
    conn = connect(cfg.storage_path)
    gdelt.ensure_schema(conn)
    workers = 4
    if args.fake:
        refiner = FakeRefiner()
    elif args.engine == "codex":
        from tremor.codex_refine import CodexRefiner

        refiner, workers = CodexRefiner(), args.workers or 6
    elif args.engine == "agy":
        from tremor.codex_refine import AgyRefiner

        refiner, workers = AgyRefiner(args.model) if args.model else AgyRefiner(), 4
    elif os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        refiner = ClaudeRefiner(cfg.refinement_model)
    else:
        print("No Anthropic credentials found (set ANTHROPIC_API_KEY). Use --fake for a dry run.")
        return 2
    region = args.region
    tax = (default_taxonomy().first_slice() if region == "red_sea"
           else default_taxonomy().for_region(region))
    stats = refine_candidates(
        conn, cfg, tax, refiner, region=region,
        purpose="backfill" if args.backfill else "refine",
        per_day_per_type=args.per_day, since=args.since, limit=args.limit,
        workers=args.workers or workers, oldest_first=args.oldest_first,
    )
    print(stats)
    if "stopped" in stats:  # e.g. the Codex usage limit; exit 75 (EX_TEMPFAIL) so a supervisor
        print(f"CODEX_LIMIT: {stats['stopped']}")  # can wait for the reset and rerun
        return 75
    return 0


def cmd_recommend(args: argparse.Namespace) -> int:
    import os

    from tremor.analysis import analyze_event, episodes_for
    from tremor.events import load_events
    from tremor.prices import load_prices
    from tremor.recommend import ClaudeExplainer, FakeExplainer, recommend, save_recommendations
    from tremor.storage import connect

    cfg = load_config()
    if not cfg.recommendations_enabled:
        print("Recommendations are switched off in config/tremor.toml (ADR-0004).")
        return 0
    conn = connect(cfg.storage_path)
    prices = load_prices(conn, cfg.tickers)
    events = load_events(conn)
    episodes = episodes_for(events, prices, cfg)
    if args.fake:
        explainer = FakeExplainer()
    elif os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        explainer = ClaudeExplainer(cfg.rationale_model)
    else:
        explainer = None
        print("(no Anthropic credentials: deterministic Recommendations only, no rationale)")
    by_id = {e.id: e for e in events}
    targets = [ep.first for ep in episodes][-args.latest:]
    for target in targets:
        analysis = analyze_event(target, events, prices, cfg, episodes)
        from tremor.sensors import context_text

        ctx = context_text(conn, target.region, target.occurred_on)
        recs = recommend(analysis, by_id, explainer, conn, context=ctx)
        save_recommendations(conn, recs)
        print(f"{target.occurred_on} {target.title[:70]}")
        for r in recs:
            if r.exists:
                print(f"   {r.asset:5} {r.stance:11} {r.horizon_days:2}d  CAR {r.mean_car*100:+.2f}%"
                      f"  N={r.n}  Confidence {r.confidence}")
            else:
                print(f"   {r.asset:5} no Recommendation: {r.no_rec_reason}")
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    from tremor.backtest import run_backtest, save_backtest, summarize
    from tremor.events import load_events
    from tremor.prices import load_prices
    from tremor.storage import connect

    cfg = load_config()
    conn = connect(cfg.storage_path)
    calls = run_backtest(load_events(conn), load_prices(conn, cfg.tickers), cfg)
    save_backtest(conn, calls)
    from tremor.scoring import score_live

    scored = score_live(conn, load_prices(conn, cfg.tickers), cfg)
    print(f"{len(calls)} back-tested calls (deterministic Stance/Confidence, no look-ahead); "
          f"{scored} live Recommendations newly scored")
    if calls:
        print(summarize(calls).to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    return 0


def cmd_placebo(args: argparse.Namespace) -> int:
    from tremor.analysis import analyze_group
    from tremor.events import load_events
    from tremor.prices import load_prices
    from tremor.robustness import placebo
    from tremor.storage import connect

    cfg = load_config()
    conn = connect(cfg.storage_path)
    events = load_events(conn)
    if args.origin != "all":
        events = [e for e in events if e.origin == args.origin]
    prices = load_prices(conn, cfg.tickers)
    results = analyze_group(args.type, args.region, events, prices, cfg)
    all_days = [e.occurred_on for e in load_events(conn)]  # placebo windows avoid every Event
    print(f"Placebo test: {args.type} in {args.region} ({args.origin} Events), "
          f"{args.draws} random draws per Asset and day\n")
    print(f"{'Asset':6} {'day':>4} {'N':>3} {'mean CAR':>9} {'p':>6} {'q':>6} "
          f"{'chance p<.05':>13} {'placebo p':>10}")
    for asset, r in results.items():
        for day in cfg.event_study.headline_days:
            res = placebo(prices, r, all_days, asset, cfg.benchmark, cfg.event_study, day,
                          draws=args.draws)
            if res is None:
                print(f"{asset:6} {day:>4} {r.n:>3}  (not enough Comparables or placebo days)")
                continue
            h = r.headlines[day]
            q = "–" if h.q_value is None else f"{h.q_value:.2f}"
            print(f"{asset:6} {day:>+4} {r.n:>3} {res.real_mean_car:>+8.2%} {res.real_p:>6.2f} "
                  f"{q:>6} {res.rejection_rate:>12.0%} {res.empirical_p:>10.3f}")
    print("\nchance p<.05: how often random dates look 'significant' with the same N."
          "\nplacebo p: share of random-date averages at least as extreme as the real one.")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    import os

    from tremor import evalset, gdelt
    from tremor.refine import SPEND_SCHEMA, ClaudeRefiner, FakeRefiner
    from tremor.storage import connect
    from tremor.taxonomy import default_taxonomy

    cfg = load_config()
    conn = connect(cfg.storage_path)
    gdelt.ensure_schema(conn)
    conn.executescript(SPEND_SCHEMA)
    if args.action == "sample":
        added = evalset.sample(conn, "red_sea", n=args.n, seed=args.seed, split=args.split)
        print(f"added {added} {args.split} items to the Eval set")
    elif args.action == "examples":
        from tremor import panel
        from tremor.refine import EXAMPLES_PATH

        evalset.ensure_schema(conn)
        picked = panel.select_examples(conn, n=args.n if args.n != 100 else 16)
        EXAMPLES_PATH.write_text(json.dumps(picked, indent=2, ensure_ascii=False) + "\n")
        kept = sum(e["keep"] for e in picked)
        print(f"wrote {len(picked)} worked examples ({kept} kept Events) to {EXAMPLES_PATH}")
    elif args.action == "panel":
        from tremor import panel

        model = args.model or panel.DEFAULT_MODEL
        tax = default_taxonomy().first_slice()
        evalset.ensure_schema(conn)
        print("fetching Eval set articles…")
        items = panel.gather(conn)
        conn.executemany("UPDATE eval_items SET headline = ? WHERE source_url = ?",
                         [(it["headline"], it["source_url"]) for it in items])
        conn.commit()
        print(f"running the Codex panel ({model}) on {len(items)} items…")
        for lab in panel.run_panel(tax, items, codex=lambda p, s: panel.run_codex(p, s, model)):
            if evalset.has_author_label(conn, lab["source_url"]):
                continue  # hand labels always win over the panel (ADR-0025)
            evalset.save_label(conn, lab["source_url"], lab["is_real"], lab["event_type"],
                               lab["region"], duplicate=False, note=lab["note"],
                               labeled_by=f"panel:{model}")
    elif args.action == "jev":
        if not os.environ.get("TYPESAFE_API_KEY"):
            print("Set TYPESAFE_API_KEY in .env first.")
            return 2
        res = evalset.score_jev(conn, default_taxonomy().first_slice(), split=args.split)
        out = cfg.storage_path.parent / f"jev-eval-{args.split}.json"
        out.write_text(json.dumps(res, indent=1))
        print(f"Jev on {res['n']} test items, {res['tokens']:,} input tokens "
              f"(~${res['tokens'] * 0.042 / 1e6:.4f}); raw answers in {out}")
        for yes, m in res["keep"].items():
            print(f"  keep at >= {yes}: precision {m['precision'] or 0:.0%}  "
                  f"recall {m['recall'] or 0:.0%}  ({m['kept']} kept)")
        for low, m in res["prefilter"].items():
            print(f"  pre-filter at {low}: forwards {m['forwarded'] or 0:.0%} of articles, "
                  f"keeps {m['keeps_forwarded'] or 0:.0%} of the real Events")
    elif args.action == "score":
        if args.fake:
            refiner = FakeRefiner()
        elif args.engine in ("codex", "agy"):
            from tremor.codex_refine import AgyRefiner, CodexRefiner

            cls = CodexRefiner if args.engine == "codex" else AgyRefiner
            refiner = cls(args.model) if args.model else cls()
        elif os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            refiner = ClaudeRefiner(args.model or cfg.refinement_model)
        else:
            print("No Anthropic credentials found (set ANTHROPIC_API_KEY). Use --fake to test.")
            return 2
        s = evalset.score(conn, cfg, default_taxonomy().first_slice(), refiner, split=args.split)

        def fmt(x):
            return "–" if x is None else f"{x:.0%}"

        print(f"{s.run_id}: n={s.n}  real-vs-noise {fmt(s.real_accuracy)}  "
              f"Event type {fmt(s.type_accuracy)}  Region {fmt(s.region_accuracy)}  "
              f"noise rejected {fmt(s.noise_rejection)}")
        print(f"  pipeline: kept-Event precision {fmt(s.keep_precision)}  "
              f"recall {fmt(s.keep_recall)}")
    done, total = evalset.progress(conn)
    print(f"labeled {done} / {total}")
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    from tremor import audit
    from tremor.codex_refine import AgyRefiner
    from tremor.storage import connect
    from tremor.taxonomy import default_taxonomy

    cfg = load_config()
    conn = connect(cfg.storage_path)
    if args.engine == "claude":  # Gemini is unavailable (account disabled 2026-11-20)
        from tremor.refine import ClaudeRefiner

        checker = ClaudeRefiner(args.model or cfg.refinement_model)
    else:
        checker = AgyRefiner(args.model) if args.model else AgyRefiner()
    r = audit.run(conn, cfg, default_taxonomy().first_slice(), checker, n=args.n, seed=args.seed,
                  workers=args.workers, queued_only=args.queued_only)
    print(f"{r.run_id}: n={r.n}  keep/reject agreement {r.keep_agreement:.0%}  "
          f"kappa {r.kappa:.2f}  same Event type when both keep "
          f"{'–' if r.type_agreement is None else f'{r.type_agreement:.0%}'}")
    print(f"  both keep {r.both_keep}  only Codex keeps {r.only_codex}  "
          f"only checker keeps {r.only_checker}  both reject {r.neither}")
    for row in audit.disagreements(conn, r.run_id):
        who = "Codex keeps" if row[1] else "checker keeps"
        print(f"  [{who}] {row[0] or row[6]}\n      checker: {row[4]}: {(row[5] or '')[:160]}")
    return 0


def cmd_jev(args: argparse.Namespace) -> int:
    """Jev jobs (ADR-0031): screen the whole Candidate pool, or answer feature questions."""
    import os

    from tremor import jev
    from tremor.refine import fetch_article
    from tremor.storage import connect

    if not os.environ.get("TYPESAFE_API_KEY"):
        print("Set TYPESAFE_API_KEY in .env first.")
        return 2
    cfg = load_config()
    conn = connect(cfg.storage_path)
    conn.executescript(jev.SCHEMA)
    if args.action in ("screen", "validate"):
        done = set(jev.answers(conn, "screen"))
        if args.action == "validate":
            rows = conn.execute(
                "SELECT source_url, MAX(actor1), MAX(actor2), MAX(place) FROM candidates"
                " WHERE source_url IN (SELECT source_url FROM eval_items) GROUP BY source_url"
            ).fetchall()
        else:  # ranks 4..max-rank per day and type: just below what the backfill refines
            from tremor.refine import pick_candidates
            from tremor.taxonomy import default_taxonomy

            ver = default_taxonomy().first_slice().version
            rows = [(c["source_url"], c["actor1"], c["actor2"], c["place"])
                    for c in pick_candidates(conn, "red_sea", args.max_rank,
                                             taxonomy_version=ver)
                    if c["rk"] > 3]
        todo = [(u, jev.screen_state({"source_url": u, "actor1": a1, "actor2": a2, "place": pl}))
                for u, a1, a2, pl in rows if u not in done][: args.limit]
        print(f"screening {len(todo):,} Candidate URLs by headline…")
        print(jev.run(conn, "screen", todo, workers=args.workers))
        if args.action == "validate":
            ans = jev.answers(conn, "screen")
            for split in ("teach", "test"):
                labels = conn.execute(
                    "SELECT i.source_url, l.is_real_event, l.region, json_extract(i.candidate,"
                    " '$.region') FROM eval_items i JOIN eval_labels l USING (source_url)"
                    " WHERE l.unsure = 0 AND i.split = ?", (split,)).fetchall()
                keep = [u for u, real, reg, cr in labels if real and reg == cr and u in ans]
                n = sum(u in ans for u, *_ in labels)
                for low in (0.05, 0.1, 0.2, 0.3, 0.5):
                    fwd = {u for u, *_ in labels if u in ans and jev.pass_on(ans[u], low)}
                    print(f"  {split} @ {low}: passes {len(fwd) / n:.0%} of {n}, "
                          f"keeps {sum(u in fwd for u in keep) / max(len(keep), 1):.0%} "
                          f"of {len(keep)} real Events")
    elif args.action == "queue":
        from tremor import gdelt
        from tremor.event_study import daily_returns
        from tremor.prices import load_prices

        gdelt.ensure_schema(conn)
        cal = daily_returns(load_prices(conn, cfg.tickers), cfg.benchmark).index
        urls = jev.episode_start_candidates(conn, cal, cfg.event_study.episode_gap_trading_days,
                                            low=args.low)
        if args.dry_run:
            print(f"{len(urls):,} Candidates would join the refinement queue (dry run)")
            return 0
        conn.execute("DELETE FROM jev_queue")
        conn.executemany("INSERT OR IGNORE INTO jev_queue VALUES (?)", [(u,) for u in urls])
        conn.commit()
        print(f"queued {len(urls):,} possible Episode starts for refinement")
    else:  # features
        done = set(jev.answers(conn, "features"))
        evs = [r for r in conn.execute(
            "SELECT source_url, occurred_on FROM events WHERE source_url != '' AND region ="
            " 'red_sea'").fetchall() if r[0] not in done][: args.limit]
        print(f"fetching {len(evs):,} Event articles…")
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=16) as pool:
            arts = list(pool.map(lambda r: fetch_article(r[0], r[1]), evs))
        todo = [(u, {"article": {"headline": a.title, "text": (a.text or "")[:jev.MAX_CHARS]}})
                for (u, _), a in zip(evs, arts)]
        print(f"asking feature questions for {len(todo):,} Events…")
        print(jev.run(conn, "features", todo, workers=args.workers))
    return 0


def _readonly(path):
    """A read-only connection: --freeze-status never writes to the database."""
    import sqlite3

    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _hormuz_guard(conn, final: bool, family: str) -> bool:
    """The data freeze of docs/preregistration-hormuz.md (section 2). True only when frozen and
    --final was passed; otherwise prints why not. There is no override."""
    from tremor import hormuz

    st = hormuz.freeze_status(conn)
    if st.frozen and final:
        return True
    print(f"These are the pre-registered Hormuz tests, Family {family} "
          "(docs/preregistration-hormuz.md): they run once, after the data freeze, and are "
          "reported whatever they show.")
    print("\n".join(st.lines()))
    print("Pass --final to run them." if st.frozen else "Refusing to run before the data freeze.")
    return False


SHOCK_COLUMNS = {  # added after the Red Sea run; its rows keep region = 'red_sea'
    "region": "TEXT NOT NULL DEFAULT 'red_sea'", "diff": "REAL", "ci_low": "REAL",
    "ci_high": "REAL", "mde": "REAL", "n_events": "INTEGER", "noisy": "INTEGER"}


def ensure_shock_tests(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS shock_tests (
        run_at TEXT, hypothesis TEXT, feature TEXT, asset TEXT, day INTEGER, n_yes INTEGER,
        n_no INTEGER, mean_yes REAL, mean_no REAL, p_value REAL, q_value REAL,
        significant INTEGER, note TEXT)""")
    have = {r[1] for r in conn.execute("PRAGMA table_info(shock_tests)")}
    for col, typ in SHOCK_COLUMNS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE shock_tests ADD COLUMN {col} {typ}")
    conn.commit()


def cmd_shocks(args: argparse.Namespace) -> int:
    """The pre-registered feature tests: ADR-0031 for the Red Sea, Family B of
    docs/preregistration-hormuz.md for Hormuz. Run once, on the complete history."""
    from datetime import UTC, datetime

    from tremor import hormuz, jev, shocks
    from tremor.events import load_events
    from tremor.prices import load_prices
    from tremor.refine import pick_candidates
    from tremor.storage import connect
    from tremor.taxonomy import default_taxonomy

    cfg = load_config()
    if args.freeze_status:
        if args.region != hormuz.REGION:
            print(f"--freeze-status applies to the Hormuz tests (--region {hormuz.REGION}).")
            return 2
        print("\n".join(hormuz.freeze_status(_readonly(cfg.storage_path)).lines()))
        return 0
    conn = connect(cfg.storage_path)
    noisy = False
    if args.region == hormuz.REGION:
        if not _hormuz_guard(conn, args.final, "B"):
            return 2
        noisy = hormuz.eval_gate().noisy
    else:
        left = len(pick_candidates(conn, args.region, 3,
                                   taxonomy_version=default_taxonomy().first_slice().version))
        if not args.final or left:
            print("These are the pre-registered tests (ADR-0031): they run once, on the "
                  "complete history, and are reported whatever they show.")
            if left:
                print(f"The backfill isn't complete: {left:,} Candidates still to refine.")
            if not args.final:
                print("Pass --final to run them.")
            return 2
    events = load_events(conn)
    n_events = sum(e.region == args.region and e.event_type in shocks.FIRST_SLICE
                   for e in events)
    res = shocks.run(events, jev.answers(conn, "features"), load_prices(conn, cfg.tickers), cfg,
                     region=args.region)
    ensure_shock_tests(conn)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    conn.executemany(
        "INSERT INTO shock_tests (run_at, hypothesis, feature, asset, day, n_yes, n_no, "
        "mean_yes, mean_no, p_value, q_value, significant, note, region, diff, ci_low, ci_high, "
        "mde, n_events, noisy) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(now, r.hypothesis, r.feature, r.asset, r.day, r.n_yes, r.n_no, r.mean_yes, r.mean_no,
          r.p_value, r.q_value, int(r.significant), r.note, args.region, r.diff, r.ci_low,
          r.ci_high, r.mde, n_events, int(noisy)) for r in res])
    conn.commit()
    print(f"run {now}, {args.region}: {n_events:,} Events")
    if noisy:
        print(f"{hormuz.NOISY.upper()}: the eval gate failed, so no result feeds a trade rule.")
    for r in res:
        print(f"{r.hypothesis} {r.feature:15s} {r.asset:5s} +{r.day:<2d} yes {r.mean_yes:+.2%} "
              f"(n={r.n_yes})  no {r.mean_no:+.2%} (n={r.n_no})  diff {r.diff:+.2%} "
              f"95% CI [{r.ci_low:+.2%}, {r.ci_high:+.2%}]  MDE {r.mde:.2%}  "
              f"p={r.p_value:.3f} q={r.q_value:.3f} {'SIGNIFICANT' if r.significant else ''} "
              f"{r.note}")
    return 0


def cmd_hormuz(args: argparse.Namespace) -> int:
    """Families A and C of docs/preregistration-hormuz.md. Run once, after the data freeze."""
    from datetime import UTC, datetime

    from tremor import hormuz, jev
    from tremor.events import load_events
    from tremor.prices import load_prices
    from tremor.storage import connect

    cfg = load_config()
    if args.freeze_status:
        print("\n".join(hormuz.freeze_status(_readonly(cfg.storage_path)).lines()))
        return 0
    if args.family is None:
        print("Name a family (a or c), or pass --freeze-status.")
        return 2
    family = args.family.upper()
    conn = connect(cfg.storage_path)
    if not _hormuz_guard(conn, args.final, family):
        return 2
    gate = hormuz.eval_gate()
    events = load_events(conn)
    prices = load_prices(conn, cfg.tickers)
    per = hormuz.pooled_event_count(events)
    if family == "A":
        n_events = per[hormuz.REGION]
        res = hormuz.family_a(events, prices, cfg, draws=args.draws)
        counts = f"{n_events:,} Hormuz Events"
    else:
        n_events = sum(per.values())
        res = hormuz.family_c(events, jev.answers(conn, "features"), prices, cfg)
        counts = ", ".join(f"{n:,} {r}" for r, n in per.items()) + " Events (before pooling)"
    now = datetime.now(UTC).isoformat(timespec="seconds")
    hormuz.save(conn, res, now, n_events, gate.noisy)
    print(f"Family {family}, run {now}: {counts}")
    print(f"eval gate: real {gate.real}/{gate.labeled}, 95% Wilson lower {gate.lower:.1%}"
          + (f" -> {hormuz.NOISY.upper()}: no result feeds a trade rule" if gate.noisy else ""))
    for r in res:
        print(hormuz.format_result(r))
    return 0


def cmd_alpha(args: argparse.Namespace) -> int:
    """Profit research track (ADR-0032): fetch prices, search rules on discovery data."""
    import json

    from tremor import alpha, jev
    from tremor.events import load_events
    from tremor.refine import pick_candidates
    from tremor.storage import connect
    from tremor.taxonomy import default_taxonomy

    cfg = load_config()
    conn = connect(cfg.storage_path)
    if args.action == "fetch":
        print(alpha.fetch_prices(conn))
        return 0
    left = len(pick_candidates(conn, "red_sea", 3,
                               taxonomy_version=default_taxonomy().first_slice().version))
    if left and not args.anyway:
        print(f"The backfill isn't complete ({left:,} Candidates left). Every rule tried is "
              "logged and raises the bar for the rest, so wait, or pass --anyway.")
        return 2
    opens, closes = alpha.load_ohlc(conn)
    events = [e for e in load_events(conn, region="red_sea")]
    sets = alpha.signal_sets(conn, events, closes.index, cfg.event_study.episode_gap_trading_days,
                             jev.answers(conn, "features"))
    assets = [a for a in alpha.RESEARCH_TICKERS if a != "SPY"]
    results, daily = [], []
    for name, pairs in sets.items():
        known = [k for _, k in pairs]
        if name.startswith("all:"):  # intensity rules use every Event, held daily
            for asset in assets:
                for window in (10, 20):
                    for ratio in (1.0, 2.0):
                        daily.append(alpha.evaluate_intensity(conn, known, opens, asset, window,
                                                              ratio, name[4:]))
            continue
        for asset in assets:
            for hold in (1, 2, 5, 10, 20):
                for hedge in (False, True):
                    for direction in (1, -1):
                        rule = alpha.Rule(name, asset, hold, direction, hedge)
                        results.append(alpha.evaluate(conn, known, opens, closes, rule))
                    if hold <= 10:
                        for threshold in (0.02, 0.04):
                            results.append(alpha.evaluate_fade(
                                conn, name, pairs, opens, closes, asset, hold, threshold, hedge))
    conn.commit()
    promoted = alpha.promote(conn, results)
    promoted_daily = alpha.promote(conn, daily, min_n=250, period="discovery-daily")
    print(f"{len(results):,} per-trade and {len(daily):,} daily rules tried on discovery data; "
          f"{len(promoted)} and {len(promoted_daily)} clear the bar (ADR-0032).")
    for r in (promoted + promoted_daily)[:30]:
        print(f"  {r['rule']:60s} n={r['n']:4d} mean={r['mean']:+.2%} hit={r['hit']:.0%} "
              f"t={r['t']:.1f} DSR={r['dsr']:.2f}")
    out = {"tried": len(results) + len(daily), "promoted": promoted,
           "promoted_daily": promoted_daily,
           "top_by_t": sorted([r for r in results if r["t"] is not None and r["n"] >= 20],
                              key=lambda r: -r["t"])[:40]}
    (cfg.storage_path.parent / "alpha-discovery.json").write_text(json.dumps(out, indent=1))
    return 0


def cmd_paper(args: argparse.Namespace) -> int:
    """Paper trading (ADR-0033): switch a rule on, or show the ledger."""
    from tremor import paper
    from tremor.storage import connect

    conn = connect(load_config().storage_path)
    if args.action == "activate":
        spec = paper.Spec(args.signal, args.asset, args.hold, args.hedge, direction=args.direction)
        paper.activate(conn, args.rule_id, spec, args.why)
        print(f"active: {args.rule_id} {spec}")
        return 0
    for r, s, a in paper.rules(conn):
        print(f"rule {r}: {s} since {a}")
    led = paper.ledger(conn)
    print(led.to_string() if not led.empty else "no orders yet")
    print("order chain", "ok" if paper.chain_ok(conn) else "BROKEN")
    return 0


def cmd_jobs(args: argparse.Namespace) -> int:
    from tremor import jobs

    {"hourly": jobs.hourly, "daily": jobs.daily}[args.which]()
    return 0


def cmd_scheduler(args: argparse.Namespace) -> int:
    from tremor.jobs import run_scheduler

    run_scheduler()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tremor", description="Tracking Risk Events & Market Outcome Reactions"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("info", help="show the loaded configuration").set_defaults(func=cmd_info)
    sub.add_parser("prices", help="fetch new daily prices into the cache").set_defaults(
        func=cmd_prices
    )
    sub.add_parser("seed", help="load the hand-entered seed Events").set_defaults(func=cmd_seed)
    chart = sub.add_parser("chart", help="save an event-study chart (light + dark PNG)")
    chart.add_argument("--type", default="shipping_attack", help="Event type id")
    chart.add_argument("--region", default="red_sea", help="Region id")
    chart.add_argument("--out", default="docs/charts/event-study.png")
    chart.set_defaults(func=cmd_chart)
    g = sub.add_parser("gdelt", help="ingest GDELT Candidates")
    g.add_argument("action", choices=["backfill", "pull", "stats"])
    g.add_argument("--start", default="2015-01-01")
    g.add_argument("--end", default=None, help="default: yesterday")
    g.add_argument("--workers", type=int, default=6)
    g.add_argument("--all", action="store_true", help="every Region and type, not just the first slice")
    g.add_argument("--region", default=None,
                   help="backfill one other Region (first-slice Event types), tracked separately")
    g.set_defaults(func=cmd_gdelt)
    rf = sub.add_parser("refine", help="LLM-refine Candidates into Events")
    rf.add_argument("--region", default="red_sea", help="Region id (default red_sea)")
    rf.add_argument("--fake", action="store_true", help="dry run with the deterministic refiner")
    rf.add_argument("--backfill", action="store_true", help="charge the one-time backfill budget")
    rf.add_argument("--per-day", type=int, default=3, help="most-covered URLs per day and type")
    rf.add_argument("--since", default=None, help="only Candidates on/after this ISO date")
    rf.add_argument("--limit", type=int, default=None)
    rf.add_argument("--engine", choices=["claude", "codex", "agy"], default="claude",
                    help="codex / agy: refine with Codex or Antigravity CLI (backfills, ADR-0027)")
    rf.add_argument("--model", default=None, help="agy: model id (default gemini-3.8-flash-high)")
    rf.add_argument("--oldest-first", action="store_true",
                    help="work from the oldest Candidates, so two engines meet in the middle")
    rf.add_argument("--workers", type=int, default=None, help="parallel calls / Codex sessions")
    rf.set_defaults(func=cmd_refine)
    rc = sub.add_parser("recommend", help="Recommendations for the latest Episode starts")
    rc.add_argument("--latest", type=int, default=3)
    rc.add_argument("--fake", action="store_true", help="template rationale instead of Claude")
    rc.set_defaults(func=cmd_recommend)
    sub.add_parser("backtest", help="back-test Recommendations without look-ahead").set_defaults(
        func=cmd_backtest
    )
    pl = sub.add_parser("placebo", help="event study on random non-event dates (ADR-0028)")
    pl.add_argument("--type", default="shipping_attack")
    pl.add_argument("--region", default="red_sea")
    pl.add_argument("--origin", choices=["all", "seed", "gdelt"], default="all")
    pl.add_argument("--draws", type=int, default=1000)
    pl.set_defaults(func=cmd_placebo)
    ev = sub.add_parser("eval", help="the Eval set: sample items, then score a refiner")
    ev.add_argument("action", choices=["sample", "panel", "examples", "score", "progress",
                                       "jev"],
                    help="panel: label the Eval set with the Codex labeler/skeptic/judge panel")
    ev.add_argument("--n", type=int, default=100)
    ev.add_argument("--split", choices=["test", "teach"], default="test",
                    help="sample: 'teach' items supply worked examples and are never scored")
    ev.add_argument("--seed", type=int, default=7)
    ev.add_argument("--fake", action="store_true")
    ev.add_argument("--engine", choices=["claude", "codex", "agy"], default="claude",
                    help="score: which engine refines the Eval items")
    ev.add_argument("--model", default=None,
                    help="score: refinement model to compare; panel: Codex model")
    ev.set_defaults(func=cmd_eval)
    au = sub.add_parser("audit", help="re-check Codex's history decisions with Gemini (ADR-0029)")
    au.add_argument("--n", type=int, default=100)
    au.add_argument("--seed", type=int, default=11)
    au.add_argument("--model", default=None, help="model id (agy or Claude)")
    au.add_argument("--workers", type=int, default=4)
    au.add_argument("--engine", choices=["agy", "claude"], default="agy")
    au.add_argument("--queued-only", action="store_true",
                    help="only Candidates that came in through the Jev queue")
    au.set_defaults(func=cmd_audit)
    jv = sub.add_parser("jev", help="Jev jobs: full-pool headline screen, Event features")
    jv.add_argument("action", choices=["validate", "screen", "features", "queue"])
    jv.add_argument("--limit", type=int, default=None)
    jv.add_argument("--workers", type=int, default=16)
    jv.add_argument("--max-rank", type=int, default=10, help="screen: deepest rank per day/type")
    jv.add_argument("--low", type=float, default=0.2, help="queue: screen pass threshold")
    jv.add_argument("--dry-run", action="store_true", help="queue: count only")
    jv.set_defaults(func=cmd_jev)
    sh = sub.add_parser("shocks", help="the pre-registered shock-feature tests (ADR-0031)")
    sh.add_argument("--final", action="store_true", help="run them (once, on complete history)")
    sh.add_argument("--region", default="red_sea",
                    help="red_sea (ADR-0031) or hormuz (Family B, after the data freeze)")
    sh.add_argument("--freeze-status", action="store_true",
                    help="only print the Hormuz data-freeze state (reads no prices)")
    sh.set_defaults(func=cmd_shocks)
    hz = sub.add_parser("hormuz", help="pre-registered Hormuz Families A and C "
                        "(docs/preregistration-hormuz.md)")
    hz.add_argument("family", nargs="?", choices=["a", "c"],
                    help="a: reactions at Episode starts; c: pooled Red Sea + Hormuz")
    hz.add_argument("--final", action="store_true", help="run (once, after the data freeze)")
    hz.add_argument("--freeze-status", action="store_true",
                    help="only print the data-freeze state (reads no prices)")
    hz.add_argument("--draws", type=int, default=1000, help="placebo draws (Family A)")
    hz.set_defaults(func=cmd_hormuz)
    al = sub.add_parser("alpha", help="profit research: trade rules, locked holdout (ADR-0032)")
    al.add_argument("action", choices=["fetch", "discover"])
    al.add_argument("--anyway", action="store_true", help="search before the backfill is done")
    al.set_defaults(func=cmd_alpha)
    pp = sub.add_parser("paper", help="paper trading: activate a rule, or show the ledger")
    pp.add_argument("action", choices=["status", "activate"])
    pp.add_argument("--rule-id")
    pp.add_argument("--signal")
    pp.add_argument("--asset")
    pp.add_argument("--hold", type=int)
    pp.add_argument("--direction", type=int, default=1, choices=[1, -1])
    pp.add_argument("--hedge", action="store_true")
    pp.add_argument("--why", default="")
    pp.set_defaults(func=cmd_paper)
    jb = sub.add_parser("jobs", help="run a scheduled job once")
    jb.add_argument("which", choices=["hourly", "daily"])
    jb.set_defaults(func=cmd_jobs)
    sub.add_parser("scheduler", help="run the hourly/daily jobs forever").set_defaults(
        func=cmd_scheduler
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
