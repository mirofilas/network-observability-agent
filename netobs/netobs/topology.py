"""Logical topology loaded from the pack's topology.json.

Links are directed source -> target, where the source is the upstream side
(core-r1 -> access-sw1 -> srv-app1). Depth 0 is the most upstream device.
"""
from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from .config import PACK_DIR


@dataclass(frozen=True)
class MetricBinding:
    device: str
    metric: str
    role: str  # e.g. "uplink", "server_nic", or the optical direction


@dataclass(frozen=True)
class Link:
    id: str
    source: str
    target: str
    medium: str
    bindings: tuple[MetricBinding, ...]

    def other_end(self, device: str) -> str:
        return self.target if device == self.source else self.source


class Topology:
    def __init__(self, devices: dict[str, str], links: list[Link], notes: tuple[str, ...] = ()):
        self.devices = dict(devices)  # id -> role
        self.links = {l.id: l for l in links}
        self.notes = notes
        for l in links:
            for end in (l.source, l.target):
                if end not in self.devices:
                    raise ValueError(f"link {l.id} references unknown device {end!r}")
        self._depth = self._compute_depth()

    @classmethod
    def from_file(cls, path: str | Path) -> Topology:
        raw = json.loads(Path(path).read_text(encoding="utf8"))
        devices = {d["id"]: d["role"] for d in raw["devices"]}
        links = []
        for l in raw["links"]:
            bindings = []
            if mi := l.get("monitored_interface"):
                bindings.append(MetricBinding(mi["device"], mi["metric"], mi["role"]))
            for obs in l.get("optical_rx_observations", []):
                bindings.append(MetricBinding(obs["device"], obs["metric"], obs["direction"]))
            links.append(Link(l["id"], l["source"], l["target"], l["medium"], tuple(bindings)))
        return cls(devices, links, tuple(raw.get("measurement_notes", [])))

    @classmethod
    def from_pack(cls, pack_dir: Path = PACK_DIR) -> Topology:
        return cls.from_file(Path(pack_dir) / "topology.json")

    # --- structure -------------------------------------------------------
    def _compute_depth(self) -> dict[str, int]:
        targets = {l.target for l in self.links.values()}
        roots = [d for d in self.devices if d not in targets]
        depth = {r: 0 for r in roots}
        queue = deque(roots)
        while queue:
            d = queue.popleft()
            for l in self.links.values():
                if l.source == d and l.target not in depth:
                    depth[l.target] = depth[d] + 1
                    queue.append(l.target)
        return depth

    def depth(self, device: str) -> int:
        return self._depth[device]

    def links_of(self, device: str) -> list[Link]:
        return [l for l in self.links.values() if device in (l.source, l.target)]

    def neighbors(self, device: str) -> list[tuple[str, str]]:
        """(neighbor device, link id) pairs."""
        return [(l.other_end(device), l.id) for l in self.links_of(device)]

    def upstream_path(self, device: str) -> list[str]:
        """Devices between `device` and the root, nearest first (excluding `device`)."""
        path, current = [], device
        while True:
            parents = [l.source for l in self.links.values() if l.target == current]
            if not parents:
                return path
            current = parents[0]
            path.append(current)

    def downstream(self, device: str) -> list[str]:
        """All devices behind `device`, breadth-first."""
        out, queue = [], deque([device])
        while queue:
            d = queue.popleft()
            for l in self.links.values():
                if l.source == d and l.target not in out:
                    out.append(l.target)
                    queue.append(l.target)
        return out

    # --- metric <-> link mapping ----------------------------------------
    def link_for_metric(self, device: str, metric: str) -> str | None:
        """Which link a device-level metric describes, if the topology says so."""
        for l in self.links.values():
            for b in l.bindings:
                if b.device == device and b.metric == metric:
                    return l.id
        return None

    def metric_bindings(self, device: str) -> list[tuple[str, str, str]]:
        """(metric, link id, role) for every metric of `device` mapped to a link."""
        return [
            (b.metric, l.id, b.role)
            for l in self.links.values()
            for b in l.bindings
            if b.device == device
        ]

    def describe(self, device: str) -> dict:
        """Compact JSON-friendly description, used by agent tools."""
        return {
            "device": device,
            "role": self.devices[device],
            "depth_from_core": self.depth(device),
            "upstream_path": self.upstream_path(device),
            "downstream": self.downstream(device),
            "links": [
                {
                    "link_id": l.id,
                    "peer": l.other_end(device),
                    "medium": l.medium,
                    "direction": "upstream" if l.target == device else "downstream",
                }
                for l in self.links_of(device)
            ],
            "metric_to_link": [
                {"metric": m, "link_id": lid, "role": role} for m, lid, role in self.metric_bindings(device)
            ],
        }
