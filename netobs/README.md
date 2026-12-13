# netobs – agent pro síťovou observabilitu (prototyp)

## Status
- **M1 – data and analytics: done.** Covers `store.py`, `topology.py` and `analytics.py`.
- **M2 – agent (snapshot) via `claude -p`: done.** Covers the tools, MCP server, Czech prompt, export step and CLI runner.
- **M3 – evaluation harness: done.** Covers the rule baseline, repeated runs, the official scorer and the report. The latest report is in `results/`.
- **M4 – replay mode: done.** Covers the watchdog, agent memory across wakes and detection-time reporting.
- **M5 – hold-out pack and demo: done.** Covers 12 generated scenarios, the hold-out evaluation and the HTML demo.

## Setup
```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest
```
The code reads the test pack from `../network_observability_test_pack_v2`. To use a different location, set `NETOBS_PACK_DIR`.

M1 uses only the Python standard library. pandas and numpy can't run on this machine because Windows Application Control blocks numpy's compiled DLLs. The data is small: 180 rows per scenario.

## Modules
| Module | Purpose |
|---|---|
| `netobs/store.py` | Loads scenario CSVs. `MetricStore.view(now)` returns a `ScenarioView` that contains only samples with `timestamp <= now`, the same cutoff rule as the pack's `slice_metrics.py`. `SimulatedClock` steps "now" forward for replay mode. |
| `netobs/topology.py` | Topology from `topology.json`: depth, upstream path, downstream devices, and which link each metric belongs to. |
| `netobs/metrics.py` | Metric definitions: bad direction, soft limits from the data dictionary, and detection parameters. |
| `netobs/analytics.py` | Robust baseline (median and MAD of the first 10 minutes), anomaly detection, events, availability drops, linear trend with time-to-threshold projection, root-cause ranking (earliest onset, then most upstream, then severity), and compact history summaries. |
| `netobs/tools.py` | The 7 agent tools (`get_overview`, `get_current_metrics`, `get_metric_history`, `get_trend`, `get_events`, `get_topology`, `compare_onset`). They return compact JSON and work with any LLM provider. |
| `netobs/mcp_server.py` | MCP stdio server that exposes the tools for one scenario, with "now" fixed at startup. |
| `netobs/schema.py` | The agent's own diagnosis schema, with Czech free text. |
| `netobs/prompts/system_cs.md` | Czech system prompt for the agent. |
| `netobs/export.py` | Classification step that maps the diagnosis to the oracle's codes, plus validation against `agent_output_schema.json`. |
| `netobs/runner_cli.py` | Runs the agent through `claude -p` on your Claude subscription, so no API key is needed. Writes `runs/<timestamp>/`. |

## Running the agent (M2, `claude -p`)
```bash
.venv/Scripts/python -m netobs.runner_cli --scenario 02
.venv/Scripts/python -m netobs.runner_cli --all
```
`--all` writes `runs/<timestamp>/agent_predictions.json`. It runs scenario 06 on data up to 10:35 only, as the pack README requires. Each scenario folder holds `agent_trace.jsonl` (the full stream-json trace of every tool call), `export_trace.jsonl` and `result.json`.

To score a run with the pack's official scorer:
```bash
python ../network_observability_test_pack_v2/score_predictions.py runs/<timestamp>/agent_predictions.json
```

## Evaluation (M3)
```bash
.venv/Scripts/python eval/run_eval.py --reps 3 # rule baseline + 3 agent repetitions
.venv/Scripts/python eval/run_eval.py --baseline-only
.venv/Scripts/python eval/run_eval.py --from-runs runs/eval_X/rep1 runs/eval_X/rep2 # re-score existing runs
```
- `netobs/rules_baseline.py` is the non-LLM comparison point. It uses the same analytics and topology as the agent, then a fixed list of decision rules.
- `eval/run_eval.py` scores with the pack's official `score_predictions.py`. It also reports:
  - action precision (the official scorer ignores extra actions)
  - false alarms on scenario 01
  - early-warning lead time in scenario 06
  - failed runs
  - tool calls, time and cost per scenario
- Reports are written to `results/eval_<timestamp>.md` and `.json`. The `eval/` folder sits outside the `netobs` package because it is allowed to read the oracle.

## Replay mode (M4)
```bash
.venv/Scripts/python -m netobs.replay --scenario 06 # replays up to the 10:35 cutoff
.venv/Scripts/python eval/run_eval.py --mode replay --reps 1
```
- The clock steps forward one minute at a time. At each step, `netobs/watchdog.py` (no LLM) works out the current signals: anomalous metrics and significant degrading trends.
- It wakes the agent only when the situation changes: a device gets a new signal, or a device returns to normal. In the 7 scenarios this means 0–6 wakes each, and none in scenario 01.
- Each wake is a fresh `claude -p` call with the MCP server pinned at that minute.
- The agent's memory is explicit: the prompt lists its own earlier diagnoses from the run.
- The scenario's prediction is the agent's **last** diagnosis (`replay.finalize`); if that is "ok", the prediction is normal. Its `decision_timestamp` is the start of the unbroken run of diagnoses on the same device that ends with the last one. This is what the early-warning lead time measures.
- The rule baseline also has a replay variant (`predict_replay`), which runs at every minute.

