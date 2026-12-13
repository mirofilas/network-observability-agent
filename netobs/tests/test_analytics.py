"""M1 acceptance tests for the deterministic analytics layer.

These check that the analytics *detect* the signals in the data; they are not a
substitute for the end-to-end oracle scoring done in M3.
"""
import pytest

from netobs import analytics as A
from netobs.store import SimulatedClock
from tests.conftest import EARLY_WARNING_CUTOFF, SCENARIOS, ts


# --- scenario 01: negative control -----------------------------------------
def test_s01_no_anomalies_or_trends(stores):
    view = stores["01"].view()
    for d in view.devices:
        assert A.detect_events(view, d) == []
        assert not any(s.anomalous for s in A.device_status(view, d).values())
    assert A.significant_degrading_trends(view) == []


def test_s01_no_false_alarm_at_any_replay_step(stores):
    st = stores["01"]
    for now in SimulatedClock.for_store(st).ticks():
        view = st.view(now)
        assert not any(A.detect_events(view, d) for d in view.devices), now
        assert A.significant_degrading_trends(view) == [], now


# --- scenario 06: early warning on the 10:35 prefix -------------------------
def test_s06_prefix_flags_optical_trend(stores):
    view = stores["06"].view(EARLY_WARNING_CUTOFF)
    r = A.trend(view, "core-r1", "optical_rx_dbm")
    assert r.slope_per_min == pytest.approx(-0.22, abs=0.02)
    assert r.r2 > 0.95
    assert r.significant and r.degrading
    # The optical trend is the only significant degrading trend before the deadline.
    assert [(t.device, t.metric) for t in A.significant_degrading_trends(view)] == [
        ("core-r1", "optical_rx_dbm")
    ]


def test_s06_prefix_has_no_symptoms_other_than_optical(stores):
    view = stores["06"].view(EARLY_WARNING_CUTOFF)
    events = [e for d in view.devices for e in A.detect_events(view, d)]
    assert {(e.device, e.metrics) for e in events} == {("core-r1", ("optical_rx_dbm",))}


def test_s06_trend_detected_well_before_deadline(stores):
    st = stores["06"]
    first = next(
        now for now in SimulatedClock.for_store(st).ticks()
        if any(r.metric == "optical_rx_dbm" for r in A.significant_degrading_trends(st.view(now)))
    )
    assert first <= ts("10:20")


def test_s06_threshold_projection(stores):
    view = stores["06"].view(EARLY_WARNING_CUTOFF)
    r = A.trend(view, "core-r1", "optical_rx_dbm", threshold=-25.0)
    # -22.2 dBm now, falling ~0.22 dB/min -> about 12-13 minutes to -25 dBm.
    assert 10 < r.minutes_to_threshold < 15


# --- scenario 07: flapping ---------------------------------------------------
def test_s07_three_short_outages_on_access_switch(stores):
    view = stores["07"].view()
    events = A.detect_events(view, "access-sw1")
    assert [(e.start, e.end) for e in events] == [
        (ts("10:12"), ts("10:13")),
        (ts("10:27"), ts("10:28")),
        (ts("10:41"), ts("10:43")),
    ]
    assert all("service_available" in e.metrics for e in events)
    assert A.availability_drops(view, "access-sw1") == [(e.start, e.end) for e in events]
    assert A.detect_events(view, "core-r1") == []
    assert A.detect_events(view, "srv-app1") == []


# --- localisation ------------------------------------------------------------
def test_s03_core_router_ranked_first(stores, topology):
    view = stores["03"].view()
    ranked = A.rank_root_cause_candidates(view, topology)
    assert ranked[0].device == "core-r1"
    # All three devices degrade in the same minute; the upstream tie-break decides.
    assert len({c.onset for c in ranked}) == 1
    assert {"packet_loss_pct", "interface_errors_per_min"} <= set(ranked[0].metrics)


@pytest.mark.parametrize(
    "sid, device",
    [("02", "access-sw1"), ("04", "access-sw1"), ("05", "srv-app1"), ("06", "core-r1"), ("07", "access-sw1")],
)
def test_top_candidate(stores, topology, sid, device):
    assert A.rank_root_cause_candidates(stores[sid].view(), topology)[0].device == device


def test_s05_network_devices_stay_normal(stores):
    view = stores["05"].view()
    assert A.detect_events(view, "core-r1") == []
    assert A.detect_events(view, "access-sw1") == []
    status = A.device_status(stores["05"].view("2026-11-09T10:40:00"), "srv-app1")
    assert status["service_available"].anomalous
    assert status["service_available"].anomalous_since == ts("10:35")
    assert status["cpu_pct"].anomalous


# --- helpers -----------------------------------------------------------------
def test_trend_needs_enough_points(stores):
    assert A.trend(stores["06"].view("2026-11-09T10:05:00"), "core-r1", "optical_rx_dbm") is None


def test_no_baseline_means_no_judgement(stores):
    early = stores["07"].view("2026-11-09T10:02:00")
    assert A.assess_series(early, "access-sw1", "latency_ms") == []


@pytest.mark.parametrize("sid", SCENARIOS)
def test_history_summary_is_compact(stores, sid):
    view = stores[sid].view()
    buckets = A.summarize_history(view, "access-sw1", "latency_ms")
    assert 1 <= len(buckets) <= 12
    assert buckets[0].start == ts("10:00") and buckets[-1].end == ts("10:59")
    assert all(b.min <= b.mean <= b.max for b in buckets)
