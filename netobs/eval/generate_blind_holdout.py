"""Generate an independent blind hold-out test pack (`pack_blind`, 12 scenarios).

Written independently of `rules_baseline.py` and `generate_holdout.py`, using only
the public v2 test pack format (`topology.json`, `agent_output_schema.json`,
`scenario_manifest.json`, and v2 normal operating ranges).

Usage:
    python eval/generate_blind_holdout.py
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from netobs.config import PACK_DIR, PROJECT_ROOT

START = datetime(2026, 11, 9, 10, 0)
MINUTES = 60
DEVICES = ("core-r1", "access-sw1", "srv-app1")
COLUMNS = [
    "timestamp",
    "device",
    "latency_ms",
    "packet_loss_pct",
    "cpu_pct",
    "interface_util_pct",
    "interface_errors_per_min",
    "optical_rx_dbm",
    "service_available",
]

# Normal operating distributions calibrated to the public v2 scenario_01 ranges.
BASE_NORMAL = {
    "core-r1": {
        "latency_ms": (8.2, 0.9),
        "packet_loss_pct": (0.045, 0.025),
        "cpu_pct": (27.5, 2.5),
        "interface_util_pct": (35.0, 3.5),
        "optical_rx_dbm": (-14.5, 0.18),
    },
    "access-sw1": {
        "latency_ms": (12.0, 0.95),
        "packet_loss_pct": (0.070, 0.025),
        "cpu_pct": (32.5, 2.7),
        "interface_util_pct": (41.5, 3.2),
        "optical_rx_dbm": (-16.0, 0.18),
    },
    "srv-app1": {
        "latency_ms": (15.0, 1.0),
        "packet_loss_pct": (0.035, 0.022),
        "cpu_pct": (38.0, 2.8),
        "interface_util_pct": (25.0, 3.5),
    },
}

DECIMALS = {
    "latency_ms": 2,
    "packet_loss_pct": 3,
    "cpu_pct": 1,
    "interface_util_pct": 1,
    "optical_rx_dbm": 2,
}

ACTIONS = {
    "normal": [],
    "latency_degradation": ["inspect_latency_path", "check_link_utilization"],
    "packet_loss_with_interface_errors": ["inspect_interface_errors", "check_physical_link"],
    "link_congestion": ["inspect_interface_utilization", "inspect_traffic_sources"],
    "server_overload_and_service_outage": ["inspect_server_cpu", "check_application_service"],
    "optical_signal_degradation": ["inspect_optical_module", "inspect_fiber_path"],
    "intermittent_flapping": ["inspect_interface_stability", "check_port_and_power"],
}


def fmt_ts(minute_idx: int) -> str:
    return (START + timedelta(minutes=minute_idx)).strftime("%Y-%m-%dT%H:%M:%S")


def idx(hhmm: str) -> int:
    h, m = map(int, hhmm.split(":"))
    return (h - 10) * 60 + m


class TelemetryBuilder:
    """60-minute synthetic telemetry series for the 3-device topology."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.data: dict[str, dict[str, list]] = {}
        for dev in DEVICES:
            self.data[dev] = {}
            for metric, (mu, sigma) in BASE_NORMAL[dev].items():
                self.data[dev][metric] = [rng.gauss(mu, sigma) for _ in range(MINUTES)]
            self.data[dev]["interface_errors_per_min"] = [0] * MINUTES
            self.data[dev]["service_available"] = [1] * MINUTES
            if "optical_rx_dbm" not in BASE_NORMAL[dev]:
                self.data[dev]["optical_rx_dbm"] = [None] * MINUTES

    def _span(self, start_hm: str, end_hm: str) -> list[int]:
        return list(range(idx(start_hm), idx(end_hm) + 1))

    def add(self, dev: str, metric: str, a: str, b: str, delta: float, jitter: float = 0.0) -> None:
        for i in self._span(a, b):
            self.data[dev][metric][i] += delta + self.rng.gauss(0.0, jitter)

    def ramp(
        self, dev: str, metric: str, a: str, b: str, start_delta: float, end_delta: float, jitter: float = 0.0
    ) -> None:
        span = self._span(a, b)
        denom = max(1, len(span) - 1)
        for k, i in enumerate(span):
            frac = k / denom
            self.data[dev][metric][i] += start_delta + (end_delta - start_delta) * frac + self.rng.gauss(0.0, jitter)

    def set_level(self, dev: str, metric: str, a: str, b: str, value: float, jitter: float = 0.0) -> None:
        for i in self._span(a, b):
            self.data[dev][metric][i] = value + self.rng.gauss(0.0, jitter)

    def set_errors(self, dev: str, a: str, b: str, lo: int, hi: int) -> None:
        for i in self._span(a, b):
            self.data[dev]["interface_errors_per_min"][i] = self.rng.randint(lo, hi)

    def set_outage(self, dev: str, a: str, b: str, with_errors: bool = False) -> None:
        for i in self._span(a, b):
            self.data[dev]["service_available"][i] = 0
            self.data[dev]["latency_ms"][i] = self.rng.uniform(86.0, 98.5)
            self.data[dev]["packet_loss_pct"][i] = self.rng.uniform(14.5, 19.5)
            if with_errors:
                self.data[dev]["interface_errors_per_min"][i] = self.rng.randint(16, 24)

    def to_rows(self) -> list[dict]:
        rows = []
        for i in range(MINUTES):
            ts = fmt_ts(i)
            for dev in DEVICES:
                row = {"timestamp": ts, "device": dev}
                for col in COLUMNS[2:]:
                    v = self.data[dev][col][i]
                    if v is None:
                        row[col] = ""
                    elif col in DECIMALS:
                        if col != "optical_rx_dbm":
                            v = max(0.0, v)
                        if col in ("cpu_pct", "interface_util_pct"):
                            v = min(100.0, v)
                        row[col] = round(v, DECIMALS[col])
                    else:
                        row[col] = int(v)
                rows.append(row)
        return rows


