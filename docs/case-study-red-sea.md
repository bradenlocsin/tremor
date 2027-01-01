# Case study: the 2023–24 Red Sea crisis

**What TREMOR would have said, and how it did.**

> **Updated 31 Dec 2026.** The results below are from 21 Nov 2026, on the full Red Sea history. Each number comes from `docs/project-log.md` or an ADR. The per-Episode back-test table isn't done yet, and it's listed at the end.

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

The first version used twelve Red Sea Events from 2015–2025. Claude Code picked them and checked each date against the Wikipedia article it cites (`config/seed_events.toml`). They include:

| Date | Event | Type |
|---|---|---|
| 2023-11-19 | Houthis hijack the cargo ship *Galaxy Leader* | shipping attack |
| 2023-12-15 | Maersk and other carriers pause Red Sea transits | chokepoint disruption |
| 2024-01-12 | US and UK begin strikes on Houthi targets | military strike |
| 2024-01-26 | Missile strikes the tanker *Marlin Luanda* | shipping attack |
| 2024-02-18 | Missile strikes *Rubymar*, which later sinks | shipping attack |
| 2024-03-06 | *True Confidence* hit; first crew fatalities | shipping attack |

The full pipeline replaces that short list with GDELT's news history (2015 to today), filtered by AI models (mostly Codex), so the Comparables aren't chosen with hindsight. It kept more than 5,400 news reports. Many of them cover the same attack, which is why they get grouped into Episodes.

## How markets reacted: a first look (the 6 seed shipping attacks)

![Average CAR after Red Sea shipping attacks](charts/red-sea-shipping-attacks-light.png)

Average **cumulative abnormal return** (CAR), meaning the return beyond what a market model on the S&P 500 (SPY) predicts, 20 trading days after the 6 seed shipping attacks:

| Asset | CAR +20 days | p-value |
|---|---|---|
| Oil (BNO) | +3.07% | 0.16 |
| Gold (GLD) | +2.78% | 0.08 |
| Freight proxy (BDRY) | +3.18% | 0.80 |
| Defense (ITA) | −0.15% | 0.91 |
| US dollar (UUP) | −0.50% | 0.28 |

**None of this is statistically significant.** TREMOR needs at least 8 Events before it will make a Recommendation, and this is 6, so it doesn't make one. Oil and gold drifted up, but six events can't tell that apart from noise.

## What TREMOR would have said, and how it did

**Short answer: I found no reliable edge.**

The tests, and the bar a result had to clear, were written down **before** any result was seen (ADR-0031, ADR-0032).

### Do worse attacks move markets more?

Jev, a model that only answers yes/no questions, labeled each report: was a ship damaged, was it an energy target, was it an escalation? Eleven tests, run once, asked whether those labels separate bigger market reactions from smaller ones (ADR-0031; project log, Part 9). Three of them:

| Test | Reaction: yes vs. no | p-value |
|---|---|---|
| H1: ship damaged → oil (BNO), +5 days | −0.17% vs. +0.18% | 0.63 |
| H2: energy target → oil (BNO), +5 days | −0.42% vs. +0.04% | 0.63 |
| H3: escalation → defense (ITA), +5 days (closest of five) | +1.96% vs. +1.69% | 0.11 |

After correcting for running 11 tests, **every q-value is 0.955.** Nothing is significant. In this data, markets didn't react differently to "worse" Red Sea events. Markets may price the whole campaign instead of each attack. The labels could also be noisy, or the groups too small to show a modest effect.

### Could you have made money?

A search of **6,720 trading rules** across 21 assets, entering only at the next open after the news and paying costs both ways, on 2015 to Nov 2025 data (ADR-0032; project log, Parts 9–10):

- **No rule cleared the promotion bar.**
- The best: buy defense (ITA) for 2 days after a military strike Episode starts. +0.92% per trade after costs, 73% winners, t = 3.6, 22 trades.
- On its own it passed six robustness checks (nearby holds, double costs, dropping its 2 best trades, 8 of 9 years positive, random dates matched it 0.6% of the time, walk-forward +0.77% per trade).
- Against the whole search, luck can't be ruled out. I had the trade search (6,480 of the rules, leaving out the 240 daily ones) rerun 200 times on random dates, and in **12.5%** of those runs the best rule was at least as strong. The **Probability of Backtest Overfitting is 0.58**: the rule that looked best on half the years fell below the median on the other half 58% of the time.

So the locked holdout year was **never used**. The ITA rule is paper-traded as an **exploratory** idea only (ADR-0033), judged after 10 closed trades or 12 months, whichever comes first.

### Can the history be trusted?

- **Audit:** Claude Haiku re-checked 200 of Codex's decisions and agreed 72% of the time (kappa 0.45). A Claude Sonnet judge ruled on the 55 disagreements. Where it was confident, Codex was right 38 of 41 times (project log, Part 8). An earlier Gemini audit agreed 86% (kappa 0.72; ADR-0029).
- **Live feed:** after a prompt fix, Haiku catches 75–79% of real Events at 81–85% precision on the Eval test set, up from 43% recall at 92% (project log, Part 9).

### Still to come

- The Recommendation at the start of each 2023–24 Episode, with its hit rate and average abnormal return. This needs `tremor backtest` rerun on the full history.
- Claude Sonnet's score on the Eval set, to compare with Haiku.

## Method in one paragraph

GDELT news events are filtered to the Red Sea and to three market-relevant Event types, and an AI model reads each source article to keep only real Events (mostly Codex for the history, Claude Haiku for the live feed). Bursts of attacks are grouped into **Episodes**, and only an Episode's first Event counts as a Comparable, because markets react to the surprise, and the 27th repeat isn't one. For each Asset, an **event study** fits a market model against SPY over 120 trading days before each Comparable, measures abnormal returns for 20 days after, and tests whether their average is distinguishable from zero. A Recommendation (Overweight or Underweight) exists **only** when that test passes with at least 8 Comparables. Claude Sonnet then explains it and may lower its Confidence, but can never raise it or reverse it.

## Limitations

- **Prices** come from Yahoo Finance via yfinance: fine for research, not licensed for commercial use.
- **The Eval set was labeled by AI models**, a panel of three Codex sessions (ADR-0025). No person has checked those labels, and the test half has only 28 real events.
- **The back-test isn't a trading result.** It scores a call from the day of the Event, and that day's move happens before most people could trade it. The profit search above is the one that enters after the news.
- **Look-ahead:** the back-test cuts off prices and Comparables before each Event, but the LLM that refines historical articles may know how things turned out from its training data. Its prompt restricts it to what each article says, but some risk remains.
- **BDRY** (the freight proxy) only exists from March 2018, so it has fewer Comparables than the other Assets.
- **GDELT** is noisy: events are coded automatically and sometimes geocoded loosely. That's why every Candidate is refined and why the Eval set exists.
- **PortWatch** transit counts are AIS-based estimates published about a week behind, not official statistics. They're used for context only, never in the Analysis.

_Not financial advice. TREMOR is an educational and portfolio project._
