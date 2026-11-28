# Pre-registration: Strait of Hormuz market tests

Date: 2026-11-28
Status: Written before any Hormuz market test has been run. No Hormuz CAR, t-statistic or p-value has been computed. The commit that adds this file is the timestamp.

This follows the Red Sea pre-registration (ADR-0031) and the same event-study method (ADR-0010, ADR-0020, ADR-0028). Anything not listed here is exploratory and will be labeled that way.

## 1. Why Hormuz, and what we expect

About a fifth of the world's oil passes through the Strait of Hormuz, far more than through the Red Sea. If geopolitical shocks move markets anywhere, oil after Hormuz incidents is the most likely place. The Red Sea shock tests (ADR-0031) were all null (every q = 0.955), so the Hormuz tests are a real second chance, not a re-run of the same data.

Expected directions, stated now but tested two-sided:
- Brent oil (BNO) rises after Hormuz shipping attacks and chokepoint disruptions.
- Oil reacts more to Hormuz shipping attacks than to Red Sea ones.

## 2. Data and when the tests run

- **Events:** Hormuz Events (Region `hormuz`) of the three first-slice types: `shipping_attack`, `military_strike`, `chokepoint_disruption`. At the time of writing there are 1,033, from 2015 to November 2026.
- **Freeze:** the tests run once, after both of these are done:
  1. The Jev queue for Hormuz is refined by Codex: the 8,067 headlines that pass the screen at 0.2 and could open or move an Episode start.
  2. The Hormuz eval set (`evals/hormuz/`, 100 Events) is fully labeled.

  The run date and the Event count go in the results. Results are reported whatever they show.
- **Eval gate:** the tests run whatever the eval shows. If the lower end of the 95% interval for "real incident in the Region" is below 70%, every result is marked as resting on noisy Events, and none feeds a trade rule.
- **Jev features:** the same four questions and the same reading as ADR-0031. An answer is yes at ≥ 0.7, no at ≤ 0.3, and left out in between. Answers are stored per article (`jev_answers`, kind `features`). All 1,033 Hormuz Events have them. 7 of these articles were also answered during the Red Sea work, because GDELT placed them in both Regions. The answers describe the article, not the Region, so they are reused as they are. Section 5 makes sure each article counts once.
- **Prices:** BNO, GLD, ITA, BDRY, UUP, with SPY as the market benchmark. This is the same universe as the Red Sea Analyses. An Event is skipped for an Asset that didn't trade for its whole estimation window and event window. Skips are reported, not filled.

## 3. Method common to all tests

| Setting | Value |
|---|---|
| Day 0 | First trading day on or after the Event's date |
| Model | Market model against SPY: OLS of Asset return on SPY return |
| Estimation window | 120 trading days, ending 10 trading days before day −1 |
| Event window | Day −1 to day +20 |
| Measure | Cumulative abnormal return (CAR) |
| Decision days | +5 and +20; day +1 is descriptive only |
| Minimum sample | 8 per group. With fewer, the test stays in its family with p = 1; it is never dropped. |
| Significance | Benjamini–Hochberg q < 0.05 within the family |

## 4. Family A: does the market react to Hormuz Events?

- **Unit:** Episode starts. An Episode start is the first Event of a type after at least 10 trading days with none of that type in the Region (ADR-0020).
- **Null hypothesis:** the mean CAR is zero.
- **Test statistic:** cross-sectional t-test of mean CAR, two-sided.
- **Tests:** 3 Event types × 5 Assets × 2 days = 30 tests.
- **Correction:** Benjamini–Hochberg within each Event type's Analysis, 10 tests each, as in ADR-0028. As a stricter secondary, we also report BH across all 30.
- **Placebo:** the same Analysis on 1,000 random sets of pseudo-event dates of the same size (ADR-0028). Pseudo dates exclude days near real Events.

A Family A result counts as an effect only if q < 0.05 and the placebo p < 0.05.

## 5. Family B: do some Hormuz shocks move markets more than others?

These are ADR-0031's three hypotheses, unchanged, applied to Hormuz alone.

- **Unit:** shocks. Events of a type are walked by date, and one is kept when it falls at least 5 trading days after the last one kept. Shocks are built separately within each group and each Event type.
- **Test statistic:** Welch's t-test comparing two groups' mean CAR.
- **Family:** the 11 tests below, corrected with Benjamini–Hochberg at q < 0.05.

