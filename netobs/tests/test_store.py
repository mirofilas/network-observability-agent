import subprocess
import sys
from pathlib import Path

import pytest

from netobs.store import MetricStore, ScenarioView, SimulatedClock
from tests.conftest import EARLY_WARNING_CUTOFF, SCENARIOS, ts

DEVICES = ("access-sw1", "core-r1", "srv-app1")


@pytest.mark.parametrize("sid", SCENARIOS)
def test_full_scenario_loads(stores, sid):
    st = stores[sid]
    view = st.view()
    assert st.devices == DEVICES
    assert len(view) == 180
    assert (st.start, st.end) == (ts("10:00"), ts("10:59"))
    assert all(len(view.samples(d)) == 60 for d in DEVICES)


def test_view_contains_nothing_after_now(stores):
    view = stores["06"].view(EARLY_WARNING_CUTOFF)
    assert len(view) == 36 * 3
    assert view.observed_until == ts("10:35")
    assert all(s.timestamp <= ts("10:35") for d in view.devices for s in view.samples(d))


def test_view_between_samples_uses_last_full_minute(stores):
    view = stores["06"].view("2026-11-09T10:35:30")
    assert view.observed_until == ts("10:35")


def test_view_holds_no_reference_to_full_data(stores):
    view = stores["06"].view(EARLY_WARNING_CUTOFF)
    assert not any(isinstance(v, MetricStore) for v in vars(view).values())
    assert not hasattr(view, "_samples")


def test_scenario_view_rejects_future_samples(stores):
    samples = list(stores["01"].view().samples("core-r1"))
    with pytest.raises(ValueError):
        ScenarioView("01", ts("10:30"), samples)


def test_cutoff_matches_pack_slice_script(stores, pack_dir, tmp_path):
    """Our view(<= cutoff) must equal the pack's own slice_metrics.py output."""
    out = tmp_path / "scenario_06_prefix.csv"
    subprocess.run(
        [sys.executable, "-I", str(pack_dir / "slice_metrics.py"),
         str(pack_dir / "metrics" / "scenario_06.csv"), EARLY_WARNING_CUTOFF, str(out)],
        check=True, capture_output=True,
    )
    sliced = MetricStore.from_csv(out, "06").view()
    ours = stores["06"].view(EARLY_WARNING_CUTOFF)
    for d in DEVICES:
        assert sliced.samples(d) == ours.samples(d)


def test_series_window_and_missing_values(stores):
    view = stores["06"].view(EARLY_WARNING_CUTOFF)
    window = view.series("core-r1", "optical_rx_dbm", window_minutes=5)
    assert [t for t, _ in window] == [ts(f"10:{m}") for m in range(31, 36)]
    # srv-app1 has no optics: the empty CSV cells are skipped, not turned into zeros.
    assert view.series("srv-app1", "optical_rx_dbm") == []
    assert not view.has_metric("srv-app1", "optical_rx_dbm")


def test_unknown_metric_raises(stores):
    with pytest.raises(KeyError):
        stores["01"].view().series("core-r1", "bogus")


def test_simulated_clock(stores):
    st = stores["06"]
    assert len(list(SimulatedClock.for_store(st).ticks())) == 60
    assert len(list(SimulatedClock.for_store(st, step_minutes=5).ticks())) == 12
    ticks = list(SimulatedClock.for_store(st, until=EARLY_WARNING_CUTOFF).ticks())
    assert ticks[0] == ts("10:00") and ticks[-1] == ts("10:35")


def test_package_never_reads_oracle():
    """The agent package must not reference the oracle file at all."""
    pkg = Path(__file__).resolve().parents[1] / "netobs"
    offenders = [p.name for p in pkg.rglob("*.py") if "expected_results" in p.read_text(encoding="utf8")]
    assert offenders == []
