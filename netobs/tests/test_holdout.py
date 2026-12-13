"""Hold-out pack (M5): generator output is well-formed and usable by the whole pipeline."""
import importlib.util
import json

import pytest

from netobs import analytics as A
from netobs.config import PROJECT_ROOT
from netobs.store import MetricStore
from netobs.tools import Toolbox
from netobs.topology import Topology


def _load(name):
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / "eval" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gen = _load("generate_holdout")
run_eval = _load("run_eval")


@pytest.fixture(scope="module")
def holdout(tmp_path_factory, pack_dir):
    out = tmp_path_factory.mktemp("holdout") / "pack"
    gen.write_pack(out, seed=2026)
    return out


def test_generation_is_deterministic(holdout, tmp_path, pack_dir):
    again = tmp_path / "again"
    gen.write_pack(again, seed=2026)
    for f in ("metrics/scenario_h04.csv", "expected_results.json"):
        assert (holdout / f).read_bytes() == (again / f).read_bytes()


def test_committed_pack_matches_generator(holdout):
    committed = PROJECT_ROOT / "holdout" / "pack_h1"
    if not committed.exists():
        pytest.skip("hold-out pack not generated")
    def norm(path):  # git's autocrlf may rewrite line endings on checkout
        return path.read_bytes().replace(b"\r\n", b"\n")

    for f in sorted(p.relative_to(holdout) for p in holdout.rglob("*") if p.is_file()):
        assert norm(committed / f) == norm(holdout / f), f


def test_pack_shape(holdout):
    oracle = json.loads((holdout / "expected_results.json").read_text(encoding="utf8"))
    ids = [s["scenario_id"] for s in oracle["scenarios"]]
    assert len(ids) == 12
    for sid in ids:
        view = MetricStore.from_pack(sid, holdout).view()
        assert len(view) == 180
    labels = {s["expected"]["problem_type"] for s in oracle["scenarios"]}
    assert labels == set(oracle["problem_type_enum"])  # every label is covered


def test_manifest_has_no_answers(holdout):
    text = (holdout / "scenario_manifest.json").read_text(encoding="utf8")
    assert "problem_type" not in text and "expected" not in text


def test_toolbox_runs_on_holdout(holdout):
    top = Topology.from_pack(holdout)
    for sid in ("h01", "h06", "h12"):
        tb = Toolbox(MetricStore.from_pack(sid, holdout).view(), top)
        json.dumps(tb.get_overview())


def test_baseline_predictions_validate_on_holdout(holdout):
    oracle = run_eval.load_oracle(holdout)
    preds = run_eval.baseline_predictions(holdout, "snapshot", run_eval.eval_cutoffs(oracle))
    assert run_eval.validate_predictions({"predictions": preds}, holdout) == []
    s = run_eval.summarize("b", [{"predictions": preds}], oracle, run_eval.load_official_scorer(), holdout)
    assert s["scenarios_total"] == 12 and s["normal_scenarios"] == 2


def test_contaminated_baseline_hides_cpu_anomaly(holdout):
    """h06: CPU is already high at 10:00, so it is not 'anomalous' relative to baseline."""
    view = MetricStore.from_pack("h06", holdout).view("2026-11-09T10:25:00")
    status = A.device_status(view, "srv-app1")
    assert status["cpu_pct"].current > 85 and not status["cpu_pct"].anomalous
