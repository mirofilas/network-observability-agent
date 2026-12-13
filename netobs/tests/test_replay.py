"""Offline tests for M4: watchdog, replay loop (fake agent), baseline replay."""
from pathlib import Path

import pytest

from netobs import replay
from netobs.rules_baseline import diagnose, predict_replay
from netobs.runner_cli import ClaudeResult, EVAL_CUTOFFS
from netobs.store import MetricStore, SimulatedClock
from netobs.watchdog import Watchdog
from tests.conftest import SCENARIOS, ts


def wakes(store, until=None):
    wd = Watchdog()
    return [w for t in SimulatedClock.for_store(store, until=until).ticks() if (w := wd.check(store.view(t)))]


def test_watchdog_silent_on_normal_operation(stores):
    assert wakes(stores["01"]) == []


def test_watchdog_s06_wakes_on_trend_before_anomaly(stores):
    ws = wakes(stores["06"], EVAL_CUTOFFS["06"])
    assert [(w.at, [s.kind for s in w.new_signals]) for w in ws] == [
        (ts("10:10"), ["trend"]),
        (ts("10:20"), ["anomaly"]),
    ]


def test_watchdog_s07_wakes_on_each_flap_and_recovery(stores):
    ws = wakes(stores["07"])
    assert [w.at for w in ws] == [ts(t) for t in ("10:12", "10:14", "10:27", "10:29", "10:41", "10:44")]
    assert [bool(w.cleared_devices) for w in ws] == [False, True] * 3


@pytest.mark.parametrize("sid", SCENARIOS)
def test_watchdog_is_bounded(stores, sid):
    assert len(wakes(stores[sid], EVAL_CUTOFFS.get(sid))) <= 6


def test_wake_context_lists_memory(stores):
    w = wakes(stores["06"], EVAL_CUTOFFS["06"])[1]
    ctx = replay.wake_context(w, [{"at": "2026-11-09T10:10:00", "diagnosis": {
        "status": "warning", "observed_device": "core-r1", "suspected_link_id": "link-core-access",
        "summary": "Klesá optika."}}])
    assert "10:10 [warning] core-r1 / link-core-access: Klesá optika." in ctx
    assert "anomálie core-r1/optical_rx_dbm" in ctx


@pytest.fixture
def fake_agent(monkeypatch, stores, topology):
    """Replace claude -p with the rule baseline, so the replay loop runs offline."""
    calls = []

    def run_agent(scenario_id, observed_until, run_dir, model, effort, pack_dir, context=None, tag=None):
        calls.append((scenario_id, observed_until, context))
        d = diagnose(stores[scenario_id].view(observed_until), topology)
        status = "ok" if d["problem_type"] == "normal" else "warning"
        diag = {"status": status, "observed_device": d["device"], "suspected_link_id": d["link"],
                "summary": d["problem_type"]}
        return ClaudeResult(diag, {"duration_ms": 1000, "total_cost_usd": 0.01}, ["mcp__netobs__get_overview"])

    def classify(diagnosis, run_dir, model, pack_dir, max_actions=None):
        return {"problem_type": diagnosis["summary"], "recommended_actions": ["inspect_fiber_path"]}

    monkeypatch.setattr(replay, "run_agent", run_agent)
    monkeypatch.setattr(replay, "classify", classify)
    return calls


def test_replay_s06_decides_at_first_warning_and_never_sees_future(fake_agent, tmp_path):
    rec = replay.run_replay("06", tmp_path, EVAL_CUTOFFS["06"])
    assert rec["wakes"] == 2
    assert all(now <= ts("10:35") for _, now, _ in fake_agent)
    assert rec["first_warning"] == "2026-11-09T10:10:00"
    p = rec["prediction"]
    assert p["decision_timestamp"] == "2026-11-09T10:10:00" and p["observed_until"] == "2026-11-09T10:35:00"
    assert p["problem_type"] == "optical_signal_degradation"
    assert (tmp_path / "06" / "result.json").exists()


def test_replay_without_wakes_predicts_normal(fake_agent, tmp_path):
    rec = replay.run_replay("01", tmp_path)
    assert rec["wakes"] == 0 and fake_agent == []
    assert rec["prediction"]["problem_type"] == "normal"


def test_second_wake_carries_memory(fake_agent, tmp_path):
    replay.run_replay("06", tmp_path, EVAL_CUTOFFS["06"])
    assert "předchozí diagnózy" in fake_agent[1][2]


def _e(at, status, device):
    return {"at": f"2026-11-09T{at}:00", "diagnosis": {"status": status, "observed_device": device}}


def test_finalize_uses_last_verdict_and_trailing_run():
    # transient warnings later retracted -> normal (the agent's last word wins)
    final, first = replay.finalize([_e("10:31", "warning", "srv-app1"), _e("10:32", "ok", None),
                                    _e("10:44", "warning", "core-r1"), _e("10:46", "ok", None)])
    assert final["status"] == "ok" and first is None
    # unrelated early blip on another device does not set the decision time
    final, first = replay.finalize([_e("10:05", "warning", "access-sw1"), _e("10:13", "incident", "access-sw1"),
                                    _e("10:24", "incident", "core-r1"), _e("10:41", "incident", "core-r1")])
    assert final["observed_device"] == "core-r1" and first == ts("10:24")
    # a warning that escalates on the same device keeps the earliest time
    _, first = replay.finalize([_e("10:10", "warning", "core-r1"), _e("10:20", "warning", "core-r1")])
    assert first == ts("10:10")
    assert replay.finalize([])[1] is None


def test_baseline_replay_first_warning(stores, topology):
    p = predict_replay("06", stores["06"], topology, EVAL_CUTOFFS["06"])
    assert p["decision_timestamp"] == "2026-11-09T10:10:00"
    p = predict_replay("07", stores["07"], topology)
    assert p["decision_timestamp"] == "2026-11-09T10:12:00"
