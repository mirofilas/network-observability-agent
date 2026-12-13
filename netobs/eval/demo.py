"""Static HTML demo of an agent run (M5): metrics, watchdog wakes, diagnoses, tool calls.

Self-contained (inline SVG + a few lines of vanilla JS), standard library only.
Lives on the eval side because it shows the oracle next to the agent's answer.

    python eval/demo.py runs/eval_replay_X/rep1 --out results/demo_v2_replay.html
    python eval/demo.py runs/eval_replay_pack_h1_X/rep1 --pack-dir holdout/pack_h1 --out results/demo_holdout.html
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

from netobs.config import PACK_DIR, PROJECT_ROOT
from netobs.metrics import METRICS
from netobs.store import MetricStore

DEVICES = ("core-r1", "access-sw1", "srv-app1")
CHART_METRICS = ("latency_ms", "packet_loss_pct", "interface_errors_per_min", "interface_util_pct",
                 "cpu_pct", "optical_rx_dbm", "service_available")
METRIC_LABEL = {
    "latency_ms": "Latence (ms)", "packet_loss_pct": "Ztrátovost (%)", "interface_errors_per_min": "Chyby rozhraní (/min)",
    "interface_util_pct": "Vytížení rozhraní (%)", "cpu_pct": "CPU (%)", "optical_rx_dbm": "Optický příjem (dBm)",
    "service_available": "Dostupnost (1/0)",
}
STATUS = {"ok": ("good", "✓", "v pořádku"), "warning": ("warning", "▲", "varování"), "incident": ("critical", "●", "incident")}
W, H, PL, PR, PT, PB = 300, 120, 40, 8, 8, 20  # chart box and paddings


def esc(s) -> str:
    return html.escape(str(s), quote=True)


# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------
def nice_range(lo: float, hi: float, metric: str) -> tuple[float, float]:
    if metric == "service_available":
        return -0.1, 1.1
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    pad = (hi - lo) * 0.08
    lo2 = lo - pad if metric == "optical_rx_dbm" or lo - pad > 0 else 0.0
    return lo2, hi + pad


def chart_svg(store: MetricStore, metric: str, window: tuple[int, int], wakes: list[int], cutoff: int) -> str:
    view = store.view()
    series = {d: [v for _, v in view.series(d, metric)] for d in DEVICES if view.has_metric(d, metric)}
    allv = [v for vs in series.values() for v in vs]
    lo, hi = nice_range(min(allv), max(allv), metric)
    pw, ph = W - PL - PR, H - PT - PB
    x = lambda i: PL + pw * i / 59
    y = lambda v: PT + ph * (1 - (v - lo) / (hi - lo))
    out = [f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(METRIC_LABEL[metric])}" '
           f'data-metric="{metric}" data-vals="{esc(json.dumps(series))}" data-pl="{PL}" data-pw="{pw}">']
    # oracle event window (shaded), unseen future (hatched wash)
    if window:
        out.append(f'<rect class="window" x="{x(window[0]):.1f}" y="{PT}" width="{max(2, x(window[1]) - x(window[0])):.1f}" height="{ph}"/>')
    if cutoff < 59:
        out.append(f'<rect class="future" x="{x(cutoff):.1f}" y="{PT}" width="{x(59) - x(cutoff):.1f}" height="{ph}"/>')
    # gridlines + y ticks
    ticks = [0.0, 1.0] if metric == "service_available" else [lo + (hi - lo) * k / 2 for k in range(3)]
    for v in ticks:
        out.append(f'<line class="grid" x1="{PL}" x2="{W - PR}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>')
        label = f"{v:.0f}" if abs(hi - lo) > 6 or metric == "service_available" else f"{v:.1f}"
        out.append(f'<text class="tick" x="{PL - 4}" y="{y(v) + 3:.1f}" text-anchor="end">{label}</text>')
    for i, t in ((0, "10:00"), (15, "10:15"), (30, "10:30"), (45, "10:45")):
        out.append(f'<text class="tick" x="{x(i):.1f}" y="{H - 5}" text-anchor="middle">{t}</text>')
    # wake markers
    for i in wakes:
        out.append(f'<line class="wake" x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{PT}" y2="{PT + ph}"/>')
    # series lines
    for k, (d, vs) in enumerate(series.items(), 1):
        pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(vs))
        shape = "polyline" if metric != "service_available" else "polyline"
        out.append(f'<{shape} class="line s{k}" points="{pts}"/>')
    out.append(f'<line class="cross" x1="0" x2="0" y1="{PT}" y2="{PT + ph}" visibility="hidden"/>')
    out.append("</svg>")
    return "".join(out)


# --------------------------------------------------------------------------
# Trace parsing
# --------------------------------------------------------------------------
def tool_calls(trace: Path) -> list[dict]:
    if not trace.exists():
        return []
    calls, by_id = [], {}
    for line in trace.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        m = json.loads(line)
        if m.get("type") == "assistant":
            for b in m["message"]["content"]:
                if b.get("type") == "tool_use" and b["name"].startswith("mcp__"):
                    c = {"name": b["name"].split("__")[-1], "input": b.get("input", {}), "result": ""}
                    by_id[b["id"]] = c
                    calls.append(c)
        elif m.get("type") == "user":
            content = m.get("message", {}).get("content", [])
            for b in content if isinstance(content, list) else []:
                if b.get("type") == "tool_result" and b.get("tool_use_id") in by_id:
                    r = b.get("content")
                    if isinstance(r, list):
                        r = "".join(x.get("text", "") for x in r if isinstance(x, dict))
                    by_id[b["tool_use_id"]]["result"] = str(r)
    return calls


def minute(ts: str) -> int:
    h, m = int(ts[11:13]), int(ts[14:16])
    return (h - 10) * 60 + m


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------
def status_chip(status: str) -> str:
    role, icon, label = STATUS.get(status, ("warning", "?", status))
    return f'<span class="chip {role}"><span aria-hidden="true">{icon}</span> {esc(label)}</span>'


def verdict_chip(ok: bool, text: str) -> str:
    return (f'<span class="chip {"good" if ok else "critical"}"><span aria-hidden="true">{"✓" if ok else "✗"}</span> '
            f'{esc(text)}</span>')


def diagnosis_block(d: dict) -> str:
    parts = [f'<p class="summary">{esc(d.get("summary", ""))}</p>']
    if d.get("probable_causes"):
        parts.append("<h5>Pravděpodobné příčiny</h5><ul>" + "".join(
            f'<li><b>{c["confidence"]:.0%}</b> {esc(c["cause"])}'
            + (f'<div class="evidence">{esc("; ".join(c.get("evidence", [])))}</div>' if c.get("evidence") else "")
            + "</li>" for c in d["probable_causes"]) + "</ul>")
    if d.get("next_steps"):
        parts.append("<h5>Doporučené další kroky</h5><ol>" + "".join(f"<li>{esc(s)}</li>" for s in d["next_steps"]) + "</ol>")
    if d.get("trend_warnings"):
        parts.append("<h5>Varování z trendů</h5><ul>" + "".join(f"<li>{esc(s)}</li>" for s in d["trend_warnings"]) + "</ul>")
    return "".join(parts)


def calls_block(calls: list[dict]) -> str:
    if not calls:
        return ""
    items = "".join(
        f'<li><code>{esc(c["name"])}({esc(", ".join(f"{k}={v}" for k, v in c["input"].items()))})</code>'
        f'<details><summary>výsledek</summary><pre>{esc(c["result"][:1500])}</pre></details></li>'
        for c in calls)
    return f'<details class="calls"><summary>Volání nástrojů ({len(calls)})</summary><ol>{items}</ol></details>'


def scenario_section(rec: dict, run_dir: Path, pack_dir: Path, oracle_s: dict | None) -> str:
    sid = rec["scenario_id"]
    store = MetricStore.from_pack(sid, pack_dir)
    cutoff = minute(rec["observed_until"])
    timeline = rec.get("timeline") or [{"at": rec["observed_until"], "reason": "jednorázová analýza (snapshot)",
                                        "diagnosis": rec["diagnosis"]}]
    wakes = [minute(e["at"]) for e in timeline]
    window = None
    if oracle_s and oracle_s["expected"]["problem_type"] != "normal":
        window = (minute(oracle_s["event_window"]["start"]), minute(oracle_s["event_window"]["end"]))

    pred = rec["prediction"]
    head = [f'<section id="s{esc(sid)}"><h2>Scénář {esc(sid)}'
            + (f' – {esc(oracle_s["title"])}' if oracle_s else "") + "</h2>"]
    chips = [status_chip(rec["diagnosis"]["status"])]
    if oracle_s:
        e = oracle_s["expected"]
        chips.append(verdict_chip(pred["problem_type"] == e["problem_type"], f'typ: {pred["problem_type"]}'))
        chips.append(verdict_chip(pred["observed_device"] == e["observed_device"], f'prvek: {pred["observed_device"] or "–"}'))
        if e["suspected_link_id"]:
            chips.append(verdict_chip(pred["suspected_link_id"] == e["suspected_link_id"], f'spoj: {pred["suspected_link_id"] or "–"}'))
    head.append('<div class="chips">' + "".join(chips) + "</div>")
    if oracle_s:
        e = oracle_s["expected"]
        head.append(f'<p class="oracle">Oracle: <code>{esc(e["problem_type"])}</code>, prvek <code>{esc(e["observed_device"])}</code>'
                    + (f', spoj <code>{esc(e["suspected_link_id"])}</code>' if e["suspected_link_id"] else "")
                    + f'. {esc(oracle_s.get("interpretation", ""))}</p>')
    head.append(f'<p class="meta">Agent viděl data do {rec["observed_until"][11:16]} · první varování '
                f'{esc((rec.get("first_warning") or pred["decision_timestamp"])[11:16] if pred["problem_type"] != "normal" else "–")} · '
                f'probuzení: {len(timeline)} · volání nástrojů: {len(rec.get("tool_calls", []))}</p>')

    charts = "".join(f'<figure><figcaption>{esc(METRIC_LABEL[m])}</figcaption>{chart_svg(store, m, window, wakes, cutoff)}</figure>'
                     for m in CHART_METRICS)
    entries = []
    for e in timeline:
        tag = e["at"][11:16].replace(":", "")
        trace = run_dir / sid / (f"agent_trace_{tag}.jsonl" if rec.get("mode") == "replay" else "agent_trace.jsonl")
        entries.append(
            f'<li class="wake-entry"><div class="when">{e["at"][11:16]}</div><div class="what">'
            f'<div class="reason">{esc(e.get("reason", ""))}</div>{status_chip(e["diagnosis"]["status"])}'
            f'{diagnosis_block(e["diagnosis"])}{calls_block(tool_calls(trace))}</div></li>')
    return ("".join(head) + f'<div class="grid">{charts}</div>'
            + '<h3>Časová osa agenta</h3><ol class="timeline">' + "".join(entries) + "</ol></section>")


CSS = """
:root{color-scheme:light;--page:#f9f9f7;--surface:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--muted:#898781;--grid:#e1e0d9;
--axis:#c3c2b7;--border:rgba(11,11,11,.10);--s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a;--good:#0ca30c;--warning:#fab219;
--critical:#d03b3b;--wash:rgba(42,120,214,.10);--future:rgba(137,135,129,.16);--wake:#52514e}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){color-scheme:dark;--page:#0d0d0d;--surface:#1a1a19;
--ink:#f0efec;--ink2:#c3c2b7;--grid:#2c2c2a;--axis:#383835;--border:rgba(255,255,255,.10);--s1:#3987e5;--s2:#d95926;--s3:#199e70;
--wash:rgba(57,135,229,.16);--future:rgba(137,135,129,.18);--wake:#c3c2b7}}
:root[data-theme="dark"]{color-scheme:dark;--page:#0d0d0d;--surface:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--grid:#2c2c2a;--axis:#383835;
--border:rgba(255,255,255,.10);--s1:#3987e5;--s2:#d95926;--s3:#199e70;--wash:rgba(57,135,229,.16);--future:rgba(137,135,129,.18);--wake:#c3c2b7}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1180px;margin:0 auto;padding:24px 16px 64px}h1{font-size:24px;margin:0 0 4px}h2{font-size:20px;margin:0 0 8px}
h3{font-size:16px;margin:20px 0 8px}h5{font-size:13px;margin:10px 0 2px;color:var(--ink2)}
.lead,.meta,.oracle{color:var(--ink2);margin:4px 0}nav{display:flex;flex-wrap:wrap;gap:6px;margin:16px 0}
nav a{color:var(--ink);text-decoration:none;border:1px solid var(--border);border-radius:6px;padding:2px 8px;background:var(--surface)}
section{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:16px;margin:16px 0}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}.chip{border-radius:999px;padding:1px 10px;font-size:13px;border:1px solid var(--border)}
.chip.good span{color:var(--good)}.chip.warning span{color:var(--warning)}.chip.critical span{color:var(--critical)}
.legend{display:flex;gap:16px;flex-wrap:wrap;color:var(--ink2);font-size:13px;margin:8px 0}.legend i{display:inline-block;width:16px;height:2px;vertical-align:middle;margin-right:6px}
.legend .box{height:10px;width:16px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:8px 16px}
figure{margin:0}figcaption{font-size:13px;color:var(--ink2)}svg.chart{width:100%;height:auto;display:block;overflow:visible}
.chart .grid{stroke:var(--grid);stroke-width:1}.chart .tick{fill:var(--muted);font-size:9px;font-variant-numeric:tabular-nums}
.chart .line{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}.chart .s1{stroke:var(--s1)}.chart .s2{stroke:var(--s2)}.chart .s3{stroke:var(--s3)}
.chart .window{fill:var(--wash)}.chart .future{fill:var(--future)}.chart .wake{stroke:var(--wake);stroke-width:1}.chart .cross{stroke:var(--muted);stroke-width:1}
.timeline{list-style:none;padding:0;margin:0}.wake-entry{display:grid;grid-template-columns:56px 1fr;gap:12px;border-top:1px solid var(--grid);padding:10px 0}
.when{font-weight:600;font-variant-numeric:tabular-nums}.reason{color:var(--ink2);font-size:13px;margin-bottom:4px}.summary{margin:6px 0}
.evidence{color:var(--ink2);font-size:13px}details.calls{margin-top:6px}code{font-size:12.5px}pre{white-space:pre-wrap;font-size:12px;max-height:240px;overflow:auto;
background:var(--page);padding:8px;border-radius:6px}#tip{position:fixed;pointer-events:none;background:var(--surface);color:var(--ink);border:1px solid var(--border);
border-radius:6px;padding:6px 8px;font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.15);display:none;z-index:10;font-variant-numeric:tabular-nums}
#tip i{display:inline-block;width:10px;height:2px;margin-right:6px;vertical-align:middle}
@media (max-width:600px){.wake-entry{grid-template-columns:1fr}}
"""

JS = """
const tip=document.getElementById('tip');const css=getComputedStyle(document.documentElement);
document.querySelectorAll('svg.chart').forEach(svg=>{const vals=JSON.parse(svg.dataset.vals);const pl=+svg.dataset.pl,pw=+svg.dataset.pw;
const cross=svg.querySelector('.cross');const names=Object.keys(vals);
svg.addEventListener('mousemove',ev=>{const r=svg.getBoundingClientRect();const sx=(ev.clientX-r.left)*(300/r.width);
const i=Math.max(0,Math.min(59,Math.round((sx-pl)/pw*59)));const xx=pl+pw*i/59;cross.setAttribute('x1',xx);cross.setAttribute('x2',xx);
cross.setAttribute('visibility','visible');const t=`10:${String(i).padStart(2,'0')}`;
tip.innerHTML=`<b>${t}</b><br>`+names.map((n,k)=>`<i style="background:var(--s${k+1})"></i>${n}: ${vals[n][i]}`).join('<br>');
tip.style.display='block';tip.style.left=(ev.clientX+14)+'px';tip.style.top=(ev.clientY+14)+'px';});
svg.addEventListener('mouseleave',()=>{cross.setAttribute('visibility','hidden');tip.style.display='none';});});
"""


def build(run_dir: Path, pack_dir: Path, title: str) -> str:
    records = [json.loads(p.read_text(encoding="utf8")) for p in sorted(run_dir.glob("*/result.json"))]
    oracle_path = pack_dir / "expected_results.json"
    oracle = {s["scenario_id"]: s for s in json.loads(oracle_path.read_text(encoding="utf8"))["scenarios"]} if oracle_path.exists() else {}
    mode = records[0].get("mode", "snapshot") if records else "?"
    model = records[0].get("model", "?") if records else "?"
    nav = "".join(f'<a href="#s{esc(r["scenario_id"])}">{esc(r["scenario_id"])}</a>' for r in records)
    legend = ('<div class="legend">' + "".join(f'<span><i style="background:var(--s{k})"></i>{d}</span>' for k, d in enumerate(DEVICES, 1))
              + '<span><i class="box" style="background:var(--wash)"></i>okno události (oracle)</span>'
              + '<span><i class="box" style="background:var(--future)"></i>data po čase rozhodnutí (agent neviděl)</span>'
              + '<span><i style="background:var(--wake);width:2px;height:12px"></i>probuzení agenta</span></div>')
    body = "".join(scenario_section(r, run_dir, pack_dir, oracle.get(r["scenario_id"])) for r in records)
    return (f'<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{esc(title)}</title><style>{CSS}</style></head><body><main>"
            f"<h1>{esc(title)}</h1><p class=\"lead\">Režim <b>{esc(mode)}</b> · model <code>{esc(model)}</code> · balíček "
            f"<code>{esc(pack_dir.name)}</code> · běh <code>{esc(run_dir.name if run_dir.name.startswith('eval') else run_dir.parent.name + '/' + run_dir.name)}</code></p>"
            f"{legend}<nav>{nav}</nav>{body}</main><div id=\"tip\" role=\"tooltip\"></div><script>{JS}</script></body></html>")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_dir", type=Path, help="a run folder containing <scenario>/result.json")
    p.add_argument("--pack-dir", type=Path, default=PACK_DIR)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--title", default="Agent pro síťovou observabilitu – demo")
    a = p.parse_args()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(build(a.run_dir.resolve(), a.pack_dir.resolve(), a.title), encoding="utf-8")
    print(f"Demo written to {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