## Hold-out pack and demo (M5)
```bash
.venv/Scripts/python eval/generate_holdout.py # writes holdout/pack_h1 (seed 2026)
.venv/Scripts/python eval/run_eval.py --pack-dir holdout/pack_h1 --mode snapshot --reps 2
.venv/Scripts/python eval/run_eval.py --pack-dir holdout/pack_h1 --mode replay --reps 1
.venv/Scripts/python eval/demo.py runs/<eval run>/rep1 --pack-dir holdout/pack_h1 --out results/demo.html
```
- **`holdout/pack_h1`** has 12 generated scenarios in the same format as the v2 pack, with its own oracle. They vary the known faults along four axes:
  - **A:** fault moved to a different device or link
  - **B:** different dynamics
  - **C:** fault already present at 10:00, so the baseline is contaminated
  - **D:** distractors and harmless short spikes

  Every scenario maps to exactly one label, so the official scorer still applies. The noise level is calibrated on v2 scenario 01.
- **The hold-out set isn't blind.** The same author wrote the rule baseline and the generator. A set written by someone else would be a stronger test.
- **`holdout/pack_blind`** is the blind set: 12 scenarios written by a teammate with `eval/generate_blind_holdout.py`, without reading the rules or `generate_holdout.py`. Run it like the other packs with `--pack-dir holdout/pack_blind`. Results: [zaverecna_zprava.md §6.6](../zaverecna_zprava.md#66-slepá-hold-out-sada).
- **`eval/demo.py`** builds a self-contained HTML page (inline SVG, no libraries; Streamlit isn't possible because numpy is blocked). For each scenario it shows:
  - small-multiple charts with the oracle event window, the agent's wake-ups and greyed-out data the agent didn't see
  - the agent's timeline of diagnoses in Czech
  - every tool call with its result

  Examples: `results/demo_v2_replay.html` and `results/demo_holdout_replay.html`.
- **`eval/refinalize_replay.py`** re-applies the replay verdict rule to saved runs without any LLM calls.

## Action cap (measured 2026-11-24)
```bash
.venv/Scripts/python eval/run_eval.py --max-actions 2 --reps 1 # fresh agent runs with the cap
.venv/Scripts/python eval/reclassify.py --max-actions 2 --out-root runs/reclass_cap2 runs/eval_X/rep1 runs/eval_X/rep2
.venv/Scripts/python eval/run_eval.py --max-actions 2 --from-runs runs/reclass_cap2/rep1 runs/reclass_cap2/rep2
```
- The agent's action precision is 64–72 %: the export step maps every next step in the diagnosis to a code, including steps for less likely causes.
- `--max-actions N` (in `runner_cli`, `replay` and `run_eval.py`) asks the classifier for the actions that verify the most probable cause, most important first, at most N. The schema gets `maxItems`, and the code truncates as well.
- **The default is unchanged (no cap)**, so the M3–M5 reports stay reproducible.
- **`eval/reclassify.py`** redoes only the classification on saved runs: the Czech diagnoses stay identical, so the comparison shows the effect of the cap alone. It writes copies to `--out-root` and leaves the original runs untouched. Pass the same `--max-actions` to `run_eval.py --from-runs` so the report header shows the cap.
- Risk to check: a cap can drop the only accepted action and fail a scenario that passes today. Compare the official score as well as action precision.
- The cost and time columns in a `--from-runs` report over reclassified runs are those of the original agent runs; the extra classification calls are not counted.
- Results: [zaverecna_zprava.md §6.4](../zaverecna_zprava.md#64-přesnost-doporučených-akcí).

## Other models (measured 2026-11-28)
```bash
.venv/Scripts/python eval/run_eval.py --model claude-sonnet-5-5 --reps 2 --pack-dir holdout/pack_blind
```
- `--model` sets the model for the whole pipeline: the agent and the export classifier. `eval/reclassify.py --model` re-exports saved diagnoses with a different classifier, which shows whether a miss comes from the diagnosis or the export step.
- Sonnet 5.5 scored full marks in all 8 runs at under half Opus's cost. Haiku 5.5 lost 3 of 108 points. Results: [zaverecna_zprava.md §6.7](../zaverecna_zprava.md#67-srovnání-modelů).

**Isolation:** the agent runs with `--tools ""`, which turns off Claude Code's built-in Read, Bash and Grep, and with `--strict-mcp-config`. Its only access to data is our MCP server, which applies the time cutoff. The runner stops with an error if any other tool shows up in the session.

## Rules
- No module in the `netobs` package references the oracle file; a test enforces this.
- Analytics never see data after "now". The tests compare our 10:35 view with the output of `slice_metrics.py`.
