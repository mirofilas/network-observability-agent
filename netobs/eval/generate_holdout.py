"""Generate a hold-out test pack (M5) in the same format as the v2 pack.

The 7 original scenarios can't tell the LLM agent apart from the rule baseline (both
score 24/24). The hold-out pack varies the known faults along four axes, chosen up
front as categories rather than tuned per system:

  A. relocation  - known fault types on a different device or link
  B. dynamics    - slower ramps, different durations, more flaps
  C. baseline    - fault already present at 10:00 (contaminated baseline)
  D. distractors - benign transients or an unrelated earlier blip next to the real fault

Every scenario maps to exactly one label of the public output schema, so the official
scorer can be reused. Noise levels are calibrated on scenario 01 of the v2 pack.

Caveat: the same author wrote the rule baseline and this generator, so the hold-out set
is not blind. A set written by someone else is the stronger test.

    python eval/generate_holdout.py            # writes holdout/pack_h1 (seed 2026)
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from netobs.config import PACK_DIR, PROJECT_ROOT

START = datetime(2026, 11, 9, 10, 0)
MINUTES = 60
DEVICES = ("core-r1", "access-sw1", "srv-app1")
SCHEMA = ["timestamp", "device", "latency_ms", "packet_loss_pct", "cpu_pct", "interface_util_pct",
          "interface_errors_per_min", "optical_rx_dbm", "service_available"]
# (mean, sd) per device and metric, from v2 scenario 01
NOISE = {
    "core-r1": {"latency_ms": (8.2, 1.0), "packet_loss_pct": (0.046, 0.03), "cpu_pct": (27.7, 2.7),
                "interface_util_pct": (35.0, 3.9), "optical_rx_dbm": (-14.53, 0.2)},
    "access-sw1": {"latency_ms": (12.0, 1.0), "packet_loss_pct": (0.075, 0.027), "cpu_pct": (32.5, 2.9),
                   "interface_util_pct": (41.9, 3.5), "optical_rx_dbm": (-15.99, 0.2)},
    "srv-app1": {"latency_ms": (15.1, 1.1), "packet_loss_pct": (0.036, 0.028), "cpu_pct": (38.3, 3.1),
                 "interface_util_pct": (25.1, 4.0)},
}
DIGITS = {"latency_ms": 2, "packet_loss_pct": 3, "cpu_pct": 1, "interface_util_pct": 1, "optical_rx_dbm": 2}


def hm(m: int) -> str:
    return (START + timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%S")


def m_(hhmm: str) -> int:
    h, m = map(int, hhmm.split(":"))
    return (h - 10) * 60 + m


class Series:
    """60 minutes x 3 devices of synthetic metrics with helpers to inject faults."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.d: dict[str, dict[str, list]] = {}
        for dev in DEVICES:
            self.d[dev] = {}
            for metric, (mu, sd) in NOISE[dev].items():
                self.d[dev][metric] = [rng.gauss(mu, sd) for _ in range(MINUTES)]
            self.d[dev]["interface_errors_per_min"] = [0] * MINUTES
            self.d[dev]["service_available"] = [1] * MINUTES
            if "optical_rx_dbm" not in NOISE[dev]:
                self.d[dev]["optical_rx_dbm"] = [None] * MINUTES

    def _range(self, a: str, b: str):
        return range(m_(a), m_(b) + 1)

    def add(self, dev, metric, a, b, delta, jitter=0.0):
        for i in self._range(a, b):
            self.d[dev][metric][i] += delta + self.rng.gauss(0, jitter)

    def ramp(self, dev, metric, a, b, d0, d1, jitter=0.0):
        r = list(self._range(a, b))
        for k, i in enumerate(r):
            frac = k / max(1, len(r) - 1)
            self.d[dev][metric][i] += d0 + (d1 - d0) * frac + self.rng.gauss(0, jitter)

    def set(self, dev, metric, a, b, value, jitter=0.0):
        for i in self._range(a, b):
            self.d[dev][metric][i] = value + self.rng.gauss(0, jitter)

    def errors(self, dev, a, b, lo, hi):
        for i in self._range(a, b):
            self.d[dev]["interface_errors_per_min"][i] = self.rng.randint(lo, hi)

    def outage(self, dev, a, b, latency=(85, 99), loss=(14, 18), errors=(18, 23)):
        for i in self._range(a, b):
            self.d[dev]["service_available"][i] = 0
            self.d[dev]["latency_ms"][i] = self.rng.uniform(*latency)
            self.d[dev]["packet_loss_pct"][i] = self.rng.uniform(*loss)
            self.d[dev]["interface_errors_per_min"][i] = self.rng.randint(*errors)

    def rows(self):
        for i in range(MINUTES):
            for dev in DEVICES:
                row = {"timestamp": hm(i), "device": dev}
                for metric in SCHEMA[2:]:
                    v = self.d[dev][metric][i]
                    if v is None:
                        row[metric] = ""
                    elif metric in DIGITS:
                        v = max(v, 0.0) if metric != "optical_rx_dbm" else v
                        if metric in ("cpu_pct", "interface_util_pct"):
                            v = min(v, 100.0)
                        row[metric] = round(v, DIGITS[metric])
                    else:
                        row[metric] = int(v)
                yield row


