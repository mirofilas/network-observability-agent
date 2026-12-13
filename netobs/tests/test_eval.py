"""Offline tests for the rule baseline and the evaluation harness (no LLM calls)."""
import importlib.util
import json
from pathlib import Path

import pytest

from netobs.config import PROJECT_ROOT

_spec = importlib.util.spec_from_file_location("run_eval", PROJECT_ROOT / "eval" / "run_eval.py")
run_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_eval)


@pytest.fixture(scope="module")
def official(pack_dir):
    return run_eval.load_official_scorer(pack_dir), run_eval.load_oracle(pack_dir)


def test_baseline_predictions_are_schema_valid_and_causal(pack_dir):
    preds = run_eval.baseline_predictions(pack_dir)
    assert run_eval.validate_predictions({"predictions": preds}, pack_dir) == []
    p06 = next(p for p in preds if p["scenario_id"] == "06")
    assert p06["decision_timestamp"] == p06["observed_until"] == "2026-11-09T10:35:00"


def test_summary_metrics(pack_dir, official):
    score, oracle = official
    preds = run_eval.baseline_predictions(pack_dir)
    s = run_eval.summarize("baseline", [{"predictions": preds}], oracle, score)
    assert s["max_score"] == 24
    assert s["false_alarms"] == [0] and s["normal_scenarios"] == 1
    assert s["scenarios_fully_correct"] == [7]
    ew = s["early_warning"][0]["06"]
    assert (ew["minutes_before_first_errors"], ew["minutes_before_significant_loss"]) == (8, 15)


def test_cutoffs_come_from_oracle(official):
    _, oracle = official
    assert run_eval.eval_cutoffs(oracle) == {"06": "2026-11-09T10:35:00"}


def test_false_alarm_and_precision_detect_bad_output(pack_dir, official):
    _, oracle = official
    preds = run_eval.baseline_predictions(pack_dir)
    bad = json.loads(json.dumps(preds))
    bad[0].update(problem_type="latency_degradation", recommended_actions=["inspect_latency_path"])
    bad[1]["recommended_actions"] = ["inspect_latency_path", "inspect_server_cpu", "check_port_and_power"]
    assert run_eval.false_alarms(bad, oracle) == 1
    assert run_eval.action_precision(bad, oracle) < run_eval.action_precision(preds, oracle)


def test_reaggregate_from_run_dirs(tmp_path, pack_dir, official):
    score, oracle = official
    for p in run_eval.baseline_predictions(pack_dir):
        d = tmp_path / p["scenario_id"]
        d.mkdir()
        rec = {"scenario_id": p["scenario_id"], "prediction": p, "tool_calls": ["a", "b"], "duration_s": 10.0,
               "cost_usd_equiv": 0.1}
        (d / "result.json").write_text(json.dumps(rec), encoding="utf8")
    records = run_eval.load_records(tmp_path)
    s = run_eval.summarize("agent", [{"predictions": [r["prediction"] for r in records], "records": records}],
                           oracle, score)
    assert s["tool_calls_mean"] == 2 and s["cost_usd_equiv_total"] == 0.7
    md = run_eval.render_markdown([s], {"timestamp": "t", "model": "m", "effort": "e"}, {"agent": [records and [r["prediction"] for r in records]]})
    assert "| agent | 1 |" in md