| # | Hypothesis | Assets | Days |
|---|---|---|---|
| H1 | Shipping attacks with `vessel_damaged` move more than those without | BNO, BDRY | +5, +20 |
| H2 | Shipping attacks on an `energy_target` move oil more than other shipping attacks | BNO | +5, +20 |
| H3 | `escalation` Events (any first-slice type) move more than other Events, in absolute CAR | BNO, GLD, ITA, BDRY, UUP | +5 |

The code is `tremor.shocks.run(..., region="hormuz")`, with no change to its hypotheses or settings.

## 6. Family C: Red Sea and Hormuz together

Pooling roughly doubles the number of shocks, so smaller differences become detectable. It also risks counting one market day twice, so the rules below come first.

**One article, one day: rules fixed now** (`tremor.pooled`, tested in `tests/test_pooled.py`):
1. **One article, one Region.** If an article is an Event in both Regions, it counts once. It goes to the Region whose box holds the Event's own coordinates; the two boxes don't overlap. If neither box or both do, it goes to the Red Sea.
2. **One trading day, one Event per comparison.** All Events in a comparison are grouped by day 0, across both Regions and, for H3, all three types.
   - Each day goes to the Region with the most Events that day, the Region the news was mainly about. A tie goes to the Red Sea, the established slice.
   - Within that Region, an Event with a clear yes or no on the feature is preferred over one left out, then the earliest by date and ID.
   - This matters because 153 calendar dates have Events in both Regions.
3. **Then the usual split and spacing.** Events split into the two groups (yes/no, or Hormuz/Red Sea for H4), and each group is thinned to shocks at least 5 trading days apart, per Event type.

Rule 2 runs before the split, so a day can't land in both groups. `test_no_trading_day_appears_twice_in_any_pooled_set` fails if any trading day appears twice in a pooled comparison. It was also checked on the real Event dates, without prices, before this was written. These rules use only Event fields and Jev answers, never prices.

**Tests:** 13, in one family corrected with Benjamini–Hochberg at q < 0.05.

| # | Hypothesis | Assets | Days | Tests |
|---|---|---|---|---|
| H1p | H1 on the pooled shocks | BNO, BDRY | +5, +20 | 4 |
| H2p | H2 on the pooled shocks | BNO | +5, +20 | 2 |
| H3p | H3 on the pooled shocks | BNO, GLD, ITA, BDRY, UUP | +5 | 5 |
| H4 | Hormuz shipping attacks move oil more than Red Sea shipping attacks (signed CAR, Welch) | BNO | +5, +20 | 2 |

**Disclosure:** the Red Sea half of the pool has already been tested (ADR-0031, all null). Family C is therefore not blind to half its data. That is why Families A and B, which are Hormuz-only, are the primary results, and Family C is secondary.

## 7. What counts as "no effect"

- **No effect:** a family shows no effect when none of its tests has q < 0.05 (and, for Family A, placebo p < 0.05). We then report "no detectable effect at this sample size", not "no effect exists".
- **Reported for every test, effect or not:** the group sizes, mean CARs, the difference with its 95% confidence interval, raw p and q.
- **Minimum detectable effect:** for each test, the difference that would have been detected 80% of the time, about 2.8 standard errors. A null with a wide interval is reported as uninformative, not as evidence of zero.

## 8. Not allowed after seeing results

We won't change any of the following:
- the Assets, days or windows;
- the thresholds: 0.7 / 0.3, 5-day spacing, 10-day Episode gap, minimum of 8;
- the families or the correction;
- the pooling rules or the eval gate;
- the date range.

We won't drop Events. A test with too few shocks stays in its family with p = 1. If a bug is found after the run, the fix and both results are reported.

## 9. Known limits

- **Two regimes:** 688 of the 1,033 Hormuz Events are from 2026 and 137 from 2019, so the Hormuz results mostly describe two periods.
- **Overlapping windows:** +20-day windows can overlap within a series. Shocks within one Region share market regimes.
- **Hindsight in the labels:** Codex and Jev were trained on data that overlaps this history, so their labels may carry hindsight.
- **Separate from trading:** the ADR-0032 holdout from 2025-11-20 applies to trade rules, not to these tests, which, like ADR-0031, use the full history.
- **Recall is unknown:** the eval set measures precision only, not recall (incidents TREMOR never kept). Missed incidents shrink the samples and may delay day 0, which tends to understate reactions.
