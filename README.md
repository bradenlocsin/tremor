# TREMOR

**Tracking Risk Events & Market Outcome Reactions.** TREMOR turns geopolitical events into evidence about how markets react, using classic event studies (market-model abnormal returns) over comparable past events, with AI handling event classification and explanation.

> Built with Claude Code and Codex, under my direction. First slice: the Red Sea / Bab-el-Mandeb, 2015 to November 2026.

## Results

I asked two questions, and the answer to both was no.

**Do worse attacks move markets more?** Not in this data. I had 11 tests written down before seeing any results, then ran them once on the full history: more than 5,400 news reports of Red Sea attacks, strikes and shipping disruptions. Many reports cover the same attack, so each test only counts reports at least 5 trading days apart. None was significant. After correcting for running 11 tests, every q-value was 0.955.

**Is there a trading rule that works?** I found no reliable edge. The search tried 6,720 rules on 2015 to November 2025. The best one bought the defense ETF ITA for 2 days after a military strike episode started, and made 0.92% a trade after costs over 22 trades. I had the trade search (6,480 of those rules) rerun 200 times on random dates, and 12.5% of the runs found a rule at least that strong. So luck could explain it. The probability of overfitting came out at 58%. I kept the rule only as a paper-trading experiment, and the last year of data is still locked and unused.

The full record is in Parts 8 to 10 of the [project log](docs/project-log.md).

### An early chart

![Average cumulative abnormal returns after Red Sea shipping attacks](docs/charts/red-sea-shipping-attacks-light.png)

This was the first look, from only 6 shipping attacks. Claude Code picked them and checked the dates against Wikipedia. Six is too few to mean much.

## Case study

**[The 2023–24 Red Sea crisis: what TREMOR would have said, and how it did](docs/case-study-red-sea.md)** (the results are in, the per-episode back-test table isn't yet)

![Red Sea shipping before and after the 2023–24 attacks](docs/charts/red-sea-chokepoints-light.png)

## What it can't tell you

- AI models read and labeled the news. Other AI models checked them. No person has gone through the labels.
- News dates can be late or wrong, which makes market reactions look smaller.
- It covers one region so far. The Strait of Hormuz is next, and its tests are written down but not run.

## Quick start

[![Tests](https://github.com/bradenlocsin/tremor/actions/workflows/tests.yml/badge.svg)](https://github.com/bradenlocsin/tremor/actions/workflows/tests.yml)

You need [uv](https://docs.astral.sh/uv/). The results above came from a local database that isn't in this repo, so a fresh copy starts empty.

```bash
uv sync --extra dev        # install (Python 3.12)
uv run tremor info         # show configuration
uv run pytest -m "not network"

# data
uv run tremor prices                 # daily prices (yfinance)
uv run tremor seed                   # 12 starter Red Sea Events, dates checked on Wikipedia
uv run tremor gdelt backfill         # GDELT Candidates 2015 → today (hours; resumable)
uv run tremor refine --backfill      # AI reads each article (needs ANTHROPIC_API_KEY)
uv run tremor recommend              # Recommendations for the latest Episodes
uv run tremor backtest               # Track record

# dashboard (passcode-protected)
TREMOR_PASSCODE=choose-one uv run streamlit run src/tremor/dashboard/app.py
```

## Docs

- [`GLOSSARY.md`](GLOSSARY.md): the project's vocabulary
- [`docs/adr/`](docs/adr/): every design decision and why

_Not financial advice. TREMOR is an educational and portfolio project._
