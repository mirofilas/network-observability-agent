# Getting started

## 1. Prerequisites
- **Python 3.12**
- **Claude Code CLI**, installed and logged in to a Claude subscription. It is needed only for the LLM agent; the rest runs offline.
  - Check with `claude --version`.
  - No API key is needed: the agent runs through `claude -p`.

## 2. Install and test (offline, about 10 s)
```bash
git clone https://github.com/mirofilas/network-observability-agent.git
cd network-observability-agent/netobs
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]" # macOS/Linux: .venv/bin/python
.venv/Scripts/python -m pytest # expect 95 passed
```
All commands below are run from `netobs/`. On macOS or Linux, use `.venv/bin/python` instead of `.venv/Scripts/python`.

## 3. Try it
| What | Command | LLM? |
|---|---|---|
| Rule baseline on all 7 scenarios | `.venv/Scripts/python eval/run_eval.py --baseline-only` | no |
| Agent on one scenario | `.venv/Scripts/python -m netobs.runner_cli --scenario 02` | yes, about 25 s |
| Agent replaying scenario 06 minute by minute | `.venv/Scripts/python -m netobs.replay --scenario 06` | yes, about 2 min |
| Full evaluation (baseline + agent) | `.venv/Scripts/python eval/run_eval.py --reps 1` | yes, about 3 min |
| Same on the hold-out pack | add `--pack-dir holdout/pack_h1` | yes |

Each command prints the folder it wrote to. In that folder:
- Agent runs go to `runs/<timestamp>/` (gitignored). Each scenario folder has `result.json` with the Czech diagnosis and the exported prediction, and `agent_trace.jsonl` with every tool call.
- Evaluation reports go to `results/eval_*.md`.

## 4. See the results without running anything
- Open `results/demo_v2_replay.html` or `results/demo_holdout_replay.html` in a browser. They show charts, the agent's wake-ups and its Czech diagnoses.
- Read the evaluation reports in `results/eval_*.md`. The full summary is in [zaverecna_zprava.md](zaverecna_zprava.md) (also available as [PDF](zaverecna_zprava.pdf)).

## 5. Where to go next
- [netobs/README.md](netobs/README.md): modules, every command and its options.
- [zaverecna_zprava.md](zaverecna_zprava.md): architecture, evaluation method, results and discussion (Czech).

## Troubleshooting
| Problem | Fix |
|---|---|
| `claude CLI not found` | Put `claude` on your PATH, or set `NETOBS_CLAUDE_BIN` to the executable. |
| Test pack not found | The code looks for `../network_observability_test_pack_v2` next to `netobs/`. Set `NETOBS_PACK_DIR` to use another location. |
| A run stops with an "unexpected tool" error | This is the isolation guard: the agent may use only our MCP tools. Check that your `claude` version supports `--tools ""` and `--strict-mcp-config`. |
