"""Re-run only the export classification on saved agent runs (one cheap LLM call per scenario).

The agent's Czech diagnoses stay exactly as they were; only the mapping to the oracle
codes is redone, for example with an action cap. This isolates the effect of the
export step from the run-to-run variance of the agent itself.

Each input run dir is copied to `<out-root>/<run dir name>/`; the originals are not touched.

    python eval/reclassify.py --max-actions 2 --out-root runs/reclass_cap2 runs/eval_X/rep1 runs/eval_X/rep2
    python eval/run_eval.py --max-actions 2 --from-runs runs/reclass_cap2/rep1 runs/reclass_cap2/rep2
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from netobs.config import PACK_DIR
from netobs.export import to_prediction
from netobs.runner_cli import DEFAULT_MODEL, classify


def reclassify_record(rec: dict, run_dir: Path, model: str, pack_dir: Path, max_actions: int | None,
                      classify_fn=classify) -> dict:
    """Return a copy of a result.json record with a fresh classification and prediction."""
    diagnosis = rec["diagnosis"]
    classification = classify_fn(diagnosis, run_dir, model, pack_dir, max_actions,
                                 trace_name="reclassify_trace.jsonl")
    first = rec.get("first_warning")  # replay records only
    prediction = to_prediction(rec["scenario_id"], diagnosis, classification,
                               datetime.fromisoformat(rec["observed_until"]),
                               decided_at=datetime.fromisoformat(first) if first else None)
    return {**rec, "max_actions": max_actions, "classification": classification,
            "classification_original": rec.get("classification"), "prediction": prediction}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_dirs", nargs="+", type=Path)
    p.add_argument("--out-root", type=Path, required=True)
    p.add_argument("--max-actions", type=int)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--pack-dir", type=Path, default=PACK_DIR)
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    for src in a.run_dirs:
        dst_root = a.out_root / src.name
        print(f"== {src} -> {dst_root}")
        for path in sorted(src.glob("*/result.json")):
            rec = json.loads(path.read_text(encoding="utf8"))
            dst = dst_root / path.parent.name
            dst.mkdir(parents=True, exist_ok=True)
            new = reclassify_record(rec, dst, a.model, a.pack_dir.resolve(), a.max_actions)
            (dst / "result.json").write_text(json.dumps(new, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  {rec['scenario_id']}: {rec['prediction']['recommended_actions']} -> "
                  f"{new['prediction']['recommended_actions']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