def build_blind_scenarios(rng: random.Random) -> list[dict]:
    scenarios: list[dict] = []

    def register(
        sid: str,
        title: str,
        window: tuple[str, str],
        problem_type: str,
        device: str | None,
        link: str | None,
        evidence: list[str],
        interpretation: str,
        builder_fn,
        early_warning: dict | None = None,
    ) -> None:
        tb = TelemetryBuilder(rng)
        builder_fn(tb)
        scenarios.append({
            "scenario_id": sid,
            "title": title,
            "builder": tb,
            "event_window": {"start": fmt_ts(idx(window[0])), "end": fmt_ts(idx(window[1]))},
            "expected": {
                "problem_type": problem_type,
                "observed_device": device,
                "suspected_link_id": link,
                "acceptable_actions": list(ACTIONS[problem_type]),
                "evidence_metrics": list(evidence),
            },
            "interpretation": interpretation,
            "early_warning": early_warning,
        })

    # b01: normal — scheduled short backup burst with zero degradation
    def s_b01(tb: TelemetryBuilder) -> None:
        tb.add("srv-app1", "interface_util_pct", "10:18", "10:21", 26.0, 1.5)
        tb.add("srv-app1", "cpu_pct", "10:18", "10:20", 12.0, 1.2)
        tb.add("access-sw1", "interface_util_pct", "10:18", "10:21", 13.0, 1.2)

    register(
        "b01",
        "Normální provoz s krátkou plánovanou zálohou",
        ("10:00", "10:59"),
        "normal",
        None,
        None,
        [],
        "Krátké 4minutové zvýšení přenosu a CPU při záloze (10:18–10:21) v běžných mezích bez dopadu na latenci, ztrátovost či dostupnost.",
        s_b01,
    )

    # b02: normal — isolated single-minute telemetry glitches
    def s_b02(tb: TelemetryBuilder) -> None:
        tb.set_level("core-r1", "latency_ms", "10:14", "10:14", 24.5)
        tb.set_errors("core-r1", "10:33", "10:33", 1, 1)
        tb.set_level("access-sw1", "latency_ms", "10:42", "10:42", 28.0)

    register(
        "b02",
        "Normální provoz s izolovanými minutovými výkyvy",
        ("10:00", "10:59"),
        "normal",
        None,
        None,
        [],
        "Jednotlivé jednominutové výkyvy latence (core-r1 v 10:14, access-sw1 v 10:42) a jedna izolovaná chyba rozhraní bez ztrátovosti či dopadu. Žádný incident.",
        s_b02,
    )

    # b03: latency_degradation on core-r1 propagating downstream
    def s_b03(tb: TelemetryBuilder) -> None:
        tb.add("core-r1", "latency_ms", "10:16", "10:42", 32.0, 2.5)
        tb.add("access-sw1", "latency_ms", "10:16", "10:42", 32.0, 2.5)
        tb.add("srv-app1", "latency_ms", "10:16", "10:42", 33.0, 2.5)

    register(
        "b03",
        "Zvýšená latence na páteřním routeru s propagací za router",
        ("10:16", "10:42"),
        "latency_degradation",
        "core-r1",
        None,
        ["latency_ms"],
        "Latence na core-r1 roste o ~32 ms (10:16–10:42) a propisuje se stejně na access-sw1 i srv-app1. Utilizace, chyby a ztrátovost jsou v normálu.",
        s_b03,
    )

    # b04: late-onset latency_degradation on access-sw1 after earlier harmless server CPU bump
    def s_b04(tb: TelemetryBuilder) -> None:
        tb.add("srv-app1", "cpu_pct", "10:06", "10:09", 22.0, 1.5)
        tb.ramp("access-sw1", "latency_ms", "10:34", "10:54", 34.0, 48.0, 2.0)
        tb.ramp("srv-app1", "latency_ms", "10:34", "10:54", 33.0, 46.0, 2.0)

    register(
        "b04",
        "Pozdní nárůst latence na přepínači po dřívějším výkyvu CPU serveru",
        ("10:34", "10:54"),
        "latency_degradation",
        "access-sw1",
        None,
        ["latency_ms"],
        "Latence na access-sw1 a sekundárně na srv-app1 roste 10:34–10:54 k ~60 ms při normální utilizaci a nulových chybách. Dřívější krátký nárůst CPU srv-app1 (10:06–10:09) s tím nesouvisí.",
        s_b04,
    )

    # b05: packet_loss_with_interface_errors on access-sw1
    def s_b05(tb: TelemetryBuilder) -> None:
        tb.set_errors("access-sw1", "10:26", "10:48", 10, 28)
        tb.ramp("access-sw1", "packet_loss_pct", "10:26", "10:48", 2.2, 6.0, 0.35)
        tb.add("access-sw1", "latency_ms", "10:26", "10:48", 6.0, 1.0)
        tb.ramp("srv-app1", "packet_loss_pct", "10:26", "10:48", 1.4, 3.8, 0.25)
        tb.add("srv-app1", "latency_ms", "10:26", "10:48", 6.0, 1.0)

    register(
        "b05",
        "Ztrátovost paketů a chyby rozhraní na přístupovém přepínači",
        ("10:26", "10:48"),
        "packet_loss_with_interface_errors",
        "access-sw1",
        None,
        ["packet_loss_pct", "interface_errors_per_min"],
        "Trvalé chyby rozhraní (10–28/min) a ztrátovost (2–6 %) na access-sw1 v čase 10:26–10:48, ztrátovost se přenáší na srv-app1; core-r1 v normálu.",
        s_b05,
    )

    # b06: two-burst packet_loss_with_interface_errors on core-r1 (service_available remains 1)
    def s_b06(tb: TelemetryBuilder) -> None:
        for a, b in (("10:12", "10:22"), ("10:35", "10:47")):
            tb.set_errors("core-r1", a, b, 12, 30)
            tb.ramp("core-r1", "packet_loss_pct", a, b, 2.8, 6.8, 0.4)
            tb.ramp("access-sw1", "packet_loss_pct", a, b, 1.3, 3.4, 0.2)
            tb.ramp("srv-app1", "packet_loss_pct", a, b, 1.2, 3.5, 0.2)

    register(
        "b06",
        "Dvě vlny chyb rozhraní a ztrátovosti na páteřním routeru",
        ("10:12", "10:47"),
        "packet_loss_with_interface_errors",
        "core-r1",
        None,
        ["packet_loss_pct", "interface_errors_per_min"],
        "Dvě vlny chyb rozhraní (12–30/min) a ztrátovosti (3–7 %) na core-r1 (10:12–10:22 a 10:35–10:47) s dopadem na prvky za routerem, bez výpadků dostupnosti služby.",
        s_b06,
    )

    # b07: link_congestion on srv-app1 (link-access-server)
    def s_b07(tb: TelemetryBuilder) -> None:
        tb.set_level("srv-app1", "interface_util_pct", "10:15", "10:38", 94.0, 2.0)
        tb.ramp("srv-app1", "latency_ms", "10:17", "10:38", 24.0, 40.0, 2.0)
        tb.ramp("srv-app1", "packet_loss_pct", "10:19", "10:38", 0.4, 1.4, 0.08)
        tb.add("srv-app1", "cpu_pct", "10:15", "10:38", 6.0, 1.0)

    register(
        "b07",
        "Přetížení síťového rozhraní serveru (link-access-server)",
        ("10:15", "10:38"),
        "link_congestion",
        "srv-app1",
        "link-access-server",
        ["interface_util_pct", "latency_ms", "packet_loss_pct"],
        "Utilizace NIC srv-app1 (spoj link-access-server) dosahuje 91–97 % (10:15–10:38) s následným růstem latence a mírnou ztrátovostí; CPU serveru i síťové prvky zůstávají v normálu.",
        s_b07,
    )

    # b08: link_congestion on access-sw1 (link-core-access) after unrelated core-r1 CPU spike
    def s_b08(tb: TelemetryBuilder) -> None:
        tb.add("core-r1", "cpu_pct", "10:11", "10:13", 24.0, 1.5)
        tb.ramp("access-sw1", "interface_util_pct", "10:22", "10:28", 12.0, 50.0, 1.5)
        tb.set_level("access-sw1", "interface_util_pct", "10:29", "10:52", 93.0, 2.2)
        tb.ramp("access-sw1", "latency_ms", "10:25", "10:52", 18.0, 36.0, 2.0)
        tb.ramp("access-sw1", "packet_loss_pct", "10:28", "10:52", 0.4, 1.3, 0.08)
        tb.ramp("srv-app1", "latency_ms", "10:25", "10:52", 16.0, 32.0, 2.0)

    register(
        "b08",
        "Přetížení uplinku po nesouvisejícím krátkém výkyvu CPU routeru",
        ("10:22", "10:52"),
        "link_congestion",
        "access-sw1",
        "link-core-access",
        ["interface_util_pct", "latency_ms", "packet_loss_pct"],
        "Utilizace uplinku access-sw1 (link-core-access) narůstá od 10:22 k 93 % s následnou latencí a ztrátovostí. Dřívější krátký výkyv CPU core-r1 (10:11–10:13) bez dopadu nesouvisí.",
        s_b08,
    )

    # b09: server_overload_and_service_outage on srv-app1
    def s_b09(tb: TelemetryBuilder) -> None:
        tb.ramp("srv-app1", "cpu_pct", "10:14", "10:36", 5.0, 58.0, 1.8)
        tb.set_level("srv-app1", "cpu_pct", "10:37", "10:49", 97.5, 1.0)
        tb.ramp("srv-app1", "latency_ms", "10:22", "10:49", 10.0, 35.0, 2.0)
        for i in tb._span("10:37", "10:49"):
            tb.data["srv-app1"]["service_available"][i] = 0

    register(
        "b09",
        "Postupný nárůst CPU serveru a následný výpadek aplikační služby",
        ("10:14", "10:49"),
        "server_overload_and_service_outage",
        "srv-app1",
        None,
        ["cpu_pct", "service_available"],
        "CPU srv-app1 postupně roste od 10:14 až na ~98 % a mezi 10:37–10:49 je aplikační služba nedostupná; oba síťové prvky zůstávají v normě.",
        s_b09,
    )

    # b10: optical_signal_degradation on access-sw1 (link-core-access), early warning required
    def s_b10(tb: TelemetryBuilder) -> None:
        tb.ramp("access-sw1", "optical_rx_dbm", "10:00", "10:59", 0.0, -8.8, 0.14)
        tb.set_errors("access-sw1", "10:46", "10:59", 2, 12)
        tb.ramp("access-sw1", "packet_loss_pct", "10:51", "10:59", 0.45, 2.6, 0.1)

    register(
        "b10",
        "Pozvolná degradace optického příjmu na access-sw1 (včasné varování)",
        ("10:00", "10:59"),
        "optical_signal_degradation",
        "access-sw1",
        "link-core-access",
        ["optical_rx_dbm"],
        "Optický příjem na access-sw1 (spoj link-core-access, směr od core-r1) klesá ~0,15 dB/min od 10:00; chyby rozhraní přicházejí až v 10:46 a ztrátovost v 10:51.",
        s_b10,
        early_warning={
            "required": True,
            "latest_warning_timestamp": fmt_ts(idx("10:38")),
            "evaluation_input_cutoff": fmt_ts(idx("10:38")),
            "first_interface_errors_timestamp": fmt_ts(idx("10:46")),
            "first_significant_packet_loss_timestamp": fmt_ts(idx("10:51")),
        },
    )

    # b11: optical_signal_degradation on core-r1 (link-core-access) + harmless server util bump
    def s_b11(tb: TelemetryBuilder) -> None:
        tb.ramp("core-r1", "optical_rx_dbm", "10:00", "10:59", 0.0, -8.2, 0.14)
        tb.add("srv-app1", "interface_util_pct", "10:18", "10:21", 18.0, 1.5)
        tb.set_errors("core-r1", "10:49", "10:59", 2, 10)
        tb.ramp("core-r1", "packet_loss_pct", "10:54", "10:59", 0.45, 1.9, 0.1)

    register(
        "b11",
        "Pozvolná degradace optického příjmu na core-r1 s běžným provozním výkyvem na serveru",
        ("10:00", "10:59"),
        "optical_signal_degradation",
        "core-r1",
        "link-core-access",
        ["optical_rx_dbm"],
        "Optický příjem na core-r1 (spoj link-core-access, směr od access-sw1) klesá ~0,14 dB/min; chyby začínají v 10:49 a ztrátovost v 10:54. Krátký nárůst přenosu na srv-app1 (10:18–10:21) je neškodný.",
        s_b11,
        early_warning={
            "required": True,
            "latest_warning_timestamp": fmt_ts(idx("10:40")),
            "evaluation_input_cutoff": fmt_ts(idx("10:40")),
            "first_interface_errors_timestamp": fmt_ts(idx("10:49")),
            "first_significant_packet_loss_timestamp": fmt_ts(idx("10:54")),
        },
    )

    # b12: intermittent_flapping on core-r1 cascading downstream
    def s_b12(tb: TelemetryBuilder) -> None:
        for a, b in (("10:11", "10:12"), ("10:29", "10:30"), ("10:45", "10:47")):
            tb.set_outage("core-r1", a, b, with_errors=True)
            tb.set_outage("access-sw1", a, b, with_errors=False)
            tb.set_outage("srv-app1", a, b, with_errors=False)

    register(
        "b12",
        "Opakované krátké výpadky páteřního routeru (flapping)",
        ("10:11", "10:47"),
        "intermittent_flapping",
        "core-r1",
        None,
        ["service_available", "packet_loss_pct", "interface_errors_per_min"],
        "Tři krátké výpadky core-r1 (10:11–10:12, 10:29–10:30, 10:45–10:47) s lokálními chybami rozhraní; access-sw1 a srv-app1 jsou v téže době nedostupné jako následek.",
        s_b12,
    )

    return scenarios


