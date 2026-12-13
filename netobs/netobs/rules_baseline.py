"""Non-LLM rule-based diagnoser: the comparison point for the main hypothesis.

It uses exactly the same analytics and topology the agent gets through its tools,
then applies a fixed decision list. It knows the public label set from
agent_output_schema.json (as does the export step), but not the oracle.

Decision list (first match wins), for the top-ranked candidate device:
  1. nothing anomalous, no degrading trend            -> normal
  2. only a significant degrading optical trend        -> optical_signal_degradation (+ link)
  3. >= 2 separate availability drops on the device    -> intermittent_flapping
  4. application server with CPU / service anomalies   -> server_overload_and_service_outage
  5. interface utilisation anomalous                   -> link_congestion (+ link)
  6. interface errors and packet loss                  -> packet_loss_with_interface_errors
  7. latency anomalous                                 -> latency_degradation
  8. otherwise                                         -> packet loss / latency by dominant metric
"""
from __future__ import annotations

from . import analytics as A
from .export import to_prediction
from .store import ScenarioView
from .topology import Topology

ACTIONS = {
    "optical_signal_degradation": ["inspect_optical_module", "inspect_fiber_path"],
    "intermittent_flapping": ["inspect_interface_stability", "check_port_and_power"],
    "server_overload_and_service_outage": ["inspect_server_cpu", "check_application_service"],
    "link_congestion": ["inspect_interface_utilization", "inspect_traffic_sources"],
    "packet_loss_with_interface_errors": ["inspect_interface_errors", "check_physical_link"],
    "latency_degradation": ["inspect_latency_path", "check_link_utilization"],
}


def diagnose(view: ScenarioView, topology: Topology) -> dict:
    """Return (problem_type, device, link, actions) as a dict."""
    ranked = A.rank_root_cause_candidates(view, topology)
    trends = A.significant_degrading_trends(view)
    if not ranked and not trends:
        return {"problem_type": "normal", "device": None, "link": None, "actions": []}

    optical = [t for t in trends if t.metric == "optical_rx_dbm"]
    non_optical_metrics = {m for c in ranked for m in c.metrics} - {"optical_rx_dbm"}
    if optical and not non_optical_metrics:
        t = optical[0]
        return _result("optical_signal_degradation", t.device, topology.link_for_metric(t.device, t.metric))

    if not ranked:  # only non-optical trends, nothing anomalous yet: rules do not alert
        return {"problem_type": "normal", "device": None, "link": None, "actions": []}
    top = ranked[0]
    metrics = set(top.metrics)
    if len(A.availability_drops(view, top.device)) >= 2:
        return _result("intermittent_flapping", top.device)
    if topology.devices[top.device] == "application_server" and metrics & {"cpu_pct", "service_available"}:
        return _result("server_overload_and_service_outage", top.device)
    if "interface_util_pct" in metrics:
        return _result("link_congestion", top.device, topology.link_for_metric(top.device, "interface_util_pct"))
    if {"interface_errors_per_min", "packet_loss_pct"} <= metrics:
        return _result("packet_loss_with_interface_errors", top.device)
    if "latency_ms" in metrics:
        return _result("latency_degradation", top.device)
    if "optical_rx_dbm" in metrics:
        return _result("optical_signal_degradation", top.device, topology.link_for_metric(top.device, "optical_rx_dbm"))
    return _result("packet_loss_with_interface_errors", top.device)


def _result(problem_type: str, device: str, link: str | None = None) -> dict:
    return {"problem_type": problem_type, "device": device, "link": link, "actions": ACTIONS[problem_type]}


def predict_replay(scenario_id: str, store, topology: Topology, until=None) -> dict:
    """Replay mode: diagnose at every minute; decision = first minute flagged non-normal."""
    from .store import SimulatedClock

    first = None
    for now in SimulatedClock.for_store(store, until=until).ticks():
        if diagnose(store.view(now), topology)["problem_type"] != "normal":
            first = now
            break
    return predict(scenario_id, store.view(until), topology, decided_at=first)


def predict(scenario_id: str, view: ScenarioView, topology: Topology, decided_at=None) -> dict:
    """Oracle-format prediction, built the same way as the agent's."""
    d = diagnose(view, topology)
    diagnosis = {
        "status": "ok" if d["problem_type"] == "normal" else "incident",
        "observed_device": d["device"],
        "suspected_link_id": d["link"],
    }
    classification = {"problem_type": d["problem_type"], "recommended_actions": d["actions"]}
    return to_prediction(scenario_id, diagnosis, classification, view.observed_until, decided_at)