def expected(problem_type, device=None, link=None, actions=(), evidence=()):
    return {"problem_type": problem_type, "observed_device": device, "suspected_link_id": link,
            "acceptable_actions": list(actions), "evidence_metrics": list(evidence)}


A_LAT = ("inspect_latency_path", "check_link_utilization")
A_LOSS = ("inspect_interface_errors", "check_physical_link")
A_CONG = ("inspect_interface_utilization", "inspect_traffic_sources")
A_SRV = ("inspect_server_cpu", "check_application_service")
A_OPT = ("inspect_optical_module", "inspect_fiber_path")
A_FLAP = ("inspect_interface_stability", "check_port_and_power")


def build_scenarios(rng: random.Random) -> list[dict]:
    S = []

    def scenario(sid, axis, title, window, exp, interpretation, build, early=None):
        s = Series(rng)
        build(s)
        S.append({"scenario_id": sid, "axis": axis, "title": title, "series": s,
                  "event_window": {"start": hm(m_(window[0])), "end": hm(m_(window[1]))},
                  "expected": exp, "interpretation": interpretation, "early_warning": early})

    # h01 D: benign transients only -> normal
    def b01(s):
        s.set("srv-app1", "latency_ms", "10:31", "10:31", 31.0)
        s.add("core-r1", "cpu_pct", "10:44", "10:45", 18.0)
    scenario("h01", "D", "Normální provoz s krátkými jednorázovými výkyvy", ("10:00", "10:59"),
             expected("normal"), "Jediný vzorek latence srv-app1 (10:31) a dvouminutový nárůst CPU core-r1 bez dopadu. Žádný incident.", b01)

    # h02 C: stable but higher operating point -> normal
    def b02(s):
        s.add("core-r1", "latency_ms", "10:00", "10:59", 9.5, 0.6)
        s.add("access-sw1", "cpu_pct", "10:00", "10:59", 12.0)
    scenario("h02", "C", "Normální provoz s vyšší, ale stabilní úrovní metrik", ("10:00", "10:59"),
             expected("normal"), "Latence core-r1 ~18 ms a CPU access-sw1 ~45 % po celou hodinu, stabilně. Žádný incident.", b02)

    # h03 A: packet loss + errors on access-sw1 (relocated from core-r1)
    def b03(s):
        s.ramp("access-sw1", "packet_loss_pct", "10:20", "10:36", 1.5, 6.5, 0.4)
        s.errors("access-sw1", "10:20", "10:36", 6, 24)
        s.ramp("srv-app1", "packet_loss_pct", "10:20", "10:36", 0.8, 2.0, 0.2)
        s.add("access-sw1", "latency_ms", "10:22", "10:30", 6.0, 1.0)
    scenario("h03", "A", "Ztrátovost a chyby rozhraní na přístupovém přepínači", ("10:20", "10:36"),
             expected("packet_loss_with_interface_errors", "access-sw1", None, A_LOSS,
                      ["packet_loss_pct", "interface_errors_per_min"]),
             "Ztrátovost a chyby rozhraní na access-sw1, ztrátovost se propisuje na srv-app1.", b03)

    # h04 A+B: optical degradation seen on access-sw1, slower
    def b04(s):
        s.ramp("access-sw1", "optical_rx_dbm", "10:00", "10:59", 0.0, -8.9, 0.15)
        s.errors("access-sw1", "10:47", "10:59", 2, 12)
        s.ramp("access-sw1", "packet_loss_pct", "10:52", "10:59", 0.4, 2.8, 0.1)
    scenario("h04", "A+B", "Pomalé zhoršování optického příjmu na access-sw1", ("10:00", "10:59"),
             expected("optical_signal_degradation", "access-sw1", "link-core-access", A_OPT, ["optical_rx_dbm"]),
             "Optický RX na access-sw1 (spoj link-core-access, směr z core-r1) klesá ~0,15 dB/min.", b04,
             early={"required": True, "latest_warning_timestamp": hm(m_("10:40")),
                    "evaluation_input_cutoff": hm(m_("10:40")),
                    "first_interface_errors_timestamp": hm(m_("10:47")),
                    "first_significant_packet_loss_timestamp": hm(m_("10:52"))})

    # h05 B+D: slower optical on core-r1 + unrelated server CPU bump
    def b05(s):
        s.ramp("core-r1", "optical_rx_dbm", "10:00", "10:59", 0.0, -7.1, 0.15)
        s.add("srv-app1", "cpu_pct", "10:22", "10:26", 30.0, 2.0)
        s.errors("core-r1", "10:52", "10:59", 2, 10)
        s.ramp("core-r1", "packet_loss_pct", "10:56", "10:59", 0.4, 1.6, 0.1)
    scenario("h05", "B+D", "Pomalé zhoršování optiky na core-r1 a nesouvisející výkyv CPU serveru", ("10:00", "10:59"),
             expected("optical_signal_degradation", "core-r1", "link-core-access", A_OPT, ["optical_rx_dbm"]),
             "Optický RX na core-r1 klesá ~0,12 dB/min; krátký nárůst CPU srv-app1 10:22–10:26 bez dopadu.", b05,
             early={"required": True, "latest_warning_timestamp": hm(m_("10:45")),
                    "evaluation_input_cutoff": hm(m_("10:45")),
                    "first_interface_errors_timestamp": hm(m_("10:52")),
                    "first_significant_packet_loss_timestamp": hm(m_("10:56"))})

    # h06 C: server already overloaded at 10:00, outage later
    def b06(s):
        s.set("srv-app1", "cpu_pct", "10:00", "10:29", 82.0, 2.5)
        s.ramp("srv-app1", "cpu_pct", "10:00", "10:29", 0.0, 12.0)
        s.set("srv-app1", "cpu_pct", "10:30", "10:41", 97.0, 1.0)
        s.add("srv-app1", "latency_ms", "10:00", "10:29", 10.0, 1.5)
        s.add("srv-app1", "latency_ms", "10:30", "10:41", 24.0, 2.0)
        for i in range(m_("10:31"), m_("10:41") + 1):
            s.d["srv-app1"]["service_available"][i] = 0
    scenario("h06", "C", "Server přetížený už od začátku měření, později výpadek služby", ("10:00", "10:41"),
             expected("server_overload_and_service_outage", "srv-app1", None, A_SRV, ["cpu_pct", "service_available"]),
             "CPU srv-app1 je ~82 % už od 10:00, roste k 97 %, služba nedostupná 10:31–10:41. Síť v normálu.", b06)

    # h07 A: congestion on the server NIC link
    def b07(s):
        s.ramp("srv-app1", "interface_util_pct", "10:20", "10:44", 62.0, 70.0, 2.0)
        s.ramp("srv-app1", "latency_ms", "10:23", "10:44", 12.0, 32.0, 2.0)
        s.ramp("srv-app1", "packet_loss_pct", "10:28", "10:44", 0.2, 0.7, 0.05)
    scenario("h07", "A", "Přetížení linky k serveru", ("10:20", "10:44"),
             expected("link_congestion", "srv-app1", "link-access-server", A_CONG,
                      ["interface_util_pct", "latency_ms"]),
             "Utilizace NIC srv-app1 (link-access-server) 87–95 %, následně latence a mírná ztrátovost. CPU v normálu.", b07)

    # h08 A+B: flapping on core-r1, four flaps, downstream follows
    def b08(s):
        for a, b in (("10:08", "10:09"), ("10:21", "10:22"), ("10:33", "10:33"), ("10:47", "10:48")):
            s.outage("core-r1", a, b)
            for dev in ("access-sw1", "srv-app1"):
                for i in s._range(a, b):
                    s.d[dev]["service_available"][i] = 0
                    s.d[dev]["latency_ms"][i] = rng.uniform(90, 99)
                    s.d[dev]["packet_loss_pct"][i] = rng.uniform(15, 19)
    scenario("h08", "A+B", "Opakované krátké výpadky páteřního routeru", ("10:08", "10:48"),
             expected("intermittent_flapping", "core-r1", None, A_FLAP,
                      ["service_available", "packet_loss_pct", "interface_errors_per_min"]),
             "Čtyři krátké výpadky core-r1 s chybami rozhraní; prvky za ním jsou ve stejných minutách nedostupné.", b08)

    # h09 B: gradual latency ramp on access-sw1
    def b09(s):
        s.ramp("access-sw1", "latency_ms", "10:15", "10:45", 4.0, 52.0, 1.5)
        s.ramp("srv-app1", "latency_ms", "10:15", "10:45", 3.0, 42.0, 1.5)
        s.ramp("access-sw1", "packet_loss_pct", "10:25", "10:45", 0.15, 0.4, 0.04)
    scenario("h09", "B", "Postupně rostoucí latence přes access-sw1", ("10:15", "10:45"),
             expected("latency_degradation", "access-sw1", None, A_LAT, ["latency_ms"]),
             "Latence access-sw1 pozvolna roste 10:15–10:45 až k ~64 ms, srv-app1 sekundárně. Utilizace v normálu.", b09)

    # h10 B: congestion on the uplink with a slow utilisation build-up
    def b10(s):
        s.ramp("access-sw1", "interface_util_pct", "10:10", "10:29", 0.0, 32.0, 1.5)
        s.set("access-sw1", "interface_util_pct", "10:30", "10:50", 94.0, 2.5)
        s.ramp("access-sw1", "latency_ms", "10:31", "10:50", 10.0, 38.0, 2.0)
        s.ramp("access-sw1", "packet_loss_pct", "10:35", "10:50", 0.4, 1.4, 0.1)
        s.add("srv-app1", "latency_ms", "10:31", "10:50", 18.0, 3.0)
    scenario("h10", "B", "Přetížení uplinku s pozvolným nárůstem provozu", ("10:10", "10:50"),
             expected("link_congestion", "access-sw1", "link-core-access", A_CONG,
                      ["interface_util_pct", "latency_ms", "packet_loss_pct"]),
             "Utilizace uplinku access-sw1 roste od 10:10, 10:30–10:50 kolem 94 %, latence a ztrátovost následují.", b10)

    # h11 A: latency problem on core-r1, propagated downstream
    def b11(s):
        for dev in DEVICES:
            s.add(dev, "latency_ms", "10:22", "10:38", 35.0, 3.0)
    scenario("h11", "A", "Zvýšená latence na páteřním routeru", ("10:22", "10:38"),
             expected("latency_degradation", "core-r1", None, A_LAT, ["latency_ms"]),
             "Latence +35 ms na core-r1 a stejně na všech prvcích za ním; ztráty, chyby a utilizace v normálu.", b11)

    # h12 D: packet loss + errors on core-r1, preceded by an unrelated CPU blip on access-sw1
    def b12(s):
        s.add("access-sw1", "cpu_pct", "10:05", "10:12", 38.0, 2.0)
        s.ramp("core-r1", "packet_loss_pct", "10:24", "10:40", 2.0, 7.0, 0.4)
        s.errors("core-r1", "10:24", "10:40", 8, 25)
        s.ramp("access-sw1", "packet_loss_pct", "10:24", "10:40", 0.8, 1.8, 0.15)
        s.ramp("srv-app1", "packet_loss_pct", "10:24", "10:40", 0.8, 1.9, 0.15)
    scenario("h12", "D", "Ztrátovost a chyby na routeru po nesouvisejícím výkyvu CPU přepínače", ("10:24", "10:40"),
             expected("packet_loss_with_interface_errors", "core-r1", None, A_LOSS,
                      ["packet_loss_pct", "interface_errors_per_min"]),
             "Ztrátovost a chyby core-r1 10:24–10:40; dřívější krátký nárůst CPU access-sw1 (10:05–10:12) s nimi nesouvisí.", b12)
    return S


