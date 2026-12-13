"""Agent tools: thin, provider-neutral wrappers over the M1 analytics.

Each tool returns a small JSON-serialisable dict. The same `Toolbox` is exposed to
`claude -p` through the MCP server now and can back an Anthropic API loop later.
All data comes from a `ScenarioView`, so no tool can return anything after "now".
"""
from __future__ import annotations

from datetime import datetime

from . import analytics as A
from .metrics import METRIC_NAMES, METRICS
from .store import ScenarioView
from .topology import Topology

TOOL_DESCRIPTIONS: dict[str, str] = {
    "get_overview": (
        "Přehled stavu všech prvků k aktuálnímu času: které metriky jsou teď mimo baseline, "
        "počet zaznamenaných událostí a výrazné zhoršující se trendy. Začni tímto nástrojem."
    ),
    "get_current_metrics": (
        "Aktuální hodnoty všech metrik jednoho prvku porovnané s jeho baseline "
        "(medián prvních 10 minut), včetně z-skóre a od kdy je metrika mimo normál."
    ),
    "get_metric_history": (
        "Zhuštěná historie jedné metriky prvku (max. 12 úseků s průměrem, minimem a maximem). "
        "Volitelně jen posledních N minut (window_minutes)."
    ),
    "get_trend": (
        "Lineární trend metriky: sklon za minutu, R², celková změna a zda se metrika zhoršuje. "
        "S parametrem threshold odhadne, za kolik minut by trend dosáhl této hodnoty."
    ),
    "get_events": (
        "Seznam událostí prvku (souvislé intervaly anomálií s dotčenými metrikami) "
        "a intervalů nedostupnosti (service_available = 0)."
    ),
    "get_topology": (
        "Topologie: role prvku, sousedé, spoje, cesta k jádru sítě a to, ke kterému spoji "
        "patří jednotlivé metriky. Bez parametru vrátí celou topologii."
    ),
    "compare_onset": (
        "Pořadí prvků podle začátku anomálií (nejdříve první; při shodě dříve ten blíže jádru). "
        "Pomáhá odlišit zdroj problému od následných symptomů. Volitelně jen pro jednu metriku."
    ),
}
TOOL_NAMES = tuple(TOOL_DESCRIPTIONS)


def _hm(t: datetime | None) -> str | None:
    return t.strftime("%H:%M") if t else None


def _r(x: float | None, nd: int = 3) -> float | None:
    return None if x is None else round(x, nd)


