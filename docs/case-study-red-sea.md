# Case study: the 2023–24 Red Sea crisis

**What TREMOR would have said, and how it did.**

> **Updated 2026-11-30.** The tests below ran on 21 Nov 2026, once, on the complete Red Sea history. Every number is cited to `docs/project-log.md` or an ADR. One part is still to come: the per-Episode back-test table, marked **TODO**. Nothing is estimated by hand.

## The question

From November 2023, Houthi forces in Yemen attacked commercial shipping around the Bab-el-Mandeb strait, the southern gate to the Red Sea and the Suez Canal. When a shipping attack like this happens, how do oil, gold, defense stocks, freight rates and the dollar react **beyond what the overall market explains**? Could a disciplined, evidence-based tool have said something useful at the time, using only what was known then?

## What happened to shipping

![Red Sea shipping before and after the 2023–24 attacks](charts/red-sea-chokepoints-light.png)

Daily transits through the three chokepoints that matter here (7-day average, from IMF PortWatch's AIS-based estimates):

| | 18 Nov 2023 (before) | 25 Jan 2024 | 30 Jun 2024 |
|---|---|---|---|
| **Bab el-Mandeb** | 78/day (+2% vs. prior 90 days) | **37/day (−44%)** | 28/day |
| **Suez Canal** | 80/day (+7%) | **44/day (−38%)** | 37/day |
| **Cape of Good Hope** | 50/day (−5%) | **70/day (+30%)** | 92/day |

Traffic didn't stop. It **rerouted around Africa**, as the Cape of Good Hope numbers show. That much longer route is the economic mechanism behind the market moves TREMOR measures.

## The Events

Twelve Red Sea Events from 2015–2025 were entered by hand and checked against their cited Wikipedia articles (`config/seed_events.toml`), including:

| Date | Event | Type |
|---|---|---|
| 2023-11-19 | Houthis hijack the cargo ship *Galaxy Leader* | shipping attack |
| 2023-12-15 | Maersk and other carriers pause Red Sea transits | chokepoint disruption |
| 2024-01-12 | US and UK begin strikes on Houthi targets | military strike |
| 2024-01-26 | Missile strikes the tanker *Marlin Luanda* | shipping attack |
| 2024-02-18 | Missile strikes *Rubymar*, which later sinks | shipping attack |
| 2024-03-06 | *True Confidence* hit; first crew fatalities | shipping attack |

The full pipeline replaces this hand-picked list with GDELT's news-derived event history (2015 → today), refined by LLMs (mostly Codex), so the Comparables aren't chosen with hindsight. That history now holds 5,506 Red Sea Events (project log, Part 8).

## How markets reacted: a first look (hand-verified Events only)

![Average CAR after Red Sea shipping attacks](charts/red-sea-shipping-attacks-light.png)

Average **cumulative abnormal return** (CAR), meaning the return beyond what a market model on the S&P 500 (SPY) predicts, 20 trading days after the 6 hand-verified shipping attacks:

| Asset | CAR +20 days | p-value |
|---|---|---|
| Oil (BNO) | +3.07% | 0.16 |
| Gold (GLD) | +2.78% | 0.08 |
| Freight proxy (BDRY) | +3.18% | 0.80 |
| Defense (ITA) | −0.15% | 0.91 |
| US dollar (UUP) | −0.50% | 0.28 |

**None of this is statistically significant, and TREMOR says so.** With N = 6, below its minimum of 8, TREMOR shows these numbers for context but **refuses to make a Recommendation**. The direction is suggestive (oil and gold drifting up as the risk premium rises), but six events can't tell that apart from noise.

## What TREMOR would have said, and how it did

**Short answer: no edge survived, and TREMOR says so.**

The tests, and the bar a result had to clear, were written down **before** any result was seen (ADR-0031, ADR-0032). Each ran once on the complete history. A rigorous search that finds nothing is still a result: it means the method refused to fool itself.

### Do worse attacks move markets more?

Eleven pre-registered tests asked whether Jev's severity labels (ship damaged, energy target, escalation) separate bigger market reactions from smaller ones (ADR-0031; project log, Part 9):

| Test | Reaction: yes vs. no | p-value |
|---|---|---|
| H1: ship damaged → oil (BNO), +5 days | −0.17% vs. +0.18% | 0.63 |
| H2: energy target → oil (BNO), +5 days | −0.42% vs. +0.04% | 0.63 |
| H3: escalation → defense (ITA), +5 days (closest of five) | +1.96% vs. +1.69% | 0.11 |

After correcting for running 11 tests, **every q-value is 0.955.** Nothing is significant. In this data, markets didn't react differently to "worse" Red Sea events. Maybe they price the campaign, not each incident; maybe the labels are noisy; maybe the groups are too small to see a modest effect.

### Could you have made money?

A search of **6,720 trading rules** across 21 assets, entering only at the next open after the news and paying costs both ways, on 2015 to Nov 2025 data (ADR-0032; project log, Parts 9–10):

- **No rule cleared the promotion bar.**
- The best: buy defense (ITA) for 2 days after a military strike Episode starts. +0.92% per trade after costs, 73% winners, t = 3.6, 22 trades.
- On its own it passed six robustness checks (nearby holds, double costs, dropping its 2 best trades, 8 of 9 years positive, random dates matched it 0.6% of the time, walk-forward +0.77% per trade).
- But against the whole search, it looks like luck. **White's Reality Check: p = 0.125.** In 12.5% of 200 random-date reruns, the best rule was at least as strong. **Probability of Backtest Overfitting: 0.58.** The rule that looked best on half the years fell below the median on the other half 58% of the time.

So the locked holdout year was **never used**. The ITA rule is paper-traded as an **exploratory** idea only (ADR-0033), judged after 10 closed trades or 12 months, whichever comes first.

### Can the history be trusted?

- **Audit:** Claude Haiku re-checked 200 of Codex's decisions and agreed 72% of the time (kappa 0.45). A Claude Sonnet judge ruled on the 55 disagreements. Where it was confident, Codex was right 38 of 41 times (project log, Part 8). An earlier Gemini audit agreed 86% (kappa 0.72; ADR-0029).
- **Live feed:** after a prompt fix, Haiku catches 75–79% of real Events at 81–85% precision on the Eval test set, up from 43% recall at 92% (project log, Part 9).

### Still to come

- [ ] **TODO:** Recommendations at the start of each 2023–24 Red Sea Episode (Stance, horizon, Confidence). Needs `tremor backtest` rerun on the complete history, with its output recorded.
- [ ] **TODO:** Hit rate and average abnormal return, overall and by Confidence, and whether High beat Low. Same source.
- [ ] **TODO:** Eval set accuracy of Claude Sonnet, to compare with Haiku. No Sonnet score on the Eval set is recorded yet.

## Method in one paragraph

GDELT news events are filtered to the Red Sea and to three market-relevant Event types, and Claude Haiku reads each source article to keep only real Events. Bursts of attacks are grouped into **Episodes**, and only an Episode's first Event counts as a Comparable, because markets react to the surprise, not the 27th repeat. For each Asset, an **event study** fits a market model against SPY over 120 trading days before each Comparable, measures abnormal returns for 20 days after, and tests whether their average is distinguishable from zero. A Recommendation (Overweight or Underweight) exists **only** when that test passes with at least 8 Comparables. Claude Sonnet then explains it and may lower its Confidence, but can never raise it or reverse it.

## Limitations (stated up front)

- **Prices** come from Yahoo Finance via yfinance: fine for research, not licensed for commercial use.
- **Look-ahead:** the back-test cuts off prices and Comparables before each Event, but the LLM that refines historical articles may know how things turned out from its training data. Its prompt restricts it to what each article says, but some risk remains.
- **BDRY** (the freight proxy) only exists from March 2018, so it has fewer Comparables than the other Assets.
- **GDELT** is noisy: events are coded automatically and sometimes geocoded loosely. That's why every Candidate is refined and why the Eval set exists.
- **PortWatch** transit counts are AIS-based estimates published about a week behind, not official statistics. They're used for context only, never in the Analysis.

_Not financial advice. TREMOR is an educational and portfolio project._
