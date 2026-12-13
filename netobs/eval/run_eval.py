"""Evaluation harness (M3): agent (claude -p) vs rule baseline, repeated runs.

Scoring uses the pack's official score_predictions.py. This module lives outside
the `netobs` package because it is allowed to read the oracle; the agent is not.

Usage:
    python eval/run_eval.py --reps 3            # baseline + 3 agent repetitions
    python eval/run_eval.py --baseline-only
    python eval/run_eval.py --from-runs runs/eval_X/rep1 runs/eval_X/rep2   # re-aggregate
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from netobs.config import PACK_DIR, PROJECT_ROOT
from netobs.export import validate_predictions
from netobs.replay import run_replay
from netobs.rules_baseline import predict as baseline_predict
from netobs.rules_baseline import predict_replay as baseline_predict_replay
from netobs.runner_cli import DEFAULT_EFFORT, DEFAULT_MODEL, EVAL_CUTOFFS, RUNS_DIR, run_scenario
from netobs.store import MetricStore, load_manifest
from netobs.topology import Topology

RESULTS_DIR = PROJECT_ROOT / "results"


# --------------------------------------------------------------------------
# Official scorer + oracle (eval side only)
# --------------------------------------------------------------------------
def load_official_scorer(pack_dir: Path = PACK_DIR):
    spec = importlib.util.spec_from_file_location("score_predictions", pack_dir / "score_predictions.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.score


def load_oracle(pack_dir: Path = PACK_DIR) -> dict:
    return json.loads((pack_dir / "expected_results.json").read_text(encoding="utf8"))


def scenario_ids(pack_dir: Path = PACK_DIR) -> list[str]:
    return [s["scenario_id"] for s in load_manifest(pack_dir)["scenarios"]]


# --------------------------------------------------------------------------
# Producing predictions
# --------------------------------------------------------------------------
def eval_cutoffs(oracle: dict) -> dict[str, str]:
    """Input cutoffs for early-warning scenarios, from the oracle's evaluation protocol."""
    return {
        s["scenario_id"]: s["early_warning"]["evaluation_input_cutoff"]
        for s in oracle["scenarios"] if s.get("early_warning", {}).get("required")
    }


def baseline_predictions(pack_dir: Path = PACK_DIR, mode: str = "snapshot", cutoffs: dict | None = None) -> list[dict]:
    cutoffs = EVAL_CUTOFFS if cutoffs is None else cutoffs
    top = Topology.from_pack(pack_dir)
    out = []
    for sid in scenario_ids(pack_dir):
        store = MetricStore.from_pack(sid, pack_dir)
        if mode == "replay":
            out.append(baseline_predict_replay(sid, store, top, cutoffs.get(sid)))
        else:
            out.append(baseline_predict(sid, store.view(cutoffs.get(sid)), top))
    return out


def agent_repetition(
    run_root: Path, model: str, effort: str, workers: int, pack_dir: Path, mode: str = "snapshot",
    cutoffs: dict | None = None, max_actions: int | None = None,
) -> list[dict]:
    """One full pass over all scenarios; returns per-scenario records (see runner_cli / replay)."""
    cutoffs = EVAL_CUTOFFS if cutoffs is None else cutoffs
    ids = scenario_ids(pack_dir)

    def one(sid: str) -> dict:
        try:
            if mode == "replay":
                return run_replay(sid, run_root, cutoffs.get(sid), 1, model, effort, pack_dir, max_actions)
            return run_scenario(sid, run_root, cutoffs.get(sid), model, effort, pack_dir, max_actions)
        except Exception as exc:  # a failed run counts as a failed prediction, not a crash
            print(f"  [{sid}] FAILED: {exc}", file=sys.stderr)
            return {"scenario_id": sid, "error": str(exc), "prediction": None}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        records = list(pool.map(one, ids))
    return records


