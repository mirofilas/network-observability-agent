"""Re-apply replay.finalize() to saved replay runs (no LLM calls).

Used once after the verdict rule changed from "latest non-ok diagnosis" to "last
diagnosis" (M5). The original record is kept as result_v1.json. If the new verdict is
a different non-ok diagnosis than the one already classified, the scenario would need
a new classification call; the script reports it and leaves that record unchanged.

    python eval/refinalize_replay.py runs/eval_replay_X/rep1 [more run dirs]
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from netobs.export import to_prediction
from netobs.replay import finalize
from netobs.store import format_ts


def refinalize(path: Path) -> str:
    rec = json.loads(path.read_text(encoding="utf8"))
    final, first = finalize(rec["timeline"])
    if final["status"] != "ok" and final != rec["diagnosis"]:
        return f"{rec['scenario_id']}: NEEDS RECLASSIFICATION (left unchanged)"
    classification = rec["classification"] if final["status"] != "ok" else None
    pred = to_prediction(rec["scenario_id"], final, classification,
                         datetime.fromisoformat(rec["observed_until"]), decided_at=first)
    changed = pred != rec["prediction"]
    if changed:
        backup = path.with_name("result_v1.json")
        if not backup.exists():
            backup.write_text(path.read_text(encoding="utf8"), encoding="utf8")
        old = rec["prediction"]
        rec.update(diagnosis=final, classification=classification, prediction=pred,
                   first_warning=format_ts(first) if first else None)
        path.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf8")
        return (f"{rec['scenario_id']}: {old['problem_type']}/{old['observed_device']} @{old['decision_timestamp'][11:16]}"
                f" -> {pred['problem_type']}/{pred['observed_device']} @{pred['decision_timestamp'][11:16]}")
    return f"{rec['scenario_id']}: unchanged"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    for d in map(Path, sys.argv[1:]):
        print(f"== {d}")
        for p in sorted(d.glob("*/result.json")):
            print("  " + refinalize(p))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