class Toolbox:
    def __init__(self, view: ScenarioView, topology: Topology):
        self.view = view
        self.topology = topology

    # --- validation ----------------------------------------------------
    def _check(self, device: str | None = None, metric: str | None = None) -> dict | None:
        if device is not None and device not in self.view.devices:
            return {"error": f"Neznámý prvek {device!r}. Dostupné: {list(self.view.devices)}"}
        if metric is not None and metric not in METRIC_NAMES:
            return {"error": f"Neznámá metrika {metric!r}. Dostupné: {list(METRIC_NAMES)}"}
        if device is not None and metric is not None and not self.view.has_metric(device, metric):
            return {"error": f"Prvek {device} metriku {metric} neměří."}
        return None

    def _trend_dict(self, r: A.TrendResult) -> dict:
        return {
            "device": r.device,
            "metric": r.metric,
            "unit": METRICS[r.metric].unit,
            "from": _hm(r.start),
            "to": _hm(r.end),
            "slope_per_min": _r(r.slope_per_min, 4),
            "r2": _r(r.r2),
            "fitted_start": _r(r.first_fit),
            "fitted_now": _r(r.last_fit),
            "total_change": _r(r.total_change),
            "degrading": r.degrading,
            "significant": r.significant,
            "minutes_to_threshold": _r(r.minutes_to_threshold, 1),
        }

    # --- tools -------------------------------------------------------------
    def get_overview(self) -> dict:
        devices = []
        for d in self.view.devices:
            status = A.device_status(self.view, d)
            events = A.detect_events(self.view, d)
            devices.append({
                "device": d,
                "role": self.topology.devices.get(d),
                "anomalous_now": [
                    {"metric": s.metric, "current": _r(s.current), "baseline": _r(s.baseline),
                     "z": _r(s.z, 1), "since": _hm(s.anomalous_since)}
                    for s in status.values() if s.anomalous
                ],
                "events_so_far": len(events),
                "last_event": (
                    {"from": _hm(events[-1].start), "to": _hm(events[-1].end),
                     "metrics": list(events[-1].metrics), "ongoing": events[-1].ongoing}
                    if events else None
                ),
            })
        return {
            "date": self.view.now.strftime("%Y-%m-%d"),
            "now": _hm(self.view.now),
            "data_from": _hm(self.view.start),
            "observed_until": _hm(self.view.observed_until),
            "devices": devices,
            "degrading_trends": [self._trend_dict(r) for r in A.significant_degrading_trends(self.view)],
        }

    def get_current_metrics(self, device: str) -> dict:
        if err := self._check(device):
            return err
        status = A.device_status(self.view, device)
        return {
            "device": device,
            "at": _hm(self.view.observed_until),
            "metrics": [
                {"metric": s.metric, "unit": METRICS[s.metric].unit, "current": _r(s.current),
                 "baseline": _r(s.baseline), "z": _r(s.z, 1), "anomalous": s.anomalous,
                 "since": _hm(s.anomalous_since)}
                for s in status.values() if s.current is not None
            ],
        }

    def get_metric_history(self, device: str, metric: str, window_minutes: int | None = None) -> dict:
        if err := self._check(device, metric):
            return err
        buckets = A.summarize_history(self.view, device, metric, window_minutes)
        return {
            "device": device,
            "metric": metric,
            "unit": METRICS[metric].unit,
            "buckets": [
                {"from": _hm(b.start), "to": _hm(b.end), "mean": _r(b.mean), "min": _r(b.min), "max": _r(b.max)}
                for b in buckets
            ],
        }

    def get_trend(
        self, device: str, metric: str, window_minutes: int | None = None, threshold: float | None = None
    ) -> dict:
        if err := self._check(device, metric):
            return err
        r = A.trend(self.view, device, metric, window_minutes, threshold)
        if r is None:
            return {"device": device, "metric": metric, "error": "Málo dat pro výpočet trendu (min. 10 bodů)."}
        return self._trend_dict(r)

    def get_events(self, device: str) -> dict:
        if err := self._check(device):
            return err
        return {
            "device": device,
            "events": [
                {"from": _hm(e.start), "to": _hm(e.end), "minutes": e.duration_minutes,
                 "metrics": list(e.metrics), "peak_z": _r(e.peak_z, 1),
                 "worst_values": {m: _r(v) for m, v in e.worst_values.items()}, "ongoing": e.ongoing}
                for e in A.detect_events(self.view, device)
            ],
            "unavailable_intervals": [
                {"from": _hm(a), "to": _hm(b)} for a, b in A.availability_drops(self.view, device)
            ],
        }

    def get_topology(self, device: str | None = None) -> dict:
        if device is not None:
            if err := self._check(device):
                return err
            return self.topology.describe(device)
        return {
            "devices": [self.topology.describe(d) for d in self.topology.devices],
            "notes": list(self.topology.notes),
        }

    def compare_onset(self, metric: str | None = None) -> dict:
        if err := self._check(metric=metric):
            return err
        metrics = (metric,) if metric else None
        return {
            "metric": metric or "any",
            "ranking": [
                {"device": c.device, "onset": _hm(c.onset), "depth_from_core": c.depth,
                 "peak_z": _r(c.peak_z, 1), "metrics": list(c.metrics)}
                for c in A.rank_root_cause_candidates(self.view, self.topology, metrics)
            ],
        }

    def call(self, name: str, arguments: dict | None = None) -> dict:
        if name not in TOOL_NAMES:
            return {"error": f"Neznámý nástroj {name!r}"}
        return getattr(self, name)(**(arguments or {}))
