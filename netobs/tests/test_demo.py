import importlib.util
import json

from netobs.config import PROJECT_ROOT

_spec = importlib.util.spec_from_file_location("demo", PROJECT_ROOT / "eval" / "demo.py")
demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo)


def test_demo_builds_from_replay_record(tmp_path, pack_dir):
    diag = {"status": "warning", "summary": "Klesá optika <b>", "observed_device": "core-r1",
            "suspected_link_id": "link-core-access", "probable_causes": [{"cause": "vlákno", "confidence": 0.6, "evidence": ["x"]}],
            "next_steps": ["Zkontrolovat SFP"], "trend_warnings": []}
    pred = {"scenario_id": "06", "problem_type": "optical_signal_degradation", "observed_device": "core-r1",
            "suspected_link_id": "link-core-access", "recommended_actions": ["inspect_fiber_path"],
            "decision_timestamp": "2026-11-09T10:10:00", "observed_until": "2026-11-09T10:35:00"}
    rec = {"scenario_id": "06", "mode": "replay", "model": "m", "observed_until": "2026-11-09T10:35:00",
           "first_warning": "2026-11-09T10:10:00", "tool_calls": [], "diagnosis": diag, "prediction": pred,
           "timeline": [{"at": "2026-11-09T10:10:00", "reason": "trend", "diagnosis": diag}]}
    (tmp_path / "06").mkdir()
    (tmp_path / "06" / "result.json").write_text(json.dumps(rec), encoding="utf8")
    page = demo.build(tmp_path, pack_dir, "Demo")
    assert page.count('<svg class="chart"') == len(demo.CHART_METRICS)
    assert "Klesá optika &lt;b&gt;" in page  # agent text is escaped
    assert "první varování 10:10" in page and "✓" in page