def load_records(run_root: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf8")) for p in sorted(run_root.glob("*/result.json"))]


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------
def score_predictions(preds: list[dict], score, oracle: dict, pack_dir: Path = PACK_DIR) -> dict:
    preds = [p for p in preds if p is not None]
    result = score(preds, oracle)
    result["schema_errors"] = validate_predictions({"predictions": preds}, pack_dir)
    return result


def action_precision(preds: list[dict], oracle: dict) -> float | None:
    """Share of recommended actions that are in the oracle's acceptable set.

    The official scorer only needs one correct action; this shows how many extra,
    off-target actions are recommended. Scenario 01 is excluded (no actions expected).
    """
    exp = {s["scenario_id"]: set(s["expected"]["acceptable_actions"]) for s in oracle["scenarios"]}
    good = total = 0
    for p in preds:
        if p and exp.get(p["scenario_id"]):
            total += len(p["recommended_actions"])
            good += len(set(p["recommended_actions"]) & exp[p["scenario_id"]])
    return good / total if total else None


def false_alarms(preds: list[dict], oracle: dict) -> int:
    """Number of oracle-normal scenarios where a problem or actions were reported."""
    normal = {s["scenario_id"] for s in oracle["scenarios"] if s["expected"]["problem_type"] == "normal"}
    by_id = {p["scenario_id"]: p for p in preds if p}
    return sum(
        1 for sid in normal
        if sid not in by_id or by_id[sid]["problem_type"] != "normal" or by_id[sid]["recommended_actions"]
    )


def early_warning_lead(preds: list[dict], oracle: dict) -> dict[str, dict | None]:
    """Per early-warning scenario: decision time and minutes before first errors / significant loss."""
    by_id = {p["scenario_id"]: p for p in preds if p}
    out = {}
    for s in oracle["scenarios"]:
        ew = s.get("early_warning")
        if not ew or not ew.get("required"):
            continue
        p = by_id.get(s["scenario_id"])
        if not p or p["problem_type"] == "normal":
            out[s["scenario_id"]] = None
            continue
        dec = datetime.fromisoformat(p["decision_timestamp"])
        minutes = lambda key: (datetime.fromisoformat(ew[key]) - dec).total_seconds() / 60
        out[s["scenario_id"]] = {
            "decision": p["decision_timestamp"],
            "minutes_before_first_errors": minutes("first_interface_errors_timestamp"),
            "minutes_before_significant_loss": minutes("first_significant_packet_loss_timestamp"),
        }
    return out


def summarize(name: str, runs: list[dict], oracle: dict, score, pack_dir: Path = PACK_DIR) -> dict:
    """runs: list of {"predictions": [...], "records": [...] (optional)}."""
    scored = [score_predictions(r["predictions"], score, oracle, pack_dir) for r in runs]
    per_scenario_ok = [sum(1 for sc in s["scenarios"] if sc["passed"] == sc["total"]) for s in scored]
    totals = [s["score"] for s in scored]
    per_check: dict[tuple[str, str], list[bool]] = {}
    for s in scored:
        for sc in s["scenarios"]:
            for check, ok in sc["checks"].items():
                per_check.setdefault((sc["scenario_id"], check), []).append(ok)
    records = [rec for r in runs for rec in r.get("records", []) if rec.get("prediction")]
    failures = sum(1 for r in runs for rec in r.get("records", []) if not rec.get("prediction"))
    return {
        "name": name,
        "runs": len(runs),
        "max_score": scored[0]["max_score"],
        "scores": totals,
        "score_mean": statistics.fmean(totals),
        "score_min": min(totals),
        "score_max": max(totals),
        "per_check_pass_rate": {f"{sid}:{c}": sum(v) / len(v) for (sid, c), v in sorted(per_check.items())},
        "scenarios_total": len(scored[0]["scenarios"]),
        "scenarios_fully_correct": per_scenario_ok,
        "action_precision": [action_precision(r["predictions"], oracle) for r in runs],
        "normal_scenarios": sum(1 for s in oracle["scenarios"] if s["expected"]["problem_type"] == "normal"),
        "false_alarms": [false_alarms(r["predictions"], oracle) for r in runs],
        "early_warning": [early_warning_lead(r["predictions"], oracle) for r in runs],
        "schema_errors": [s["schema_errors"] for s in scored],
        "failed_runs": failures,
        "wakes_mean": statistics.fmean(r["wakes"] for r in records) if records and "wakes" in records[0] else None,
        "tool_calls_mean": statistics.fmean(len(r["tool_calls"]) for r in records) if records else None,
        "duration_s_mean": statistics.fmean(r["duration_s"] for r in records) if records else None,
        "cost_usd_equiv_total": round(sum(r.get("cost_usd_equiv") or 0 for r in records), 3) if records else None,
    }


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
def render_markdown(summaries: list[dict], meta: dict, details: dict[str, list[list[dict]]]) -> str:
    lines = [f"# Evaluation {meta['timestamp']} ({meta.get('pack', 'v2')})", ""]
    cut = ", ".join(f"{k} <= {v[11:16]}" for k, v in meta.get("cutoffs", {}).items()) or "none"
    lines += [f"- Pack: `{meta.get('pack', 'network_observability_test_pack_v2')}`, mode: **{meta.get('mode', 'snapshot')}**",
              f"- Model: `{meta['model']}`, effort `{meta['effort']}`, harness `claude -p` (Claude Code {meta.get('claude_version', '?')})",
              f"- Action cap in the export step: {meta.get('max_actions') or 'none'}",
              f"- Early-warning input cutoffs: {cut}", f"- Agent runs: {meta.get('agent_runs_dir', '-')}", ""]
    lines += ["## Summary", "",
              "| System | Runs | Score (mean) | Min–max | Scenarios fully correct | Action precision | False alarms | Failed runs | Tool calls / scenario | Time / scenario | Cost-equiv. |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in summaries:
        prec = [p for p in s["action_precision"] if p is not None]
        lines.append(
            f"| {s['name']} | {s['runs']} | {s['score_mean']:.2f}/{s['max_score']} | {s['score_min']}–{s['score_max']} | "
            f"{statistics.fmean(s['scenarios_fully_correct']):.1f}/{s['scenarios_total']} | "
            f"{_fmt(statistics.fmean(prec) if prec else None, '.0%')} | "
            f"{sum(s['false_alarms'])}/{s['normal_scenarios'] * s['runs']} | {s['failed_runs']} | "
            f"{_fmt(s['tool_calls_mean'], '.1f')} | {_fmt(s['duration_s_mean'], '.0f', ' s')} | {_fmt(s['cost_usd_equiv_total'], '.2f', ' USD')} |"
        )
    lines += ["", "Action precision = share of recommended actions in the oracle's acceptable set (the official scorer ignores extra actions). "
              "False alarms = problems reported on scenarios whose oracle is `normal` (summed over runs).", ""]

    lines += ["## Pass rate per check", "", "| Check | " + " | ".join(s["name"] for s in summaries) + " |",
              "|---|" + "---|" * len(summaries)]
    for key in summaries[0]["per_check_pass_rate"]:
        lines.append(f"| {key} | " + " | ".join(f"{s['per_check_pass_rate'].get(key, 0):.0%}" for s in summaries) + " |")

    ew_ids = sorted({sid for s in summaries for run in s["early_warning"] for sid in run})
    if ew_ids:
        lines += ["", "## Early warning", ""]
        for sid in ew_ids:
            for s in summaries:
                hits = [run.get(sid) for run in s["early_warning"]]
                first = next((h for h in hits if h), None)
                if first:
                    lines.append(f"- {sid}, {s['name']}: decision at {first['decision'][11:16]}, "
                                 f"{first['minutes_before_first_errors']:.0f} min before first interface errors, "
                                 f"{first['minutes_before_significant_loss']:.0f} min before significant packet loss "
                                 f"({sum(1 for h in hits if h)}/{len(hits)} runs warned).")
                else:
                    lines.append(f"- {sid}, {s['name']}: no warning before the cutoff.")

    if meta.get("mode") == "replay":
        lines += ["", "## Detection time (replay)", "",
                  "First minute each system flagged a problem (decision_timestamp), against the start of the oracle event window.", "",
                  "| Scenario | Event starts | " + " | ".join(
                      f"{name} run {i}" if len(runs) > 1 else name
                      for name, runs in details.items() for i in range(1, len(runs) + 1)) + " |",
                  "|---|---|" + "---|" * sum(len(r) for r in details.values())]
        for s in meta["oracle_windows"]:
            cells = []
            for runs in details.values():
                for preds in runs:
                    p = next((p for p in preds if p and p["scenario_id"] == s["scenario_id"]), None)
                    cells.append("–" if not p or p["problem_type"] == "normal" else p["decision_timestamp"][11:16])
            lines.append(f"| {s['scenario_id']} | {s['start']} | " + " | ".join(cells) + " |")
        for s in summaries:
            if s.get("wakes_mean") is not None:
                lines.append(f"\n{s['name']}: {s['wakes_mean']:.1f} watchdog wakes (agent calls) per scenario on average.")

    lines += ["", "## Predictions per run", ""]
    for name, runs in details.items():
        lines += [f"### {name}", "", "| Run | " + " | ".join(p["scenario_id"] for p in runs[0] if p) + " |",
                  "|---|" + "---|" * sum(1 for p in runs[0] if p)]
        for i, preds in enumerate(runs, 1):
            cells = [f"{p['problem_type']}<br>{p['observed_device']}<br>{', '.join(p['recommended_actions'])}" if p else "FAILED" for p in preds]
            lines.append(f"| {i} | " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines)


def _fmt(v, spec, suffix=""):
    return "–" if v is None else f"{v:{spec}}{suffix}"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reps", type=int, default=3)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--effort", default=DEFAULT_EFFORT)
    p.add_argument("--mode", choices=["snapshot", "replay"], default="snapshot")
    p.add_argument("--baseline-only", action="store_true")
    p.add_argument("--from-runs", nargs="+", type=Path, help="re-aggregate existing run dirs instead of running")
    p.add_argument("--pack-dir", type=Path, default=PACK_DIR)
    p.add_argument("--max-actions", type=int, help="cap recommended actions in the export step (default: no cap)")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    pack_dir = a.pack_dir.resolve()
    pack_tag = "" if pack_dir == PACK_DIR.resolve() else f"_{pack_dir.name}"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"eval_{a.mode}{pack_tag}_{stamp}"
    # The official scorer comes from the v2 pack; the oracle from the pack being evaluated.
    score, oracle = load_official_scorer(PACK_DIR), load_oracle(pack_dir)
    cutoffs = eval_cutoffs(oracle)
    ids = scenario_ids(pack_dir)

    base_preds = baseline_predictions(pack_dir, a.mode, cutoffs)
    summaries = [summarize("Rule baseline", [{"predictions": base_preds}], oracle, score, pack_dir)]
    details = {"Rule baseline": [base_preds]}
    meta = {
        "timestamp": stamp, "model": a.model, "effort": a.effort, "mode": a.mode,
        "pack": pack_dir.name, "cutoffs": cutoffs, "max_actions": a.max_actions,
        "oracle_windows": [{"scenario_id": s["scenario_id"], "start": s["event_window"]["start"][11:16]}
                           for s in oracle["scenarios"]],
    }

    if not a.baseline_only:
        if a.from_runs:
            run_dirs = a.from_runs
        else:
            eval_root = RUNS_DIR / name
            run_dirs = []
            for rep in range(1, a.reps + 1):
                run_root = eval_root / f"rep{rep}"
                print(f"Agent repetition {rep}/{a.reps} -> {run_root}")
                agent_repetition(run_root, a.model, a.effort, a.workers, pack_dir, a.mode, cutoffs, a.max_actions)
                run_dirs.append(run_root)
            meta["agent_runs_dir"] = str(eval_root.relative_to(PROJECT_ROOT))
        runs = []
        for d in run_dirs:
            records = load_records(d)
            by_id = {r["scenario_id"]: r for r in records}
            preds = [by_id[sid]["prediction"] if sid in by_id else None for sid in ids]
            runs.append({"predictions": preds, "records": records})
        summaries.append(summarize("LLM agent", runs, oracle, score, pack_dir))
        details["LLM agent"] = [r["predictions"] for r in runs]

    try:
        from netobs.runner_cli import find_claude
        import subprocess
        meta["claude_version"] = subprocess.run([find_claude(), "--version"], capture_output=True, text=True).stdout.strip()
    except Exception:
        pass

    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / f"{name}.json").write_text(
        json.dumps({"meta": meta, "summaries": summaries, "predictions": details}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    md = render_markdown(summaries, meta, details)
    (RESULTS_DIR / f"{name}.md").write_text(md, encoding="utf-8")
    print(md.split("## Pass rate")[0])
    print(f"Report: {RESULTS_DIR / f'{name}.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
