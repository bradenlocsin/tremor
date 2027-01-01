# Hormuz eval set

The 100 labeled Hormuz Events the preregistration requires before the Hormuz tests run
(`docs/preregistration-hormuz.md` §2, condition 2). It measures **precision**: of the Events
Codex kept, how many are a real incident inside the Region.

Labels come from an agent assembly line ([agent-assembly-line](https://github.com/bradenlocsin/agent-assembly-line))
with the author as the last station. Code: `src/tremor/hormuz_eval.py`.

| File | What | Committed |
|---|---|---|
| `sample.jsonl` | the 100 Events, stratified by Event type × period, split into matched batches A and B. Fixed once drawn. | yes |
| `labels.jsonl` | one label per article, with who decided it (`line`, `line+author`, `author`) | yes |
| `data/hormuz_eval/items-<batch>.jsonl` | work items with article text | no (copyrighted text) |

## Stations

| Station | Who | Job |
|---|---|---|
| `label` | Haiku 5.5 (→ Sonnet on failure) | labels blind: real?, Event type, Region, a word-for-word evidence quote, confidence |
| `check` | Sonnet 5.5 (→ Opus) | the skeptic: tries to refute the label, gives its own, writes a two-line summary for you |
| `inspector` | Opus 5.5, 25% sample | stops the line if more than 34% of inspected items are defective |
| `qc` | code | quote really in the article? worker and manager agree? consistent fields? assigns the tier |
| `human` | you, `line review` | accept, edit or reject each card |

Tiers: **auto** = both models agree, both high confidence, quote found, full article, "real and in
Hormuz" (20% of these still go to you as `auto-audit`). **spot** = they agree but with lower
confidence or a headline-only article. **human** = any disagreement, any QC flag or inspector fail,
and every "not real / not in Region" label. In **shadow mode** (the default) everything goes to you,
tagged with the tier it would get, so batch A measures how often auto-approve would have been wrong.

## Runbook

`line` is agent-assembly-line's CLI. Run from this repo so it reads `ANTHROPIC_API_KEY` from `.env`.

```bash
uv run tremor hormuz-eval line            # regenerate lines/hormuz_eval from the taxonomy
uv run tremor hormuz-eval sample          # once; already done (sample.jsonl)
uv run tremor hormuz-eval items --batch A # fetch articles (~90 s)
line run lines/hormuz_eval --input data/hormuz_eval/items-A.jsonl --runs-dir data/hormuz_eval/runs --label A --budget 3
uv run tremor hormuz-eval qc data/hormuz_eval/runs/<run>   # add --live-tiers after batch A
line review data/hormuz_eval/runs/<run> --label A
uv run tremor hormuz-eval import data/hormuz_eval/runs/<run>
line bottleneck data/hormuz_eval/runs/<run> --chart data/hormuz_eval/A.html
```

Review in at least two sittings: the time items wait for you is part of what is measured.

Claude grades Codex here (a different model family), which is the point. Don't use these labels to
score Claude's own refinement.
