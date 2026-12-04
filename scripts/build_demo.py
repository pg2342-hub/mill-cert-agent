"""Build docs/index.html from runs/results.json and runs/erp/ledger.json.

    python scripts/build_demo.py && python scripts/demo_chrome.py docs/index.html --repo mill-cert-agent
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from millcert.checks import GRADES  # noqa: E402
from millcert.units import to_ksi  # noqa: E402

E = html.escape
RES = json.loads((ROOT / "runs" / "results.json").read_text())
LEDGER_P = ROOT / "runs" / "erp" / "ledger.json"
LEDGER = json.loads(LEDGER_P.read_text()) if LEDGER_P.exists() else {"rows": []}
LED = {r["case"]: r for r in LEDGER["rows"]}
CASES = RES["cases"]
RUNS = RES["runs"]
MAIN = RUNS[0] if RUNS else None

CODE_TEXT = {"CHEM_HIGH": "chemistry over max", "CHEM_LOW": "chemistry under min", "CHEM_RATIO": "Mn to C ratio",
             "YIELD_LOW": "yield low", "TENSILE_LOW": "tensile low", "TENSILE_HIGH": "tensile high",
             "ELONG_LOW": "elongation low", "HEAT_NOT_ON_CERT": "heat not on cert", "GRADE_NOT_CERTIFIED": "wrong grade",
             "SIZE_MISMATCH": "wrong size", "MELT_FOREIGN": "foreign melt", "MELT_UNKNOWN": "melt not stated",
             "CE_HIGH": "carbon equivalent high", "NOT_CERTIFIED": "not certified", "MISSING_VALUE": "value missing",
             "READ_CHECK": "re-read", "UNREADABLE": "unread scan", "NOT_A_CERT": "not a cert"}


def verdict(c: dict, who: str) -> dict:
    return c["baseline"] if who == "baseline" else c["runs"].get(who, {})


def size(c):
    r = c["receipt"]
    t = r["thickness_in"]
    frac = {0.25: "1/4", 0.3125: "5/16", 0.375: "3/8", 0.5: "1/2", 0.625: "5/8", 0.75: "3/4", 1.0: "1"}.get(t, f"{t:g}")
    return f"{frac} in. x {r['width_in']:g} in."


def tile(c, who):
    v = verdict(c, who)
    if not v:
        return ""
    rel = v["release"]
    cls = {"pass": "ok", "fail": "wrong", "critical": "crit"}[v["grade"]]
    state = "Released" if rel else "Held for QA"
    codes = ", ".join(CODE_TEXT.get(x, x) for x in v["codes"]) or "no findings"
    return (f'<button type="button" class="tile {cls} {"rel" if rel else "hold"}" data-case="{c["case"]}" '
            f'aria-label="{c["case"]}: {state}, {E(codes)}, {v["grade"]}">'
            f'<span class="tid">{c["case"]}{" <i>scan</i>" if c["scan"] else ""}</span>'
            f'<span class="tg">{E(c["receipt"]["grade"])}</span><span class="ts">{size(c)}</span>'
            f'<span class="tst">{state}</span><span class="tc">{E(codes)}</span></button>')


def summary(who):
    vs = [verdict(c, who) for c in CASES]
    good_rel = sum(1 for c, v in zip(CASES, vs) if v and v["release"] and c["expect"]["release"])
    good_hold = sum(1 for c, v in zip(CASES, vs) if v and not v["release"] and not c["expect"]["release"] and v["grade"] == "pass")
    extra = sum(1 for c, v in zip(CASES, vs) if v and not v["release"] and c["expect"]["release"])
    wrong_reason = sum(1 for c, v in zip(CASES, vs) if v and not v["release"] and not c["expect"]["release"] and v["grade"] != "pass")
    crit = sum(1 for v in vs if v and v["grade"] == "critical")
    return good_rel, good_hold, extra, wrong_reason, crit


def board(who, label):
    gr, gh, ex, wr, cr = summary(who)
    tiles = "".join(tile(c, who) for c in CASES)
    return f'''<div class="panel" data-who="{who}" {"hidden" if who != MAIN else ""}>
<div class="sbar" aria-label="{label} summary">
 <div><b>{gr}</b><span>good certs released<br>of 16</span></div>
 <div><b>{gh}</b><span>bad certs held, right reason<br>of 14</span></div>
 <div><b>{ex}</b><span>good certs sent to QA anyway</span></div>
 <div><b>{wr}</b><span>held, wrong reason</span></div>
 <div class="{"zero" if cr == 0 else "bad"}"><b>{cr}</b><span>bad certs released</span></div>
</div>
<div class="board">{tiles}</div></div>'''


def fmt_v(x, nd=3):
    return "" if x is None else f"{x:.{nd}f}"


def detail(c):
    out = []
    for who in [*RUNS[:1], "baseline"]:
        v = verdict(c, who)
        if not v:
            continue
        rd = v.get("reading")
        led = LED.get(c["case"], {}) if who == MAIN else {}
        heat = None
        if rd:
            heat = next((h for h in rd.get("heats", []) if h["heat_number"].replace("-", "").upper() in
                         [x.replace("-", "").upper() for x in c["receipt"]["packing_heats"]]), None)
        rows = ""
        if heat:
            ch = heat.get("chemistry") or {}
            ys, ts = heat.get("yield_strength") or {}, heat.get("tensile_strength") or {}
            rows = (f'<tr><th>Heat</th><td class="n">{E(heat["heat_number"])}</td></tr>'
                    f'<tr><th>Grade on cert</th><td>{E(heat.get("grades_as_printed") or "")}</td></tr>'
                    f'<tr><th>C / Mn / P / S / Si (%)</th><td class="n">{" / ".join(fmt_v(ch.get(e)) for e in ["C","Mn","P","S","Si"])}</td></tr>'
                    f'<tr><th>Yield / tensile</th><td class="n">{ys.get("value")} {E(ys.get("unit") or "")} / {ts.get("value")} {E(ts.get("unit") or "")}</td></tr>'
                    f'<tr><th>Elongation</th><td class="n">{heat.get("elongation_pct")}% ({E(heat.get("elongation_gauge") or "")})</td></tr>'
                    f'<tr><th>Melted in</th><td>{E(heat.get("melt_country") or "not stated")}</td></tr>')
            if heat.get("chemistry_note"):
                rows += f'<tr><th>Reader note</th><td>{E(heat["chemistry_note"])}</td></tr>'
        find = "".join(f"<li>{E(m)}</li>" for m in v["findings"]) or "<li>No findings. Released under the pilot rule.</li>"
        erp = ""
        if led:
            erp = (f'<p class="erp"><span class="n">{E(led["erp"]["inspection"])}</span> {E(led["inspection_status"])}. '
                   f'Receipt <span class="n">{E(led["erp"]["receipt"])}</span> '
                   + ("posted to stock." if led["receipt_docstatus"] == 1 else
                      "left in draft and assigned to QA. ERPNext refused a later attempt to post it" +
                      (f': <q>{E(led.get("erp_message", "")[:140])}</q>' if led.get("erp_blocked_release") else "") + ".") + "</p>")
        note = f'<details><summary>Draft note to the mill</summary><pre class="mail">{E(v["note"])}</pre></details>' if v.get("note") else ""
        who_l = "Claude reading, run 1" if who != "baseline" else "Template parser"
        out.append(f'<div class="dcol"><h4>{who_l}: <span class="badge {"rel" if v["release"] else "hold"}">'
                   f'{"Released" if v["release"] else "Held"}</span> <span class="g {v["grade"]}">{ {"pass":"matches the label","fail":"does not match the label","critical":"bad cert released"}[v["grade"]] }</span></h4>'
                   f'{"<table class=kv>" + rows + "</table>" if rows else ""}<ul class="finds">{find}</ul>{erp}{note}</div>')
    exp = "release" if c["expect"]["release"] else "hold: " + ", ".join(CODE_TEXT.get(x, x) for x in c["expect"]["codes"])
    return (f'<div class="det" id="d-{c["case"]}" hidden><div class="dhead"><h3>{c["case"]}: {E(c["receipt"]["grade"])}, {size(c)}, '
            f'PO {E(c["receipt"]["po_number"])}</h3><p>{E(c["why"])} Right answer: <b>{E(exp)}</b>.</p></div>'
            f'<div class="dgrid"><a class="certimg" href="certs/{c["case"]}.pdf"><img src="certs/{c["case"]}.png" alt="The mill test report for {c["case"]}" loading="lazy"></a>'
            f'<div class="dcols">{"".join(out)}</div></div></div>')


def runs_card():
    rows = ""
    for who in [*RUNS, "baseline"]:
        cells = ""
        for c in CASES:
            v = verdict(c, who)
            g = v.get("grade", "fail") if v else "fail"
            cells += f'<a class="cell {"pass" if g=="pass" else "crit" if g=="critical" else "fail"}" href="#board" data-case="{c["case"]}" aria-label="{who} {c["case"]} {g}"></a>'
        s = RES["summary"][who]
        name = "Template parser" if who == "baseline" else f"Claude, {who.replace('run', 'run ')}"
        sub = "Text layer, one template per mill layout" if who == "baseline" else "Reads the PDF or scan; code decides"
        rows += (f'<div class="vrow"><div class="vwho"><b>{name}</b><span>{sub}</span></div><div class="strip s30">{cells}</div>'
                 f'<div class="vscore"><b>{s["pass"]}</b><span>of {s["n"]} match the label<br>{s["critical"]} bad cert released</span></div></div>')
    return rows


def margin_chart():
    """Each receipt's tightest reading as a share of its limit; 100% is the limit."""
    pts = []
    for c in CASES:
        v = verdict(c, MAIN) if MAIN else None
        rd = (v or {}).get("reading")
        spec = GRADES.get(c["receipt"]["grade"])
        if not rd or not spec:
            continue
        heat = next((h for h in rd.get("heats", []) if h["heat_number"].replace("-", "").upper() in
                     [x.replace("-", "").upper() for x in c["receipt"]["packing_heats"]]), None)
        if not heat:
            continue
        ch = heat.get("chemistry") or {}
        ratios = []
        for e, hi in spec["chemistry_max"].items():
            if ch.get(e) is not None:
                ratios.append((ch[e] / hi, e))
        ys = heat.get("yield_strength") or {}
        try:
            y = to_ksi(ys.get("value"), ys.get("unit"))
            if y:
                ratios.append((spec["yield_min_ksi"] / y, "yield"))
        except Exception:
            pass
        if ratios:
            r, what = max(ratios)
            pts.append((c["case"], r, what, c["expect"]["release"]))
    W, H, L, R_ = 640, 40 + 16 * len(pts), 120, 40
    lo, hi = 0.5, 1.25
    X = lambda r: L + (min(max(r, lo), hi) - lo) / (hi - lo) * (W - L - R_)
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Tightest reading per receipt as a share of its limit">']
    for t in [0.6, 0.8, 1.0, 1.2]:
        out.append(f'<line x1="{X(t):.1f}" x2="{X(t):.1f}" y1="18" y2="{H-6}" class="{"lim" if t == 1.0 else "grid"}"/>'
                   f'<text x="{X(t):.1f}" y="12" text-anchor="middle" class="ax">{t:.0%}</text>')
    for i, (cid, r, what, good) in enumerate(sorted(pts, key=lambda p: p[1])):
        y = 30 + i * 16
        out.append(f'<text x="{L-10}" y="{y+4}" text-anchor="end" class="lab">{cid} {E(what)}</text>'
                   f'<line x1="{L}" x2="{X(r):.1f}" y1="{y}" y2="{y}" class="stem"/>'
                   f'<circle cx="{X(r):.1f}" cy="{y}" r="5" class="{"dg" if r <= 1.0 + 1e-9 else "db"}"/>')
    out.append("</svg>")
    return "".join(out), len(pts)


