"""Run the diagnostic agent through `claude -p` (Claude Code, subscription login).

For each scenario:
  1. agent call   - Claude Code with ONLY our MCP tools (built-in tools disabled),
                    Czech system prompt, Diagnosis JSON schema; full stream-json trace saved
  2. export call  - constrained classification of the Czech diagnosis to the oracle codes

Usage:
    python -m netobs.runner_cli --scenario 02
    python -m netobs.runner_cli --all            # writes agent_predictions.json
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .config import PACK_DIR, PROJECT_ROOT
from .export import (
    cap_actions,
    classification_prompt,
    classification_schema,
    classifier_system_prompt,
    to_prediction,
    validate_predictions,
)
from .mcp_server import SERVER_NAME
from .schema import diagnosis_schema
from .store import MetricStore, format_ts, load_manifest
from .topology import Topology

SYSTEM_PROMPT_FILE = Path(__file__).parent / "prompts" / "system_cs.md"
RUNS_DIR = PROJECT_ROOT / "runs"
DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "high"
CALL_TIMEOUT_S = 900

# Evaluation protocol from the pack README (public): scenario 06 is judged only on
# data up to and including 10:35. Other scenarios use the full hour.
EVAL_CUTOFFS = {"06": "2026-11-09T10:35:00"}


class RunError(RuntimeError):
    pass


def find_claude() -> str:
    """Prefer the native claude.exe behind the npm shim (avoids cmd.exe quoting)."""
    if env := os.environ.get("NETOBS_CLAUDE_BIN"):
        return env
    shim = shutil.which("claude")
    if not shim:
        raise RunError("claude CLI not found on PATH (or set NETOBS_CLAUDE_BIN)")
    native = Path(shim).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    return str(native) if native.exists() else shim


@dataclass
class ClaudeResult:
    structured: dict
    result_msg: dict
    tool_calls: list[str]


def run_claude(args: list[str], prompt: str, cwd: Path, trace_path: Path) -> ClaudeResult:
    """Run `claude -p` with stream-json output; save every event to trace_path."""
    cmd = [find_claude(), "-p", *args, "--output-format", "stream-json", "--verbose"]
    proc = subprocess.run(
        cmd, input=prompt, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
        timeout=CALL_TIMEOUT_S,
    )
    trace_path.write_text(proc.stdout, encoding="utf-8")
    if proc.stderr.strip():
        trace_path.with_suffix(".stderr.txt").write_text(proc.stderr, encoding="utf-8")

    result_msg, tool_calls, init = None, [], None
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        msg = json.loads(line)
        if msg.get("type") == "system" and msg.get("subtype") == "init":
            init = msg
        elif msg.get("type") == "assistant":
            tool_calls += [b["name"] for b in msg["message"]["content"] if b.get("type") == "tool_use"]
        elif msg.get("type") == "result":
            result_msg = msg

    if init is not None:
        # Guard: the agent must have no tool that can read files or run commands.
        allowed = {"StructuredOutput"} | {t for t in init.get("tools", []) if t.startswith(f"mcp__{SERVER_NAME}__")}
        extra = set(init.get("tools", [])) - allowed
        if extra:
            raise RunError(f"unexpected tools available to the agent: {sorted(extra)}")
    if result_msg is None:
        raise RunError(f"no result from claude (exit {proc.returncode}): {proc.stderr[-500:]}")
    if result_msg.get("is_error") or result_msg.get("structured_output") is None:
        raise RunError(f"claude run failed: {result_msg.get('subtype')} {str(result_msg.get('result'))[:500]}")
    return ClaudeResult(result_msg["structured_output"], result_msg, tool_calls)


def agent_args(mcp_config: Path, schema: dict, model: str, effort: str) -> list[str]:
    return [
        "--tools", "",                       # no built-in tools: no Read/Bash/Grep on the pack
        "--strict-mcp-config", "--mcp-config", str(mcp_config),
        "--allowedTools", f"mcp__{SERVER_NAME}",
        "--setting-sources", "project",      # run dir has no project settings -> no user hooks/plugins
        "--system-prompt-file", str(SYSTEM_PROMPT_FILE),
        "--no-session-persistence",
        "--model", model, "--effort", effort,
        "--json-schema", json.dumps(schema, ensure_ascii=False),
    ]


def classifier_args(schema: dict, model: str, max_actions: int | None = None) -> list[str]:
    return [
        "--tools", "", "--strict-mcp-config", "--setting-sources", "project",
        "--system-prompt", classifier_system_prompt(max_actions), "--no-session-persistence",
        "--model", model, "--effort", "low",
        "--json-schema", json.dumps(schema, ensure_ascii=False),
    ]


def run_agent(
    scenario_id: str, observed_until: datetime, run_dir: Path, model: str, effort: str,
    pack_dir: Path = PACK_DIR, context: str | None = None, tag: str | None = None,
) -> ClaudeResult:
    """One agent call with the MCP server pinned at `observed_until`.

    `context` is extra Czech text for the user prompt (replay: wake reason + memory).
    `tag` distinguishes files when one scenario has several calls (replay wakes).
    """
    suffix = f"_{tag}" if tag else ""
    run_dir.mkdir(parents=True, exist_ok=True)
    mcp_config = run_dir / f"mcp{suffix}.json"
    mcp_config.write_text(json.dumps({"mcpServers": {SERVER_NAME: {
        "type": "stdio",
        "command": sys.executable,
        "args": ["-m", "netobs.mcp_server", "--scenario", scenario_id,
                 "--now", format_ts(observed_until), "--pack-dir", str(pack_dir)],
    }}}, indent=2), encoding="utf-8")

    prompt = f"Aktuální čas monitoringu: {format_ts(observed_until)}.\n"
    if context:
        prompt += context.rstrip() + "\n"
    prompt += "Proveď diagnostiku stavu sledované sítě podle svého postupu a vrať strukturovaný výstup."
    topology = Topology.from_pack(pack_dir)
    return run_claude(agent_args(mcp_config, diagnosis_schema(topology), model, effort),
                      prompt, run_dir, run_dir / f"agent_trace{suffix}.jsonl")


def classify(
    diagnosis: dict, run_dir: Path, model: str, pack_dir: Path = PACK_DIR,
    max_actions: int | None = None, trace_name: str = "export_trace.jsonl",
) -> dict | None:
    """Map a non-ok Czech diagnosis to the oracle codes (separate constrained call).

    `max_actions` caps the recommended actions (None = no cap, the M3–M5 behaviour).
    """
    if diagnosis["status"] == "ok":
        return None
    cls = run_claude(classifier_args(classification_schema(pack_dir, max_actions), model, max_actions),
                     classification_prompt(diagnosis), run_dir, run_dir / trace_name)
    return cap_actions(cls.structured, max_actions)


def run_scenario(
    scenario_id: str, run_root: Path, now: str | None = None, model: str = DEFAULT_MODEL,
    effort: str = DEFAULT_EFFORT, pack_dir: Path = PACK_DIR, max_actions: int | None = None,
) -> dict:
    """Snapshot mode: one agent call at `now` (default end of data)."""
    observed_until = MetricStore.from_pack(scenario_id, pack_dir).view(now).observed_until
    run_dir = run_root / scenario_id
    agent = run_agent(scenario_id, observed_until, run_dir, model, effort, pack_dir)
    diagnosis = agent.structured
    classification = classify(diagnosis, run_dir, model, pack_dir, max_actions)
    prediction = to_prediction(scenario_id, diagnosis, classification, observed_until)
    record = {
        "scenario_id": scenario_id,
        "mode": "snapshot",
        "observed_until": format_ts(observed_until),
        "model": model,
        "effort": effort,
        "max_actions": max_actions,
        "tool_calls": agent.tool_calls,
        "num_turns": agent.result_msg.get("num_turns"),
        "duration_s": round(agent.result_msg.get("duration_ms", 0) / 1000, 1),
        "cost_usd_equiv": agent.result_msg.get("total_cost_usd"),
        "usage": agent.result_msg.get("usage"),
        "diagnosis": diagnosis,
        "classification": classification,
        "prediction": prediction,
    }
    (run_dir / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--scenario")
    g.add_argument("--all", action="store_true")
    p.add_argument("--now", help="cutoff override (single scenario only)")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--effort", default=DEFAULT_EFFORT)
    p.add_argument("--pack-dir", type=Path, default=PACK_DIR)
    p.add_argument("--max-actions", type=int, help="cap recommended actions (default: no cap)")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    run_root = RUNS_DIR / datetime.now().strftime("%Y%m%d-%H%M%S")
    ids = [s["scenario_id"] for s in load_manifest(a.pack_dir)["scenarios"]] if a.all else [a.scenario]
    predictions = []
    for sid in ids:
        now = (a.now if a.scenario else None) or EVAL_CUTOFFS.get(sid)
        rec = run_scenario(sid, run_root, now, a.model, a.effort, a.pack_dir, a.max_actions)
        predictions.append(rec["prediction"])
        d, pr = rec["diagnosis"], rec["prediction"]
        print(f"[{sid}] {d['status']:8s} device={pr['observed_device']} link={pr['suspected_link_id']} "
              f"type={pr['problem_type']} actions={pr['recommended_actions']} "
              f"tools={len(rec['tool_calls'])} {rec['duration_s']}s")
        print(f"      {d['summary']}")

    out = {"predictions": predictions}
    (run_root / "agent_predictions.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nRun saved to {run_root}")
    if a.all:
        errors = validate_predictions(out, a.pack_dir)
        print("Schema validation:", "OK" if not errors else errors)
        return 1 if errors else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
