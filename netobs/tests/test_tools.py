import asyncio
import json
import re

import pytest

from netobs.mcp_server import build_server
from netobs.tools import TOOL_NAMES, Toolbox
from tests.conftest import EARLY_WARNING_CUTOFF, SCENARIOS


@pytest.fixture
def toolbox(stores, topology):
    def make(sid, now=None):
        return Toolbox(stores[sid].view(now), topology)
    return make


ALL_CALLS = [
    ("get_overview", {}),
    ("get_current_metrics", {"device": "core-r1"}),
    ("get_metric_history", {"device": "core-r1", "metric": "optical_rx_dbm"}),
    ("get_trend", {"device": "core-r1", "metric": "optical_rx_dbm", "threshold": -25.0}),
    ("get_events", {"device": "access-sw1"}),
    ("get_topology", {}),
    ("get_topology", {"device": "srv-app1"}),
    ("compare_onset", {}),
    ("compare_onset", {"metric": "latency_ms"}),
]


@pytest.mark.parametrize("sid", SCENARIOS)
def test_every_tool_returns_json(toolbox, sid):
    tb = toolbox(sid)
    for name, args in ALL_CALLS:
        json.dumps(tb.call(name, args))


def test_no_tool_output_mentions_time_after_cutoff(toolbox):
    tb = toolbox("06", EARLY_WARNING_CUTOFF)
    for name, args in ALL_CALLS:
        text = json.dumps(tb.call(name, args))
        times = re.findall(r'"(\d{2}:\d{2})"', text)
        assert all(t <= "10:35" for t in times), (name, times)


def test_overview_s01_is_quiet(toolbox):
    ov = toolbox("01").get_overview()
    assert all(d["anomalous_now"] == [] and d["events_so_far"] == 0 for d in ov["devices"])
    assert ov["degrading_trends"] == []


def test_overview_s06_prefix_shows_optical_trend(toolbox):
    ov = toolbox("06", EARLY_WARNING_CUTOFF).get_overview()
    assert ov["now"] == "10:35"
    assert [(t["device"], t["metric"]) for t in ov["degrading_trends"]] == [("core-r1", "optical_rx_dbm")]


def test_invalid_arguments_return_error_not_exception(toolbox):
    tb = toolbox("01")
    assert "error" in tb.get_events("router-x")
    assert "error" in tb.get_trend("core-r1", "bogus")
    assert "error" in tb.get_trend("srv-app1", "optical_rx_dbm")  # server has no optics
    assert "error" in tb.call("rm_rf", {})


def test_mcp_server_exposes_all_tools(toolbox):
    server = build_server(toolbox("06", EARLY_WARNING_CUTOFF))

    async def go():
        names = [t.name for t in await server.list_tools()]
        res = await server.call_tool("get_trend", {"device": "core-r1", "metric": "optical_rx_dbm"})
        return names, json.loads(res.content[0].text)

    names, trend = asyncio.run(go())
    assert names == list(TOOL_NAMES)
    assert trend["significant"] and trend["to"] == "10:35"