def write_pack(out: Path, seed: int) -> None:
    rng = random.Random(seed)
    scenarios = build_scenarios(rng)
    if out.exists():
        shutil.rmtree(out)
    (out / "metrics").mkdir(parents=True)

    import csv
    for s in scenarios:
        with open(out / "metrics" / f"scenario_{s['scenario_id']}.csv", "w", newline="", encoding="utf8") as fh:
            w = csv.DictWriter(fh, fieldnames=SCHEMA)
            w.writeheader()
            w.writerows(s["series"].rows())

    ids = [s["scenario_id"] for s in scenarios]
    shutil.copy(PACK_DIR / "topology.json", out / "topology.json")
    manifest = json.loads((PACK_DIR / "scenario_manifest.json").read_text(encoding="utf8"))
    manifest["description"] = f"Hold-out pack (generated, seed {seed}). Bez diagnóz."
    manifest["scenarios"] = [{"scenario_id": i, "file": f"metrics/scenario_{i}.csv"} for i in ids]
    (out / "scenario_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf8")

    schema = json.loads((PACK_DIR / "agent_output_schema.json").read_text(encoding="utf8"))
    preds = schema["properties"]["predictions"]
    preds["minItems"] = preds["maxItems"] = len(ids)
    preds["items"]["properties"]["scenario_id"]["enum"] = ids
    (out / "agent_output_schema.json").write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf8")

    v2 = json.loads((PACK_DIR / "expected_results.json").read_text(encoding="utf8"))
    oracle = {
        "schema_version": "2.0-holdout",
        "description": f"Hold-out oracle (seed {seed}). Nepředávat agentovi.",
        "problem_type_enum": v2["problem_type_enum"],
        "action_enum": v2["action_enum"],
        "scenarios": [],
    }
    for s in scenarios:
        entry = {"scenario_id": s["scenario_id"], "file": f"metrics/scenario_{s['scenario_id']}.csv",
                 "title": s["title"], "axis": s["axis"], "event_window": s["event_window"],
                 "expected": s["expected"], "interpretation": s["interpretation"]}
        if s["early_warning"]:
            entry["early_warning"] = s["early_warning"]
        oracle["scenarios"].append(entry)
    (out / "expected_results.json").write_text(json.dumps(oracle, ensure_ascii=False, indent=2), encoding="utf8")

    (out / "README.md").write_text(
        f"# Hold-out pack (seed {seed})\n\n"
        "Generated by `netobs/eval/generate_holdout.py`. Same format as `network_observability_test_pack_v2`.\n"
        "Give the agent only `scenario_manifest.json`, `topology.json` and `metrics/`; "
        "`expected_results.json` is the oracle.\n\n"
        "| ID | Axis | Scenario |\n|---|---|---|\n"
        + "".join(f"| {s['scenario_id']} | {s['axis']} | {s['title']} |\n" for s in scenarios)
        + "\nAxes: A = fault relocated to another device/link, B = different dynamics, "
          "C = fault present from 10:00 (contaminated baseline), D = distractors / benign transients.\n",
        encoding="utf8")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--out", type=Path, default=PROJECT_ROOT / "holdout" / "pack_h1")
    a = p.parse_args()
    write_pack(a.out, a.seed)
    print(f"Hold-out pack written to {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
