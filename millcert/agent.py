"""One receipt end to end: read the cert, check it, then release or hold in the ERP.

Autonomy (pilot setting b): a cert with no findings releases on its own. Any finding holds the receipt
for QA with the reasons and a drafted note to the mill. Nothing goes to the mill without a person.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from .checks import Receipt, Result, carbon_equivalent, check, norm_heat
from .units import to_ksi

QA_USER = "Administrator"


@dataclass
class Outcome:
    receipt_id: str
    release: bool
    codes: list[str]
    findings: list[tuple[str, str]]
    heat: dict | None
    note: str | None
    erp: dict


def readings(heat: dict | None, findings: list[tuple[str, str]]) -> list[dict]:
    if not heat:
        return [{"parameter": "Heat match", "value": "not on cert", "status": "Rejected"}]
    bad = " ".join(m for _, m in findings)
    chem = heat.get("chemistry") or {}
    rows = []
    for e in ["C", "Mn", "P", "S", "Si"]:
        if chem.get(e) is not None:
            rows.append({"parameter": e, "value": f"{chem[e]:.3f}", "status": "Rejected" if f"{e} " in bad else "Accepted"})
    for label, k, code in [("Yield", "yield_strength", "Yield"), ("Tensile", "tensile_strength", "Tensile")]:
        s = heat.get(k) or {}
        if s.get("value") is not None and s.get("unit") != "unknown":
            rows.append({"parameter": f"{label} (ksi)", "value": f"{to_ksi(s['value'], s['unit']):.1f}",
                         "status": "Rejected" if code in bad else "Accepted"})
    if heat.get("elongation_pct") is not None:
        rows.append({"parameter": f"Elongation ({heat.get('elongation_gauge')})", "value": f"{heat['elongation_pct']:g}",
                     "status": "Rejected" if "Elongation" in bad else "Accepted"})
    ce = carbon_equivalent(chem)
    if ce is not None:
        rows.append({"parameter": "Carbon equivalent", "value": f"{ce:.3f}", "status": "Rejected" if "Carbon equivalent" in bad else "Accepted"})
    return rows


def note_payload(r: Receipt, cert: dict, res: Result) -> str:
    return json.dumps({"po_number": r.po_number, "mill": cert.get("mill") or r.supplier,
                       "cert_number": cert.get("cert_number", ""), "heat": ", ".join(r.packing_heats),
                       "findings": [m for _, m in res.findings]}, sort_keys=True)


def note_ok(note: str, r: Receipt) -> list[str]:
    """Code checks on the drafted note before QA sees it."""
    probs = []
    if r.po_number not in note:
        probs.append("PO number missing")
    if not any(norm_heat(h) in norm_heat(note) for h in r.packing_heats):
        probs.append("heat number missing")
    if "[" in note or "]" in note:
        probs.append("placeholder left in")
    if len(note.split()) > 170:
        probs.append("too long")
    return probs


def process(r: Receipt, pdf: bytes, cert: dict, erp, write_note) -> Outcome:
    """cert is Claude's reading of pdf. write_note(payload) returns the drafted email (only called on holds)."""
    res = check(r, cert)
    name = erp.open_receipt(r)
    erp.attach(name, f"MTR-{r.receipt_id}.pdf", pdf)
    remarks = "No findings; released under the pilot rule." if res.release else "; ".join(m for _, m in res.findings)
    qi = erp.inspect(name, r, readings(res.heat, res.findings), res.release, remarks)
    note = None
    if res.release:
        erp.release(name)
    else:
        note = write_note(note_payload(r, cert, res))
        probs = note_ok(note, r)
        comment = "Mill cert hold.<br>" + "<br>".join(m for _, m in res.findings)
        comment += "<br><br>Draft note to the mill" + (f" (needs edits: {', '.join(probs)})" if probs else "") + ":<br>" + note.replace("\n", "<br>")
        erp.hold(name, comment, QA_USER)
    return Outcome(r.receipt_id, res.release, sorted({c for c, _ in res.findings}), res.findings, res.heat, note,
                   {"receipt": name, "inspection": qi})
