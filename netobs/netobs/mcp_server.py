"""MCP stdio server exposing the Toolbox for one scenario at a fixed "now".

Started by Claude Code from the runner's generated --mcp-config:
    python -m netobs.mcp_server --scenario 06 --now 2026-11-09T10:35:00

The cutoff is applied here, in our process, before the agent sees anything.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from .config import PACK_DIR
from .store import MetricStore
from .tools import TOOL_DESCRIPTIONS, TOOL_NAMES, Toolbox
from .topology import Topology

SERVER_NAME = "netobs"


def build_server(toolbox: Toolbox) -> MCPServer:
    server = MCPServer(
        name=SERVER_NAME,
        instructions="Nástroje pro diagnostiku síťových metrik. Data končí aktuálním časem monitoringu.",
    )
    for name in TOOL_NAMES:
        server.add_tool(getattr(toolbox, name), name=name, description=TOOL_DESCRIPTIONS[name])
    return server


def build_toolbox(scenario_id: str, now: str | None, pack_dir: Path = PACK_DIR) -> Toolbox:
    store = MetricStore.from_pack(scenario_id, pack_dir)
    return Toolbox(store.view(now), Topology.from_pack(pack_dir))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--scenario", required=True)
    p.add_argument("--now", default=None, help="cutoff timestamp; default = end of data")
    p.add_argument("--pack-dir", type=Path, default=PACK_DIR)
    a = p.parse_args()
    build_server(build_toolbox(a.scenario, a.now, a.pack_dir)).run("stdio")


if __name__ == "__main__":
    main()
