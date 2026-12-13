"""Project-wide paths and settings."""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# The v2 test pack is read in place and never modified.
PACK_DIR = Path(
    os.environ.get(
        "NETOBS_PACK_DIR",
        PROJECT_ROOT.parent / "network_observability_test_pack_v2",
    )
)
