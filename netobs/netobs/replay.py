"""Replay mode (M4): step the clock through a scenario; the watchdog wakes the agent.

Each wake is a fresh `claude -p` call with the MCP server pinned at that minute. The
agent's memory is explicit: the prompt lists its own earlier diagnoses from this run.
The scenario's verdict is the agent's last diagnosis; its decision_timestamp is the
first minute of the final run of warnings about the same device (see finalize).

    python -m netobs.replay --scenario 06            # stops at the eval cutoff (10:35)
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from .config import PACK_DIR
from .export import to_prediction
from .runner_cli import (
    DEFAULT_EFFORT, DEFAULT_MODEL, EVAL_CUTOFFS, RUNS_DIR, classify, run_agent,
)
from .store import MetricStore, SimulatedClock, format_ts
from .watchdog import Watchdog, Wake

OK_DIAGNOSIS = {"status": "ok", "observed_device": None, "suspected_link_id": None, "summary": ""}


def wake_context(wake: Wake, timeline: list[dict]) -> str:
    lines = [f"Probudil tě watchdog monitoringu. Důvod: {wake.reason()}."]
    if timeline:
        lines.append("Tvoje předchozí diagnózy v tomto běhu (od nejstarší):")
        for e in timeline:
            d = e["diagnosis"]
            where = " / ".join(x for x in (d.get("observed_device"), d.get("suspected_link_id")) if x) or "-"
            lines.append(f"- {e['at'][11:16]} [{d['status']}] {where}: {d['summary']}")
        lines.append("Navaž na ně: ověř je proti aktuálním datům a vrať aktuální diagnózu.")
    else:
        lines.append("Zatím jsi v tomto běhu žádnou diagnózu nevydal.")
    return "\n".join(lines)


def finalize(timeline: list[dict]) -> tuple[dict, datetime | None]:
    """Scenario verdict from a replay timeline.

    The verdict is the agent's LAST diagnosis: with memory, it keeps reporting a past
    incident as an incident, and it may retract an earlier warning (a transient that
    turned out benign). The decision time is the first wake of the trailing run of
    non-ok diagnoses on the same device as the verdict.
    """
    if not timeline or timeline[-1]["diagnosis"]["status"] == "ok":
        return OK_DIAGNOSIS, None
    final = timeline[-1]["diagnosis"]
    start = len(timeline) - 1
    while start > 0:
        prev = timeline[start - 1]["diagnosis"]
        if prev["status"] == "ok" or prev.get("observed_device") != final.get("observed_device"):
            break
        start -= 1
    return final, datetime.fromisoformat(timeline[start]["at"])


def run_replay(
    scenario_id: str, run_root: Path, until: str | None = None, step_minutes: int = 1,
    model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT, pack_dir: Path = PACK_DIR,
    max_actions: int | None = None,
) -> dict:
    store = MetricStore.from_pack(scenario_id, pack_dir)
    run_dir = run_root / scenario_id
    run_dir.mkdir(parents=True, exist_ok=True)
    watchdog = Watchdog()
    timeline: list[dict] = []
    tool_calls: list[str] = []
    duration = cost = 0.0
    end = None

    for now in SimulatedClock.for_store(store, step_minutes, until).ticks():
        view = store.view(now)
        end = view.observed_until
        wake = watchdog.check(view)
        if wake is None:
            continue
        res = run_agent(scenario_id, end, run_dir, model, effort, pack_dir,
                        context=wake_context(wake, timeline), tag=now.strftime("%H%M"))
        tool_calls += res.tool_calls
        duration += res.result_msg.get("duration_ms", 0) / 1000
        cost += res.result_msg.get("total_cost_usd") or 0
        timeline.append({
            "at": format_ts(end),
            "reason": wake.reason(),
            "tool_calls": len(res.tool_calls),
            "diagnosis": res.structured,
        })

    final, first_warning = finalize(timeline)
    classification = classify(final, run_dir, model, pack_dir, max_actions) if final["status"] != "ok" else None
    prediction = to_prediction(scenario_id, final, classification, end, decided_at=first_warning)

    record = {
        "scenario_id": scenario_id,
        "mode": "replay",
        "observed_until": format_ts(end),
        "model": model,
        "effort": effort,
        "max_actions": max_actions,
        "wakes": len(timeline),
        "first_warning": format_ts(first_warning) if first_warning else None,
        "tool_calls": tool_calls,
        "duration_s": round(duration, 1),
        "cost_usd_equiv": round(cost, 4),
        "timeline": timeline,
        "diagnosis": final,
        "classification": classification,
        "prediction": prediction,
    }
    (run_dir / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scenario", required=True)
    p.add_argument("--until", help="stop time; default = eval cutoff or end of data")
    p.add_argument("--step", type=int, default=1, help="clock step in minutes")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--effort", default=DEFAULT_EFFORT)
    p.add_argument("--max-actions", type=int, help="cap recommended actions (default: no cap)")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    run_root = RUNS_DIR / ("replay_" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    rec = run_replay(a.scenario, run_root, a.until or EVAL_CUTOFFS.get(a.scenario), a.step, a.model, a.effort,
                     max_actions=a.max_actions)
    for e in rec["timeline"]:
        d = e["diagnosis"]
        print(f"{e['at'][11:16]} [{d['status']}] {d.get('observed_device')} ({e['reason']})\n      {d['summary']}")
    print(f"\nfirst warning: {rec['first_warning']}  prediction: {rec['prediction']}\nRun saved to {run_root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
