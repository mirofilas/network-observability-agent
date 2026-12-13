"""Export: internal Czech Diagnosis -> one record of the pack's agent_output_schema.json.

The agent never sees the oracle's label lists while diagnosing. Mapping its free-text
diagnosis to the fixed `problem_type` / `recommended_actions` codes is a separate,
constrained classification call (see runner_cli.classify). The enums are read from
the pack's public output schema, not from the oracle.
"""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from .config import PACK_DIR
from .store import format_ts

CLASSIFIER_SYSTEM_PROMPT = (
    "Jsi klasifikátor výstupů diagnostického agenta pro síťovou observabilitu. "
    "Dostaneš diagnózu v češtině. Přiřaď jí přesně jeden typ problému a doporučené akce "
    "výhradně z povolených kódů ve schématu. Vyber jen akce, které odpovídají doporučeným "
    "krokům a příčinám v diagnóze (obvykle 1–3). Pokud diagnóza neuvádí žádný problém, "
    "zvol 'normal' a žádné akce. Nic nedomýšlej nad rámec diagnózy."
)


def classifier_system_prompt(max_actions: int | None = None) -> str:
    """Classifier instructions; with `max_actions`, keep only the top-priority actions.

    Without a cap the classifier tends to map every next step in the diagnosis,
    including steps for less likely causes, to an action code. A capped run asks
    for the actions that verify the most probable cause, most important first.
    """
    if max_actions is None:
        return CLASSIFIER_SYSTEM_PROMPT
    return (
        CLASSIFIER_SYSTEM_PROMPT
        + " Akce seřaď od nejdůležitější. Zahrň jen akce, které ověřují nejpravděpodobnější "
        "příčinu (s nejvyšší jistotou); kroky k méně pravděpodobným příčinám vynech. "
        f"Počet akcí: nejvýše {max_actions}."
    )


def cap_actions(classification: dict | None, max_actions: int | None) -> dict | None:
    """Enforce the cap in code too, keeping the classifier's priority order."""
    if classification is None or max_actions is None:
        return classification
    return {**classification, "recommended_actions": classification["recommended_actions"][:max_actions]}


def load_output_schema(pack_dir: Path = PACK_DIR) -> dict:
    return json.loads((Path(pack_dir) / "agent_output_schema.json").read_text(encoding="utf8"))


def output_enums(pack_dir: Path = PACK_DIR) -> tuple[list[str], list[str]]:
    item = load_output_schema(pack_dir)["properties"]["predictions"]["items"]["properties"]
    return item["problem_type"]["enum"], item["recommended_actions"]["items"]["enum"]


def classification_schema(pack_dir: Path = PACK_DIR, max_actions: int | None = None) -> dict:
    problem_types, actions = output_enums(pack_dir)
    action_list = {"type": "array", "items": {"type": "string", "enum": actions}, "uniqueItems": True}
    if max_actions is not None:
        action_list["maxItems"] = max_actions
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["problem_type", "recommended_actions"],
        "properties": {
            "problem_type": {"type": "string", "enum": problem_types},
            "recommended_actions": action_list,
        },
    }


def classification_prompt(diagnosis: dict) -> str:
    return (
        "Diagnóza agenta (JSON):\n"
        + json.dumps(diagnosis, ensure_ascii=False, indent=2)
        + "\n\nVrať typ problému a doporučené akce podle schématu."
    )


def to_prediction(
    scenario_id: str, diagnosis: dict, classification: dict | None, observed_until, decided_at=None
) -> dict:
    """Build one oracle-format prediction. Timestamps come from the clock, not the LLM.

    `decided_at` (replay mode) is when the problem was first flagged; it defaults to
    `observed_until` (snapshot mode decides at the end of the observed data).
    """
    ts = format_ts(observed_until)
    decision_ts = format_ts(decided_at) if decided_at is not None else ts
    if diagnosis["status"] == "ok" or classification is None:
        problem_type, actions, device, link = "normal", [], None, None
    else:
        problem_type = classification["problem_type"]
        actions = list(dict.fromkeys(classification["recommended_actions"]))
        device, link = diagnosis["observed_device"], diagnosis["suspected_link_id"]
        if problem_type == "normal":
            actions, device, link = [], None, None
    return {
        "scenario_id": scenario_id,
        "problem_type": problem_type,
        "observed_device": device,
        "suspected_link_id": link,
        "recommended_actions": actions,
        "decision_timestamp": decision_ts if problem_type != "normal" else ts,
        "observed_until": ts,
    }


def validate_predictions(obj: dict, pack_dir: Path = PACK_DIR) -> list[str]:
    """Errors against agent_output_schema.json (empty list = valid)."""
    validator = Draft202012Validator(load_output_schema(pack_dir))
    return [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in validator.iter_errors(obj)]