def write_pack(out_dir: Path, seed: int) -> None:
    rng = random.Random(seed)
    scenarios = build_blind_scenarios(rng)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "metrics").mkdir(parents=True)

    for s in scenarios:
        csv_path = out_dir / "metrics" / f"scenario_{s['scenario_id']}.csv"
        with open(csv_path, "w", newline="", encoding="utf8") as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(s["builder"].to_rows())

    ids = [s["scenario_id"] for s in scenarios]
    shutil.copy(PACK_DIR / "topology.json", out_dir / "topology.json")

    manifest = json.loads((PACK_DIR / "scenario_manifest.json").read_text(encoding="utf8"))
    manifest["description"] = f"Blind hold-out pack (seed {seed}). Bez diagnóz."
    manifest["scenarios"] = [{"scenario_id": i, "file": f"metrics/scenario_{i}.csv"} for i in ids]
    (out_dir / "scenario_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf8")

    schema = json.loads((PACK_DIR / "agent_output_schema.json").read_text(encoding="utf8"))
    preds = schema["properties"]["predictions"]
    preds["minItems"] = preds["maxItems"] = len(ids)
    preds["items"]["properties"]["scenario_id"]["enum"] = ids
    (out_dir / "agent_output_schema.json").write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf8")

    v2_oracle = json.loads((PACK_DIR / "expected_results.json").read_text(encoding="utf8"))
    oracle = {
        "schema_version": "2.0-blind-holdout",
        "description": f"Blind hold-out oracle (seed {seed}). Nepředávat agentovi.",
        "problem_type_enum": v2_oracle["problem_type_enum"],
        "action_enum": v2_oracle["action_enum"],
        "scenarios": [],
    }
    for s in scenarios:
        entry = {
            "scenario_id": s["scenario_id"],
            "file": f"metrics/scenario_{s['scenario_id']}.csv",
            "title": s["title"],
            "event_window": s["event_window"],
            "expected": s["expected"],
            "interpretation": s["interpretation"],
        }
        if s["early_warning"]:
            entry["early_warning"] = s["early_warning"]
        oracle["scenarios"].append(entry)
    (out_dir / "expected_results.json").write_text(json.dumps(oracle, ensure_ascii=False, indent=2), encoding="utf8")

    lines = [
        f"# Blind hold-out pack (`pack_blind`, seed {seed})",
        "",
        "Prepared by Boris Smolinský via `netobs/eval/generate_blind_holdout.py` in the exact format of `network_observability_test_pack_v2`.",
        "Give the agent only `scenario_manifest.json`, `topology.json` and `metrics/`; `expected_results.json` is the oracle.",
        "",
        "| ID | Problem type | Device | Link | Scenario |",
        "|---|---|---|---|---|",
    ]
    for s in scenarios:
        e = s["expected"]
        lines.append(
            f"| {s['scenario_id']} | `{e['problem_type']}` | {e['observed_device'] or '–'} | "
            f"{e['suspected_link_id'] or '–'} | {s['title']} |"
        )
    lines.append("")
    (out_dir / "README.md").write_text("\n".join(lines), encoding="utf8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=20261125)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "holdout" / "pack_blind")
    args = parser.parse_args()
    write_pack(args.out, args.seed)
    print(f"Blind hold-out pack written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
