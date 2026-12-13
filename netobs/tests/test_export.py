from jsonschema import Draft202012Validator

from netobs import runner_cli
from netobs.export import classification_schema, output_enums, to_prediction, validate_predictions
from netobs.schema import diagnosis_schema
from tests.conftest import SCENARIOS, ts

DIAG_OK = {
    "status": "ok", "summary": "Bez problému.", "observed_device": None, "suspected_link_id": None,
    "affected_metrics": [], "probable_causes": [], "next_steps": [], "trend_warnings": [],
}
DIAG_LINK = {
    "status": "warning", "summary": "Klesá optický příjem.", "observed_device": "core-r1",
    "suspected_link_id": "link-core-access", "affected_metrics": ["optical_rx_dbm"],
    "probable_causes": [{"cause": "Degradace optické trasy", "confidence": 0.8, "evidence": ["-0.22 dBm/min"]}],
    "next_steps": ["Zkontrolovat transceiver a vlákno"], "trend_warnings": ["Pokles optického výkonu"],
}


def test_diagnosis_schema_accepts_examples(topology):
    v = Draft202012Validator(diagnosis_schema(topology))
    assert not list(v.iter_errors(DIAG_OK))
    assert not list(v.iter_errors(DIAG_LINK))
    assert list(v.iter_errors({**DIAG_OK, "observed_device": "router-x"}))


def test_classification_schema_uses_pack_enums(pack_dir):
    problem_types, actions = output_enums(pack_dir)
    schema = classification_schema(pack_dir)
    assert schema["properties"]["problem_type"]["enum"] == problem_types
    assert "normal" in problem_types and len(actions) == 12


def test_ok_status_always_exports_normal():
    pred = to_prediction("01", DIAG_OK, None, ts("10:59"))
    assert pred["problem_type"] == "normal"
    assert pred["recommended_actions"] == [] and pred["observed_device"] is None


def test_prediction_timestamps_come_from_clock():
    pred = to_prediction("06", DIAG_LINK, {"problem_type": "optical_signal_degradation",
                                            "recommended_actions": ["inspect_fiber_path"]}, ts("10:35"))
    assert pred["decision_timestamp"] == pred["observed_until"] == "2026-11-09T10:35:00"
    assert pred["suspected_link_id"] == "link-core-access"


def test_full_prediction_file_validates(pack_dir):
    preds = [to_prediction(sid, DIAG_OK, None, ts("10:59")) for sid in SCENARIOS]
    assert validate_predictions({"predictions": preds}, pack_dir) == []
    assert validate_predictions({"predictions": preds[:6]}, pack_dir)  # needs exactly 7


def test_agent_args_disable_builtin_tools(tmp_path, topology):
    args = runner_cli.agent_args(tmp_path / "mcp.json", diagnosis_schema(topology), "m", "high")
    assert args[args.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in args
    assert args[args.index("--allowedTools") + 1] == "mcp__netobs"


# --- action cap in the export step -------------------------------------------
from netobs.export import CLASSIFIER_SYSTEM_PROMPT, cap_actions, classifier_system_prompt

CLS_3 = {"problem_type": "optical_signal_degradation",
         "recommended_actions": ["inspect_optical_module", "inspect_fiber_path", "inspect_interface_errors"]}


def test_classification_schema_cap_is_opt_in(pack_dir):
    assert "maxItems" not in classification_schema(pack_dir)["properties"]["recommended_actions"]
    capped = classification_schema(pack_dir, max_actions=2)
    v = Draft202012Validator(capped)
    assert capped["properties"]["recommended_actions"]["maxItems"] == 2
    assert list(v.iter_errors(CLS_3))
    assert not list(v.iter_errors(cap_actions(CLS_3, 2)))


def test_classifier_prompt_unchanged_without_cap():
    assert classifier_system_prompt() == CLASSIFIER_SYSTEM_PROMPT
    capped = classifier_system_prompt(2)
    assert capped.startswith(CLASSIFIER_SYSTEM_PROMPT) and "nejvýše 2" in capped


def test_cap_actions_keeps_priority_order():
    assert cap_actions(CLS_3, 2)["recommended_actions"] == ["inspect_optical_module", "inspect_fiber_path"]
    assert cap_actions(CLS_3, None) is CLS_3
    assert cap_actions(None, 2) is None
    assert CLS_3["recommended_actions"][2] == "inspect_interface_errors"  # input not mutated


def test_classify_applies_cap_and_passes_it_to_claude(monkeypatch, tmp_path, pack_dir):
    seen = {}

    def fake_run_claude(args, prompt, cwd, trace_path):
        seen["args"], seen["trace"] = args, trace_path.name
        return runner_cli.ClaudeResult(dict(CLS_3), {}, [])

    monkeypatch.setattr(runner_cli, "run_claude", fake_run_claude)
    out = runner_cli.classify(DIAG_LINK, tmp_path, "m", pack_dir, max_actions=1)
    assert out["recommended_actions"] == ["inspect_optical_module"]
    assert "nejvýše 1" in seen["args"][seen["args"].index("--system-prompt") + 1]
    assert '"maxItems": 1' in seen["args"][seen["args"].index("--json-schema") + 1]
    assert seen["trace"] == "export_trace.jsonl"
    assert runner_cli.classify(DIAG_OK, tmp_path, "m", pack_dir, max_actions=1) is None


def test_reclassify_keeps_diagnosis_and_replay_decision_time(tmp_path, pack_dir):
    import importlib.util
    from netobs.config import PROJECT_ROOT
    spec = importlib.util.spec_from_file_location("reclassify", PROJECT_ROOT / "eval" / "reclassify.py")
    reclassify = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reclassify)

    old_cls = dict(CLS_3)
    rec = {"scenario_id": "06", "diagnosis": DIAG_LINK, "classification": old_cls,
           "observed_until": "2026-11-09T10:35:00", "first_warning": "2026-11-09T10:10:00",
           "prediction": to_prediction("06", DIAG_LINK, old_cls, ts("10:35"), decided_at=ts("10:10"))}
    calls = []

    def fake_classify(diagnosis, run_dir, model, pack, max_actions, trace_name):
        calls.append((max_actions, trace_name))
        return cap_actions(CLS_3, max_actions)

    new = reclassify.reclassify_record(rec, tmp_path, "m", pack_dir, 2, classify_fn=fake_classify)
    assert calls == [(2, "reclassify_trace.jsonl")]
    assert new["diagnosis"] is DIAG_LINK and new["classification_original"] == old_cls
    assert new["prediction"]["recommended_actions"] == ["inspect_optical_module", "inspect_fiber_path"]
    assert new["prediction"]["decision_timestamp"] == "2026-11-09T10:10:00"
    assert new["prediction"]["observed_until"] == "2026-11-09T10:35:00"
    assert rec["prediction"]["recommended_actions"] == CLS_3["recommended_actions"]
