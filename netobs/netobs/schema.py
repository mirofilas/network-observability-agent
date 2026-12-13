"""The agent's own diagnosis format (richer than the oracle export format).

Free-text fields are in Czech. Timestamps are not part of this schema: the runner
sets them from the clock, never the LLM.
"""
from __future__ import annotations

from .metrics import METRIC_NAMES
from .topology import Topology


def diagnosis_schema(topology: Topology) -> dict:
    devices = sorted(topology.devices)
    links = sorted(topology.links)
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "status", "summary", "observed_device", "suspected_link_id", "affected_metrics",
            "probable_causes", "next_steps", "trend_warnings",
        ],
        "properties": {
            "status": {
                "type": "string",
                "enum": ["ok", "warning", "incident"],
                "description": "ok = bez problému; warning = zhoršující se trend bez výpadku; incident = probíhající nebo proběhlý problém.",
            },
            "summary": {"type": "string", "description": "Shrnutí diagnózy v češtině (2–4 věty)."},
            "observed_device": {
                "type": ["string", "null"],
                "enum": [*devices, None],
                "description": "Prvek, na kterém je problém primárně pozorován (zdroj, ne následný symptom). null pokud status = ok.",
            },
            "suspected_link_id": {
                "type": ["string", "null"],
                "enum": [*links, None],
                "description": "Spoj, pokud důkazy ukazují na konkrétní linku; jinak null.",
            },
            "affected_metrics": {
                "type": "array",
                "items": {"type": "string", "enum": list(METRIC_NAMES)},
                "uniqueItems": True,
            },
            "probable_causes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["cause", "confidence", "evidence"],
                    "properties": {
                        "cause": {"type": "string"},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                        "evidence": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
            "next_steps": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Doporučené další diagnostické kroky v češtině. Prázdné pokud status = ok.",
            },
            "trend_warnings": {"type": "array", "items": {"type": "string"}},
        },
    }
