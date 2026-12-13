"""Cheap deterministic watchdog for replay mode.

At every clock tick it computes a set of *signals* from the analytics (no LLM):
  - ("anomaly", device, metric)  metric currently anomalous
  - ("trend",   device, metric)  significant degrading trend
It wakes the agent only when the situation changes in a way worth a new look:
  - a device enters an abnormal state, or gains a new signal kind/metric
  - a device that was abnormal returns fully to normal
Metrics flickering on and off on a device that stays abnormal do not wake the agent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from . import analytics as A
from .store import ScenarioView


@dataclass(frozen=True, order=True)
class Signal:
    kind: str  # "anomaly" | "trend"
    device: str
    metric: str

    def describe(self) -> str:
        label = {"anomaly": "anomálie", "trend": "zhoršující se trend"}[self.kind]
        return f"{label} {self.device}/{self.metric}"


def current_signals(view: ScenarioView) -> frozenset[Signal]:
    out = set()
    for d in view.devices:
        for s in A.device_status(view, d).values():
            if s.anomalous:
                out.add(Signal("anomaly", d, s.metric))
    for t in A.significant_degrading_trends(view):
        out.add(Signal("trend", t.device, t.metric))
    return frozenset(out)


@dataclass
class Wake:
    at: datetime
    new_signals: list[Signal]
    cleared_devices: list[str]
    active_signals: list[Signal]

    def reason(self) -> str:
        parts = []
        if self.new_signals:
            parts.append("nové signály: " + ", ".join(s.describe() for s in self.new_signals))
        if self.cleared_devices:
            parts.append("návrat do normálu: " + ", ".join(self.cleared_devices))
        return "; ".join(parts)


@dataclass
class Watchdog:
    # signals seen since the device last became abnormal (device -> signals)
    _seen: dict[str, set[Signal]] = field(default_factory=dict)

    def check(self, view: ScenarioView) -> Wake | None:
        active = current_signals(view)
        by_device: dict[str, set[Signal]] = {}
        for s in active:
            by_device.setdefault(s.device, set()).add(s)

        new = sorted(s for d, sigs in by_device.items() for s in sigs if s not in self._seen.get(d, set()))
        cleared = sorted(d for d in self._seen if d not in by_device)

        for d in cleared:
            del self._seen[d]
        for d, sigs in by_device.items():
            self._seen.setdefault(d, set()).update(sigs)

        if not new and not cleared:
            return None
        return Wake(view.now, new, cleared, sorted(active))
