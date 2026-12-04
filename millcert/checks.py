"""Code checks. Claude reports what the cert says; these rules decide whether it supports release.

A finding is (code, message). Any finding puts the receipt on hold. Codes are stable so the demo,
the ERP comment and the eval all agree.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .units import gauge_inches, thickness_in, to_ksi

GRADES = json.loads((Path(__file__).resolve().parents[1] / "data" / "grades.json").read_text())
CHEM_KEYS = ["C", "Mn", "P", "S", "Si"]


@dataclass
class Receipt:
    """One delivery on the dock: what the PO asked for and what the packing list says arrived."""
    receipt_id: str
    po_number: str
    supplier: str
    grade: str                    # grade code the PO line orders, e.g. "A572-50"
    thickness_in: float
    width_in: float
    packing_heats: list[str]      # heat numbers stamped on the plates / packing list
    domestic_melt_required: bool = False
    ce_max: float | None = None   # carbon equivalent cap from the customer's order, if any


@dataclass
class Result:
    heat: dict | None
    findings: list[tuple[str, str]] = field(default_factory=list)

    @property
    def release(self) -> bool:
        return not self.findings


def norm_heat(h: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", (h or "").upper())


def carbon_equivalent(chem: dict) -> float | None:
    """IIW carbon equivalent: C + Mn/6 + (Cr+Mo+V)/5 + (Ni+Cu)/15. Missing alloying elements count as zero."""
    if chem.get("C") is None or chem.get("Mn") is None:
        return None
    g = lambda e: chem.get(e) or 0.0
    return chem["C"] + chem["Mn"] / 6 + (g("Cr") + g("Mo") + g("V")) / 5 + (g("Ni") + g("Cu")) / 15


US = {"usa", "us", "u.s.a.", "u.s.", "united states", "united states of america"}


def check(receipt: Receipt, cert: dict) -> Result:
    if not cert.get("is_mtr"):
        return Result(None, [("NOT_A_CERT", "The document is not a mill test report.")])
    heats = cert.get("heats") or []
    wanted = {norm_heat(h) for h in receipt.packing_heats}
    match = [h for h in heats if norm_heat(h["heat_number"]) in wanted]
    findings: list[tuple[str, str]] = []
    if not cert.get("signed_or_certified"):
        findings.append(("NOT_CERTIFIED", "The cert carries no certification statement or signature."))
    if not match:
        on_cert = ", ".join(h["heat_number"] for h in heats) or "none"
        findings.append(("HEAT_NOT_ON_CERT", f"Packing list heat {', '.join(receipt.packing_heats)} is not on the cert (cert shows {on_cert})."))
        return Result(None, findings)
    missing = wanted - {norm_heat(h["heat_number"]) for h in match}
    if missing:
        findings.append(("HEAT_NOT_ON_CERT", f"Heat {', '.join(sorted(missing))} from the packing list is not on the cert."))

    for heat in match:
        findings += check_heat(receipt, heat, label=heat["heat_number"] if len(match) > 1 else "")
    return Result(match[0], findings)


def check_heat(r: Receipt, h: dict, label: str = "") -> list[tuple[str, str]]:
    pre = f"Heat {label}: " if label else ""
    out: list[tuple[str, str]] = []
    spec = GRADES.get(r.grade)
    if spec is None:
        return [("GRADE_NOT_IN_TABLE", f"{pre}No limits on file for {r.grade}; QA reviews by hand.")]
    if r.grade not in (h.get("grade_codes") or []):
        out.append(("GRADE_NOT_CERTIFIED", f"{pre}The cert certifies {h.get('grades_as_printed') or 'another grade'}, not {r.grade}."))
        return out  # limits of a grade the heat is not certified to say nothing useful

    t = thickness_in(h.get("thickness"), h.get("thickness_unit")) if h.get("thickness_unit") != "unknown" else None
    if t is None:
        out.append(("MISSING_VALUE", f"{pre}Thickness is not readable on the cert."))
    elif abs(t - r.thickness_in) > 0.01:
        out.append(("SIZE_MISMATCH", f"{pre}Cert thickness {t:.3f} in. does not match the PO's {r.thickness_in:.3f} in."))

    chem = h.get("chemistry") or {}
    for e in CHEM_KEYS:
        v = chem.get(e)
        hi = spec["chemistry_max"].get(e)
        lo = spec["chemistry_min"].get(e)
        if e == "Mn" and spec.get("mn_min_thin") and r.thickness_in <= spec["mn_min_thin"]["thickness_at_or_below_in"]:
            lo = spec["mn_min_thin"]["min"]
        if (hi is not None or lo is not None) and v is None:
            out.append(("MISSING_VALUE", f"{pre}{e} is not reported."))
            continue
        if v is not None and v > 2.0:
            out.append(("READ_CHECK", f"{pre}{e} reads {v}%, which is not a plausible weight percent; QA re-reads the cert."))
            continue
        if hi is not None and v > hi + 1e-9:
            out.append(("CHEM_HIGH", f"{pre}{e} {v:.3f}% is over the {r.grade} maximum of {hi:.2f}%."))
        if lo is not None and v < lo - 1e-9:
            out.append(("CHEM_LOW", f"{pre}{e} {v:.3f}% is under the {r.grade} minimum of {lo:.2f}%."))
    if spec.get("mn_to_c_min") and chem.get("C") and chem.get("Mn") is not None:
        ratio = chem["Mn"] / chem["C"]
        if ratio < spec["mn_to_c_min"] - 1e-9:
            out.append(("CHEM_RATIO", f"{pre}Mn to C ratio {ratio:.2f} is under the required {spec['mn_to_c_min']:.0f} to 1."))
    if r.ce_max is not None:
        ce = carbon_equivalent(chem)
        if ce is None:
            out.append(("MISSING_VALUE", f"{pre}Carbon equivalent cannot be computed (C or Mn missing)."))
        elif ce > r.ce_max + 1e-9:
            out.append(("CE_HIGH", f"{pre}Carbon equivalent {ce:.3f} is over the order's cap of {r.ce_max:.2f}."))

    ys = h.get("yield_strength") or {}
    ts = h.get("tensile_strength") or {}
    try:
        y = to_ksi(ys.get("value"), ys.get("unit")) if ys.get("unit") != "unknown" else None
        tt = to_ksi(ts.get("value"), ts.get("unit")) if ts.get("unit") != "unknown" else None
    except ValueError:
        y = tt = None
    # Plausibility: structural plate yield and tensile sit well inside 20 to 150 ksi. A value outside that
    # range usually means the unit was misread (345 MPa reported as ksi), so QA re-reads it.
    for name, v, raw in (("Yield", y, ys), ("Tensile", tt, ts)):
        if v is not None and not 20 <= v <= 150:
            out.append(("READ_CHECK", f"{pre}{name} reads {fmt_strength(raw)}, which is not plausible for plate; QA re-reads the cert."))
    if y is not None and not 20 <= y <= 150:
        y = None
    if tt is not None and not 20 <= tt <= 150:
        tt = None
    if y is None:
        if not any(c == "READ_CHECK" and "Yield" in m for c, m in out):
            out.append(("MISSING_VALUE", f"{pre}Yield strength is not readable."))
    elif y < spec["yield_min_ksi"] - 1e-9:
        out.append(("YIELD_LOW", f"{pre}Yield {fmt_strength(ys)} is under the {spec['yield_min_ksi']} ksi minimum."))
    if tt is None and not any(c == "READ_CHECK" and "Tensile" in m for c, m in out):
        out.append(("MISSING_VALUE", f"{pre}Tensile strength is not readable."))
    elif tt is None:
        pass
    else:
        if tt < spec["tensile_min_ksi"] - 1e-9:
            out.append(("TENSILE_LOW", f"{pre}Tensile {fmt_strength(ts)} is under the {spec['tensile_min_ksi']} ksi minimum."))
        if spec.get("tensile_max_ksi") and tt > spec["tensile_max_ksi"] + 1e-9:
            out.append(("TENSILE_HIGH", f"{pre}Tensile {fmt_strength(ts)} is over the {spec['tensile_max_ksi']} ksi maximum."))

    g = gauge_inches(h.get("elongation_gauge"))
    el = h.get("elongation_pct")
    if el is None or g is None:
        out.append(("MISSING_VALUE", f"{pre}Elongation or its gauge length is not readable."))
    else:
        need = spec["elong_min_pct"][str(int(g))]
        w = spec.get("wide_plate_elong_reduction")
        if w and r.width_in > w["width_over_in"]:
            need -= w["points"]
        if el < need - 1e-9:
            out.append(("ELONG_LOW", f"{pre}Elongation {el:g}% in {int(g)} in. is under the {need:g}% minimum for this plate."))

    if r.domestic_melt_required:
        melt = (h.get("melt_country") or "").strip().lower()
        if not melt:
            out.append(("MELT_UNKNOWN", f"{pre}The order requires domestic melt and the cert does not state where the steel was melted."))
        elif melt not in US:
            out.append(("MELT_FOREIGN", f"{pre}The order requires domestic melt; the cert says melted in {h['melt_country']}."))
    return out


def fmt_strength(s: dict) -> str:
    v, u = s.get("value"), s.get("unit")
    if u == "MPa":
        return f"{v:g} MPa ({to_ksi(v, u):.1f} ksi)"
    if u == "psi":
        return f"{v:,.0f} psi"
    return f"{v:g} ksi"


def compare_heat_reports(a: dict, b: dict, tol_abs: float = 0.02) -> list[str]:
    """Two documents for the same heat (a re-typed cert and the mill's own numbers): list the elements that
    disagree by more than tol_abs weight percent. Rounding differences pass."""
    out = []
    for e in sorted(set(a) & set(b)):
        x, y = a.get(e), b.get(e)
        if x is None or y is None:
            continue
        if abs(x - y) > tol_abs + 1e-9:
            out.append(f"{e} {x:g}% on one document, {y:g}% on the other")
    return out
