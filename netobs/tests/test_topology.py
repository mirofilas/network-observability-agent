import json


def test_devices_and_depth(topology):
    assert topology.devices == {
        "core-r1": "core_router",
        "access-sw1": "access_switch",
        "srv-app1": "application_server",
    }
    assert [topology.depth(d) for d in ("core-r1", "access-sw1", "srv-app1")] == [0, 1, 2]


def test_paths(topology):
    assert topology.upstream_path("srv-app1") == ["access-sw1", "core-r1"]
    assert topology.upstream_path("core-r1") == []
    assert topology.downstream("core-r1") == ["access-sw1", "srv-app1"]
    assert topology.downstream("srv-app1") == []
    assert set(topology.neighbors("access-sw1")) == {
        ("core-r1", "link-core-access"),
        ("srv-app1", "link-access-server"),
    }


def test_metric_to_link_mapping(topology):
    assert topology.link_for_metric("core-r1", "optical_rx_dbm") == "link-core-access"
    assert topology.link_for_metric("access-sw1", "optical_rx_dbm") == "link-core-access"
    assert topology.link_for_metric("access-sw1", "interface_util_pct") == "link-core-access"
    assert topology.link_for_metric("srv-app1", "interface_util_pct") == "link-access-server"
    # Known gap in the pack: core-r1 interface metrics are not bound to any link.
    assert topology.link_for_metric("core-r1", "interface_util_pct") is None
    assert topology.link_for_metric("core-r1", "interface_errors_per_min") is None


def test_describe_is_json_serialisable(topology):
    for d in topology.devices:
        json.dumps(topology.describe(d))
    desc = topology.describe("core-r1")
    assert desc["links"] == [
        {"link_id": "link-core-access", "peer": "access-sw1", "medium": "fiber", "direction": "downstream"}
    ]
