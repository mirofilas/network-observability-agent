"""Scenario data loading and the simulated clock.

`MetricStore` holds a whole scenario. Everything the agent (or analytics) sees goes
through `MetricStore.view(now)`, which returns a `ScenarioView` containing *copies*
of only the samples with ``timestamp <= now``. The view keeps no reference to the
full data, so nothing downstream can read the future. The cutoff rule matches the
pack's ``slice_metrics.py`` (``timestamp <= cutoff``).

The pack's oracle file is deliberately never read anywhere in this package
(enforced by tests/test_store.py::test_package_never_reads_oracle).
"""
from __future__ import annotations

import csv
import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from types import MappingProxyType

from .config import PACK_DIR
from .metrics import METRIC_NAMES

Value = float | None


def parse_ts(value: str | datetime) -> datetime:
    """Parse a naive ISO 8601 timestamp (the pack's synthetic local time)."""
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)


def format_ts(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%S")


@dataclass(frozen=True)
class Sample:
    timestamp: datetime
    device: str
    values: Mapping[str, Value]

    def get(self, metric: str) -> Value:
        return self.values.get(metric)


def _parse_value(raw: str) -> Value:
    raw = raw.strip()
    return None if raw == "" else float(raw)


def read_samples(csv_path: Path) -> list[Sample]:
    with open(csv_path, newline="", encoding="utf8") as fh:
        reader = csv.DictReader(fh)
        missing = set(METRIC_NAMES) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{csv_path}: missing columns {sorted(missing)}")
        samples = [
            Sample(
                timestamp=parse_ts(row["timestamp"]),
                device=row["device"],
                values=MappingProxyType({m: _parse_value(row[m]) for m in METRIC_NAMES}),
            )
            for row in reader
        ]
    samples.sort(key=lambda s: (s.timestamp, s.device))
    return samples


def load_manifest(pack_dir: Path = PACK_DIR) -> dict:
    return json.loads((Path(pack_dir) / "scenario_manifest.json").read_text(encoding="utf8"))


class ScenarioView:
    """Read-only, time-bounded view of one scenario: only data with timestamp <= now."""

    def __init__(self, scenario_id: str, now: datetime, samples: list[Sample]):
        if any(s.timestamp > now for s in samples):
            raise ValueError("ScenarioView must not contain samples after 'now'")
        self.scenario_id = scenario_id
        self.now = now
        by_device: dict[str, list[Sample]] = {}
        for s in samples:
            by_device.setdefault(s.device, []).append(s)
        self._by_device = {d: tuple(v) for d, v in by_device.items()}

    @property
    def devices(self) -> tuple[str, ...]:
        return tuple(sorted(self._by_device))

    @property
    def observed_until(self) -> datetime | None:
        """Timestamp of the newest sample actually present in the view."""
        last = [v[-1].timestamp for v in self._by_device.values() if v]
        return max(last) if last else None

    @property
    def start(self) -> datetime | None:
        first = [v[0].timestamp for v in self._by_device.values() if v]
        return min(first) if first else None

    def samples(self, device: str) -> tuple[Sample, ...]:
        return self._by_device.get(device, ())

    def latest(self, device: str) -> Sample | None:
        s = self.samples(device)
        return s[-1] if s else None

    def series(
        self,
        device: str,
        metric: str,
        window_minutes: int | None = None,
    ) -> list[tuple[datetime, float]]:
        """(timestamp, value) pairs, skipping missing values. Optionally only the last N minutes."""
        if metric not in METRIC_NAMES:
            raise KeyError(f"unknown metric {metric!r}")
        since = None
        if window_minutes is not None:
            since = self.now - timedelta(minutes=window_minutes - 1)
        return [
            (s.timestamp, v)
            for s in self.samples(device)
            if (v := s.get(metric)) is not None and (since is None or s.timestamp >= since)
        ]

    def has_metric(self, device: str, metric: str) -> bool:
        return any(s.get(metric) is not None for s in self.samples(device))

    def __len__(self) -> int:
        return sum(len(v) for v in self._by_device.values())


class MetricStore:
    """A whole scenario. Hand out data only through `view(now)`."""

    def __init__(self, scenario_id: str, samples: list[Sample]):
        if not samples:
            raise ValueError("empty scenario")
        self.scenario_id = scenario_id
        self._samples = samples
        self.start = samples[0].timestamp
        self.end = samples[-1].timestamp
        self.devices = tuple(sorted({s.device for s in samples}))

    @classmethod
    def from_csv(cls, csv_path: str | Path, scenario_id: str | None = None) -> MetricStore:
        path = Path(csv_path)
        return cls(scenario_id or path.stem, read_samples(path))

    @classmethod
    def from_pack(cls, scenario_id: str, pack_dir: Path = PACK_DIR) -> MetricStore:
        manifest = load_manifest(pack_dir)
        for entry in manifest["scenarios"]:
            if entry["scenario_id"] == scenario_id:
                return cls(scenario_id, read_samples(Path(pack_dir) / entry["file"]))
        raise KeyError(f"scenario {scenario_id!r} not in manifest")

    def view(self, now: str | datetime | None = None) -> ScenarioView:
        """Snapshot of everything observed up to and including `now` (default: end of data)."""
        cutoff = self.end if now is None else parse_ts(now)
        return ScenarioView(
            self.scenario_id, cutoff, [s for s in self._samples if s.timestamp <= cutoff]
        )


class SimulatedClock:
    """Steps 'now' through a scenario for replay mode."""

    def __init__(self, start: datetime, end: datetime, step_minutes: int = 1):
        if step_minutes < 1:
            raise ValueError("step_minutes must be >= 1")
        self.start, self.end, self.step = start, end, timedelta(minutes=step_minutes)

    @classmethod
    def for_store(cls, store: MetricStore, step_minutes: int = 1, until: str | datetime | None = None):
        end = store.end if until is None else min(store.end, parse_ts(until))
        return cls(store.start, end, step_minutes)

    def ticks(self) -> Iterator[datetime]:
        t = self.start
        while t <= self.end:
            yield t
            t += self.step
