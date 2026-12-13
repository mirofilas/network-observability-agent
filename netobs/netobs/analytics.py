"""Deterministic analytics over a `ScenarioView`.

All functions take a view (data up to "now") and never see the future. They return
small dataclasses that agent tools (M2) will turn into compact summaries; the LLM
reasons over these results instead of raw rows.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .metrics import (
    BASELINE_MINUTES,
    METRIC_NAMES,
    METRICS,
    MIN_BASELINE_SAMPLES,
    Z_THRESHOLD,
)
from .store import ScenarioView
from .topology import Topology

MINUTE = timedelta(minutes=1)


# --------------------------------------------------------------------------
# Baseline and point-wise anomaly detection
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Baseline:
    median: float
    scale: float  # robust sigma (1.4826 * MAD), floored by MetricSpec.min_scale
    n: int


def compute_baseline(
    view: ScenarioView, device: str, metric: str, minutes: int = BASELINE_MINUTES
) -> Baseline | None:
    """Median/MAD over the first `minutes` of observed data. None if too few samples."""
    if view.start is None:
        return None
    cutoff = view.start + timedelta(minutes=minutes - 1)
    values = [v for t, v in view.series(device, metric) if t <= cutoff]
    if len(values) < MIN_BASELINE_SAMPLES:
        return None
    med = statistics.median(values)
    mad = statistics.median(abs(v - med) for v in values)
    return Baseline(med, max(1.4826 * mad, METRICS[metric].min_scale), len(values))


@dataclass(frozen=True)
class PointAssessment:
    timestamp: datetime
    value: float
    deviation: float  # signed so that positive = worse (bad direction)
    z: float
    anomalous: bool


def assess(metric: str, value: float, baseline: Baseline) -> tuple[float, float, bool]:
    spec = METRICS[metric]
    deviation = value - baseline.median if spec.bad_direction == "up" else baseline.median - value
    z = deviation / baseline.scale
    beyond_soft = (spec.soft_max is not None and value > spec.soft_max) or (
        spec.soft_min is not None and value < spec.soft_min
    )
    anomalous = deviation >= spec.min_delta and (z >= Z_THRESHOLD or beyond_soft)
    return deviation, z, anomalous


def assess_series(view: ScenarioView, device: str, metric: str) -> list[PointAssessment]:
    baseline = compute_baseline(view, device, metric)
    if baseline is None:
        return []
    out = []
    for t, v in view.series(device, metric):
        deviation, z, anomalous = assess(metric, v, baseline)
        out.append(PointAssessment(t, v, deviation, z, anomalous))
    return out


# --------------------------------------------------------------------------
# Current device status
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class MetricStatus:
    metric: str
    current: float | None
    baseline: float | None
    z: float | None
    anomalous: bool
    anomalous_since: datetime | None  # start of the ongoing anomalous run


def device_status(view: ScenarioView, device: str) -> dict[str, MetricStatus]:
    status = {}
    for metric in METRIC_NAMES:
        points = assess_series(view, device, metric)
        if not points:
            series = view.series(device, metric)
            status[metric] = MetricStatus(metric, series[-1][1] if series else None, None, None, False, None)
            continue
        last = points[-1]
        since = None
        if last.anomalous:
            since = last.timestamp
            for p in reversed(points):
                if not p.anomalous:
                    break
                since = p.timestamp
        baseline = compute_baseline(view, device, metric)
        status[metric] = MetricStatus(
            metric, last.value, baseline.median if baseline else None, last.z, last.anomalous, since
        )
    return status


# --------------------------------------------------------------------------
# Events (contiguous anomalous intervals) and availability flaps
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Event:
    device: str
    start: datetime
    end: datetime
    metrics: tuple[str, ...]
    peak_z: float
    worst_values: dict[str, float] = field(default_factory=dict)
    ongoing: bool = False

    @property
    def duration_minutes(self) -> int:
        return int((self.end - self.start) / MINUTE) + 1


def detect_events(
    view: ScenarioView,
    device: str,
    metrics: tuple[str, ...] | None = None,
    merge_gap_minutes: int = 1,
) -> list[Event]:
    """Group anomalous minutes (any of `metrics`) into events.

    Two anomalous runs separated by at most `merge_gap_minutes` normal minutes are merged.
    """
    metrics = metrics or METRIC_NAMES
    anomalous_at: dict[datetime, list[PointAssessment | tuple[str, PointAssessment]]] = {}
    for metric in metrics:
        for p in assess_series(view, device, metric):
            if p.anomalous:
                anomalous_at.setdefault(p.timestamp, []).append((metric, p))
    if not anomalous_at:
        return []

    groups: list[list[datetime]] = []
    for t in sorted(anomalous_at):
        if groups and (t - groups[-1][-1]) <= MINUTE * (merge_gap_minutes + 1):
            groups[-1].append(t)
        else:
            groups.append([t])

    events = []
    last_seen = view.observed_until
    for g in groups:
        hits = [hit for t in g for hit in anomalous_at[t]]
        worst: dict[str, float] = {}
        worst_z: dict[str, float] = {}
        for metric, p in hits:
            if metric not in worst_z or p.z > worst_z[metric]:
                worst_z[metric], worst[metric] = p.z, p.value
        events.append(
            Event(
                device=device,
                start=g[0],
                end=g[-1],
                metrics=tuple(sorted(worst)),
                peak_z=max(worst_z.values()),
                worst_values=worst,
                ongoing=g[-1] == last_seen,
            )
        )
    return events


def availability_drops(view: ScenarioView, device: str) -> list[tuple[datetime, datetime]]:
    """Intervals where service_available == 0."""
    drops: list[tuple[datetime, datetime]] = []
    for t, v in view.series(device, "service_available"):
        if v < 0.5:
            if drops and t - drops[-1][1] == MINUTE:
                drops[-1] = (drops[-1][0], t)
            else:
                drops.append((t, t))
    return drops


# --------------------------------------------------------------------------
# Trend
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class TrendResult:
    device: str
    metric: str
    n: int
    start: datetime
    end: datetime
    slope_per_min: float
    r2: float
    first_fit: float
    last_fit: float
    total_change: float
    degrading: bool  # slope points in the metric's bad direction
    significant: bool  # strong linear fit and change larger than the metric's min_delta
    minutes_to_threshold: float | None  # projected, only when a threshold is given


TREND_MIN_POINTS = 10
TREND_MIN_R2 = 0.8


def trend(
    view: ScenarioView,
    device: str,
    metric: str,
    window_minutes: int | None = None,
    threshold: float | None = None,
) -> TrendResult | None:
    points = view.series(device, metric, window_minutes)
    if len(points) < TREND_MIN_POINTS:
        return None
    t0 = points[0][0]
    xs = [(t - t0) / MINUTE for t, _ in points]
    ys = [v for _, v in points]
    if len(set(ys)) == 1:
        slope, intercept, r2 = 0.0, ys[0], 0.0
    else:
        slope, intercept = statistics.linear_regression(xs, ys)
        r2 = statistics.correlation(xs, ys) ** 2
    first_fit, last_fit = intercept, intercept + slope * xs[-1]
    total_change = last_fit - first_fit

    spec = METRICS[metric]
    degrading = slope > 0 if spec.bad_direction == "up" else slope < 0
    significant = r2 >= TREND_MIN_R2 and abs(total_change) >= spec.min_delta

    minutes_to_threshold = None
    if threshold is not None and degrading and slope != 0:
        minutes_to_threshold = max(0.0, (threshold - last_fit) / slope)

    return TrendResult(
        device, metric, len(points), points[0][0], points[-1][0], slope, r2,
        first_fit, last_fit, total_change, degrading, significant, minutes_to_threshold,
    )


def significant_degrading_trends(
    view: ScenarioView, window_minutes: int | None = None
) -> list[TrendResult]:
    """All device/metric pairs with a significant trend in the bad direction."""
    out = []
    for device in view.devices:
        for metric in METRIC_NAMES:
            if metric == "service_available":
                continue  # binary; flaps are handled by availability_drops
            r = trend(view, device, metric, window_minutes)
            if r and r.significant and r.degrading:
                out.append(r)
    return out


# --------------------------------------------------------------------------
# Localisation: which device degraded first
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Candidate:
    device: str
    onset: datetime
    depth: int
    peak_z: float
    metrics: tuple[str, ...]


def rank_root_cause_candidates(
    view: ScenarioView, topology: Topology, metrics: tuple[str, ...] | None = None
) -> list[Candidate]:
    """Devices with anomalies, ordered by onset, then most upstream, then severity.

    With 1-minute sampling several devices often degrade in the same minute; the
    topology tie-break prefers the upstream device, whose fault would explain the
    downstream symptoms.
    """
    out = []
    for device in view.devices:
        events = detect_events(view, device, metrics)
        if not events:
            continue
        out.append(
            Candidate(
                device=device,
                onset=min(e.start for e in events),
                depth=topology.depth(device),
                peak_z=max(e.peak_z for e in events),
                metrics=tuple(sorted({m for e in events for m in e.metrics})),
            )
        )
    return sorted(out, key=lambda c: (c.onset, c.depth, -c.peak_z))


# --------------------------------------------------------------------------
# History summary (for compact tool output)
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class HistoryBucket:
    start: datetime
    end: datetime
    mean: float
    min: float
    max: float


def summarize_history(
    view: ScenarioView, device: str, metric: str, window_minutes: int | None = None, buckets: int = 12
) -> list[HistoryBucket]:
    """Downsample a series into at most `buckets` equal-count buckets."""
    points = view.series(device, metric, window_minutes)
    if not points:
        return []
    size = max(1, -(-len(points) // buckets))  # ceil division
    out = []
    for i in range(0, len(points), size):
        chunk = points[i : i + size]
        vals = [v for _, v in chunk]
        out.append(HistoryBucket(chunk[0][0], chunk[-1][0], statistics.fmean(vals), min(vals), max(vals)))
    return out
