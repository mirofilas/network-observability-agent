"""Metric definitions and detection parameters.

Soft limits come from the original data dictionary ("běžně ..." ranges). They are
domain priors, not production thresholds. Anomaly detection is primarily relative
to each device's own baseline.
"""
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class MetricSpec:
    name: str
    unit: str
    bad_direction: Literal["up", "down"]
    # Value beyond this soft limit counts as abnormal even with a small z-score.
    soft_max: float | None = None
    soft_min: float | None = None
    # Floor for the robust standard deviation (avoids z-scores exploding when MAD ~ 0).
    min_scale: float = 1.0
    # Minimal absolute deviation from baseline (in the bad direction) to call an anomaly.
    min_delta: float = 0.0


METRICS: dict[str, MetricSpec] = {
    m.name: m
    for m in (
        MetricSpec("latency_ms", "ms", "up", soft_max=20.0, min_scale=1.0, min_delta=5.0),
        MetricSpec("packet_loss_pct", "%", "up", soft_max=0.2, min_scale=0.05, min_delta=0.2),
        MetricSpec("cpu_pct", "%", "up", soft_max=50.0, min_scale=3.0, min_delta=15.0),
        MetricSpec("interface_util_pct", "%", "up", soft_max=60.0, min_scale=3.0, min_delta=15.0),
        MetricSpec("interface_errors_per_min", "count/min", "up", soft_max=0.0, min_scale=1.0, min_delta=1.0),
        MetricSpec("optical_rx_dbm", "dBm", "down", min_scale=0.2, min_delta=2.0),
        MetricSpec("service_available", "0/1", "down", soft_min=1.0, min_scale=1.0, min_delta=1.0),
    )
}

METRIC_NAMES: tuple[str, ...] = tuple(METRICS)

# z-score above which a bad-direction deviation is anomalous.
Z_THRESHOLD = 4.0
# Minutes from the start of the observed data used as the baseline window.
BASELINE_MINUTES = 10
# Minimum baseline samples before any anomaly judgement is made.
MIN_BASELINE_SAMPLES = 5