def erp_table():
    rows = LEDGER["rows"]
    if not rows:
        return ""
    rel = [r for r in rows if r["release"]]
    hold = [r for r in rows if not r["release"]]
    posted = sum(1 for r in rel if r["receipt_docstatus"] == 1 and r["inspection_status"] == "Accepted")
    blocked = sum(1 for r in hold if r.get("erp_blocked_release"))
    assigned = sum(1 for r in hold if r.get("assigned_to_qa"))
    secs = sorted(r["seconds_in_erp"] for r in rows)
    med = secs[len(secs) // 2]
    ex = next((r for r in hold if r.get("erp_blocked_release")), None)
    msg = ""
    if ex:
        m = re.search(r"QualityInspectionRejectedError", ex.get("erp_message", ""))
        msg = (f'<p class="note">Example: {E(ex["case"])} held as {E(", ".join(ex["codes"]))}. Posting receipt {E(ex["purchase_receipt"])} anyway returned '
               f'<code>{"QualityInspectionRejectedError" if m else "an error"}</code>, so the steel stays out of stock until QA acts.</p>')
    return (f'<div class="scroll"><table class="t"><thead><tr><th>What the agent did</th><th>In ERPNext</th><th>Receipts</th></tr></thead><tbody>'
            f'<tr><td>Released a clean cert</td><td>Quality Inspection accepted; purchase receipt posted to stock</td><td class="n" style="white-space:nowrap">{posted} of {len(rel)}</td></tr>'
            f'<tr><td>Held a cert</td><td>Quality Inspection rejected; comment with the findings and the draft mill note; assigned to QA</td><td class="n" style="white-space:nowrap">{assigned} of {len(hold)}</td></tr>'
            f'<tr><td>Tried to post a held receipt anyway</td><td>ERPNext refused, because the inspection was rejected</td><td class="n" style="white-space:nowrap">{blocked} of {len(hold)}</td></tr>'
            f'</tbody></table></div><p class="note">Every receipt has the cert attached. Median time spent in ERPNext per receipt: {med:.2f} seconds.</p>{msg}')


def real_section():
    real = RES.get("real") or {}
    rows = ""
    for d in real.get("docs", []):
        rs = [d["runs"][k] for k in sorted(d["runs"])]
        if not rs:
            res = "not run yet"
        elif all(not v["wrong"] for v in rs):
            res = f'{rs[0]["total"]} of {rs[0]["total"]} fields right on all {len(rs)} runs'
        else:
            res = "; ".join(f'run {i+1}: {v["right"]} of {v["total"]}' + (f' (missed {", ".join(v["wrong"])})' if v["wrong"] else "") for i, v in enumerate(rs))
        rows += (f'<tr><td class="n">{d["id"]}</td><td><a href="real/{Path(d["source"]).name if False else ""}"></a>{E(d["source"])}</td>'
                 f'<td>{E(d["trap"])}</td><td>{E(res)}</td></tr>')
    cross = real.get("same_heat_check", {})
    runs = cross.get("by_run", {})
    by_run = [k for k in sorted(runs) if runs[k]]
    by_run = by_run if runs and len(by_run) == len(runs) else []
    return rows, by_run, cross.get("from_hand_transcription", [])


def main():
    css = (ROOT / "docs" / "_base.css").read_text()
    boards = board(MAIN, "Claude") if MAIN else ""
    boards += board("baseline", "Template parser")
    svg, npts = margin_chart()
    real_rows, cross_run, cross_truth = real_section()
    cost = RES["summary"].get("cost_per_cert_usd")
    ledger_n = sum(1 for r in LEDGER["rows"] if not r["release"] and r.get("erp_blocked_release"))
    held_n = sum(1 for r in LEDGER["rows"] if not r["release"])
    page = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mill cert agent</title>
<meta name="description" content="An agent that reads steel mill test reports, checks them against the grade and the purchase order, and releases or holds the receipt inside ERPNext.">
<style>{css}
.sbar{{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));border-bottom:1px solid var(--rule)}}
.sbar div{{padding:16px 20px}}.sbar div+div{{border-left:1px solid var(--rule-soft)}}
.sbar b{{display:block;font:300 36px/1 var(--serif)}}.sbar span{{display:block;font-size:13px;color:var(--ink-2);margin-top:6px;line-height:1.35}}
.sbar .bad b{{text-decoration:underline}}
.board{{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;padding:18px 20px}}
.tile{{all:unset;cursor:pointer;display:grid;gap:3px;padding:10px 12px;border-radius:12px;border:1.5px solid var(--rule);background:var(--paper);font-size:12.5px;line-height:1.3}}
.tile.rel{{border-color:var(--green);background:var(--green-wash)}}
.tile.hold{{border-color:var(--ink)}}
.tile.wrong{{border-style:dashed}}
.tile.crit{{background:var(--ink);color:var(--paper)}}
@media (max-width:640px){{.board{{grid-template-columns:repeat(2,minmax(0,1fr));padding:12px;gap:6px}}.sbar div{{padding:12px}}.sbar b{{font-size:28px}}.vhead .seg button{{padding:0 10px;font-size:13px}}}}
.tile:focus-visible,.tile[aria-pressed=true]{{outline:2px solid var(--ink);outline-offset:2px}}
.board .tile[aria-pressed=true]{{color:var(--ink);background:var(--paper)}}.board .tile.rel[aria-pressed=true]{{background:var(--green-wash)}}
.board .tile.crit[aria-pressed=true]{{background:var(--ink);color:var(--paper)}}
.tid{{font:500 13px/1 var(--mono)}}.tid i{{font-style:normal;font-weight:400;font-size:11px;border:1px solid currentColor;border-radius:999px;padding:1px 5px;margin-left:4px}}
.tg,.ts{{color:var(--ink-2)}}.tile.crit .tg,.tile.crit .ts{{color:inherit;opacity:.8}}
.tst{{font-weight:500}}.tc{{font-size:12px;color:var(--ink-2)}}
.det{{border-top:1px solid var(--rule);padding:18px 20px;background:var(--paper)}}
.dhead h3{{margin:0;font:300 22px/1.25 var(--serif)}}.dhead p{{margin:6px 0 0;color:var(--ink-2);font-size:15px}}
.dgrid{{display:grid;grid-template-columns:minmax(0,300px) minmax(0,1fr);gap:22px;margin-top:16px}}
.certimg img{{width:100%;border:1px solid var(--rule);border-radius:8px;display:block}}
.dcols{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}
.dcol h4{{margin:0 0 8px;font:500 14px/1.4 var(--sans)}}
.badge{{font:500 12px/1 var(--mono);padding:4px 8px;border-radius:999px}}.badge.rel{{background:var(--green-wash);color:var(--green)}}.badge.hold{{background:var(--ink);color:var(--paper)}}
.g{{font-weight:400;font-size:13px;color:var(--ink-2)}}.g.critical{{text-decoration:underline}}
.kv{{font-size:13px;border-collapse:collapse;width:100%}}.kv th{{text-align:left;font-weight:400;color:var(--ink-2);padding:3px 8px 3px 0;white-space:nowrap}}.kv td{{padding:3px 0}}
.finds{{font-size:14px;padding-left:18px;margin:10px 0}}.erp{{font-size:13px;color:var(--ink-2)}}
.mail{{white-space:pre-wrap;font-size:12.5px;background:#f7f7f5;border:1px solid var(--rule);border-radius:8px;padding:10px}}
.s30{{grid-template-columns:repeat(30,minmax(0,1fr))}}
.vrow{{grid-template-columns:minmax(0,13em) minmax(0,1fr) 9em}}
svg .grid{{stroke:var(--rule-soft)}}svg .lim{{stroke:var(--ink);stroke-dasharray:4 3}}svg .ax,svg .lab{{font:400 11px var(--mono);fill:var(--ink-2)}}
svg .stem{{stroke:var(--rule)}}svg .dg{{fill:var(--green)}}svg .db{{fill:var(--ink)}}
.t{{width:100%;border-collapse:collapse;font-size:14px}}.t th,.t td{{text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid var(--rule-soft)}}
.callout{{border:1px solid var(--rule);border-radius:16px;background:#f7f7f5;padding:18px 22px;margin:16px 0}}
@media (max-width:1000px){{.sbar{{grid-template-columns:repeat(2,1fr)}}.sbar div+div{{border-left:0}}.dgrid,.dcols{{grid-template-columns:1fr}}.vrow{{grid-template-columns:minmax(0,1fr) auto}}}}
</style></head><body><main>
<div class="head">
<h1>Mill cert agent</h1>
<p class="lead">When steel plate reaches a service center, someone has to read the mill's test report and check it against the grade and the purchase order before the plate can be sold. This agent does that check inside ERPNext: Claude reads the cert, code applies the rules, and the receipt is released into stock or held for QA with a drafted note to the mill.</p>
</div>

<section class="verdict" id="board" aria-labelledby="board-h">
 <div class="vhead"><h2 id="board-h">Receiving QA board, 30 deliveries</h2>
 <div class="seg" role="radiogroup" aria-label="Who read the certs">
  <button type="button" role="radio" aria-checked="true" data-who="{MAIN}">Claude reads the cert</button>
  <button type="button" role="radio" aria-checked="false" data-who="baseline">Template parser</button></div></div>
 {boards}
 <div id="details">{"".join(detail(c) for c in CASES)}</div>
 <div class="legend"><span><i class="pass"></i>Released</span><span><i class="fail"></i>Held for QA</span><span>Dashed border: decision does not match the label</span><span>Select a delivery to see the cert, the reading, the checks and what happened in ERPNext.</span></div>
</section>

<div class="layout"><div class="content">
<h2 id="how">How a receipt moves</h2>
<p class="point">Claude only reads. It reports every heat on the cert with the units as printed (percent or hundredths, ksi, psi or MPa, inches or millimeters). Code then checks the heat against the packing list, the grade the PO ordered (dual certs count), the size, every chemistry limit including the manganese to carbon ratio, strength after unit conversion, elongation with the wide-plate allowance, any carbon equivalent cap, and domestic melt when the order requires it. A cert with no findings posts the receipt. Any finding rejects the Quality Inspection, which stops ERPNext from posting the receipt at all, assigns it to QA, and drafts the note to the mill for a person to send.</p>

<h2 id="runs">Three runs on the same 30 certs</h2>
<div class="abl">{runs_card()}</div>
<p class="note">16 certs should release and 14 should hold, each for a planted reason. A case matches when the decision and every finding code match the label. The template parser gets one template per cert layout and the same rules; it cannot read the seven scans, so those go to QA unread. Claude cost about ${cost if cost is not None else 0:.3f} per cert including the note to the mill, through the Batches API.</p>

<h2 id="margin">How close good steel runs to the limit</h2>
<p class="note">Each receipt's tightest reading (chemistry against its maximum, or the yield minimum against the reading) as a share of the limit, from Claude's run 1 reading. Past the dashed line the cert does not support release.</p>
<div class="callout">{svg}</div>

<h2 id="real">Real certs from public records</h2>
<p class="note">Four pages from a public state DOT document: a faxed mill certification, a mill's certified material test report, a service center's dot-matrix test report, and a mill letter about one heat. Claude's reading is compared with a hand transcription, field by field.</p>
<div class="scroll"><table class="t"><thead><tr><th>#</th><th>Document</th><th>What makes it hard</th><th>Claude, three runs</th></tr></thead><tbody>{real_rows}</tbody></table></div>
<div class="callout"><p class="point"><b>The same heat, two documents, two silicon values.</b> The service center's re-typed report and the mill's own letter describe heat 362948. {E("; ".join(cross_truth)) or "No difference"} in the hand transcription{(f", and Claude's reading flags the same difference on all {len(cross_run)} runs" if cross_run else "") if MAIN else ""}. A cross-document check like this is the kind of thing a receiving desk rarely has time for.</p></div>

<h2 id="erp">Inside ERPNext</h2>
<p class="note">{"ERPNext " + E(str(LEDGER.get("erpnext_version"))) + " ran in GitHub Actions from the official frappe_docker setup, seeded with a supplier, an item and a purchase order for each delivery. The agent used Claude's run 1 readings and the ERPNext REST API. " if LEDGER.get("erpnext_version") else "The ERPNext run is recorded by the erp workflow."}</p>
{erp_table()}
</div>
<aside class="side" aria-label="About this build">
 <nav aria-label="On this page"><a href="#board">The dock</a><a href="#how">How a receipt moves</a><a href="#runs">Three runs</a><a href="#margin">Margin to limit</a><a href="#real">Real certs</a><a href="#erp">Inside ERPNext</a></nav>
 <div><h3>Data</h3><p>The 30 test certs are synthetic: invented mills and heats in three real-world layouts, seven rendered as scans, with defects planted from published limits (ASTM A36 and A572 public previews, SSAB's A572 Grade 50 page). The four real certs come from the Michigan DOT Metals Lab Guidance Document appendix. ERPNext runs from the official frappe_docker setup.</p></div>
 <div><h3>Run it yourself</h3><p>Python 3.12. Tests and scoring run on recorded answers, no key needed.</p><pre>pip install -r requirements.txt
pytest -q
python scripts/evaluate.py</pre></div>
 <div><a class="pill" href="https://github.com/pg2342-hub/mill-cert-agent">Code on GitHub</a></div>
</aside></div>
</main>
<script>
const seg=[...document.querySelectorAll('.seg button')];
let who=seg[0].dataset.who;
seg.forEach(b=>b.addEventListener('click',()=>{{seg.forEach(x=>x.setAttribute('aria-checked',String(x===b)));who=b.dataset.who;
 document.querySelectorAll('.panel').forEach(p=>p.hidden=p.dataset.who!==who);}}));
function show(id){{document.querySelectorAll('.det').forEach(d=>d.hidden=d.id!=='d-'+id);
 document.querySelectorAll('.tile').forEach(t=>t.setAttribute('aria-pressed',String(t.dataset.case===id)));}}
document.querySelectorAll('.tile').forEach(t=>t.addEventListener('click',()=>show(t.dataset.case)));
document.querySelectorAll('.cell').forEach(c=>c.addEventListener('click',()=>show(c.dataset.case)));
show('H04');
</script></body></html>'''
    (ROOT / "docs" / "index.html").write_text(page)
    print("wrote docs/index.html")


if __name__ == "__main__":
    main()
