from datetime import datetime

import pytest

from netobs.config import PACK_DIR
from netobs.store import MetricStore
from netobs.topology import Topology

SCENARIOS = ("01", "02", "03", "04", "05", "06", "07")
EARLY_WARNING_CUTOFF = "2026-11-09T10:35:00"


def ts(hhmm: str) -> datetime:
    return datetime.fromisoformat(f"2026-11-09T{hhmm}:00")


@pytest.fixture(scope="session")
def pack_dir():
    if not (PACK_DIR / "scenario_manifest.json").exists():
        pytest.skip(f"test pack not found at {PACK_DIR} (set NETOBS_PACK_DIR)")
    return PACK_DIR


@pytest.fixture(scope="session")
def topology(pack_dir):
    return Topology.from_pack(pack_dir)


@pytest.fixture(scope="session")
def stores(pack_dir):
    return {sid: MetricStore.from_pack(sid, pack_dir) for sid in SCENARIOS}
