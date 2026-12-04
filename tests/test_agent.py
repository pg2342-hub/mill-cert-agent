import json
from pathlib import Path

import pytest

from millcert.agent import note_ok, process
from millcert.checks import Receipt, carbon_equivalent, check
from millcert.erp import FakeERP
from millcert.units import gauge_inches, to_ksi

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "data" / "cases.json").read_text())


@pytest.mark.parametrize("c", CASES, ids=[c["case"] for c in CASES])
def test_labels_follow_from_a_perfect_reading(c):
    res = check(Receipt(**c["receipt"]), c["oracle"])
    assert sorted({x for x, _ in res.findings}) == c["expect"]["codes"]


def test_units():
    assert round(to_ksi(240, "MPa"), 1) == 34.8
    assert to_ksi(47500, "psi") == 47.5
    assert gauge_inches("50mm") == 2.0 and gauge_inches("200mm") == 8.0


def test_carbon_equivalent():
    chem = {"C": 0.20, "Mn": 1.30, "Cr": 0.10, "Mo": 0.03, "V": 0.002, "Ni": 0.09, "Cu": 0.28}
    assert round(carbon_equivalent(chem), 3) == 0.468


@pytest.mark.parametrize("cid", ["P01", "H01", "H05"])
def test_agent_releases_or_holds_in_the_erp(cid):
    c = next(x for x in CASES if x["case"] == cid)
    r = Receipt(**c["receipt"])
    erp = FakeERP()
    note = f"Hello, PO {r.po_number}, heat {r.packing_heats[0]}: please send a corrected cert. Receiving Quality"
    o = process(r, b"%PDF", c["oracle"], erp, lambda p: note)
    rec = erp.receipts[r.receipt_id]
    if c["expect"]["release"]:
        assert o.release and rec["docstatus"] == 1 and not erp.todos
    else:
        assert not o.release and rec["docstatus"] == 0 and erp.todos and erp.comments
        with pytest.raises(RuntimeError):
            erp.release(r.receipt_id)  # the ERP refuses to release a rejected inspection


def test_note_checks():
    r = Receipt(**CASES[0]["receipt"])
    assert note_ok("Please fix [heat]", r)
    assert not note_ok(f"PO {r.po_number}, heat {r.packing_heats[0]}. Receiving Quality", r)


def test_strength_unit_misread_is_held():
    from millcert.checks import Receipt, check_heat
    r = Receipt(receipt_id="T1", po_number="1", supplier="S", grade="A572-50", thickness_in=0.5, width_in=96,
                packing_heats=["X1"])
    h = {"heat_number": "X1", "grade_codes": ["A572-50"], "thickness": 0.5, "thickness_unit": "in",
         "chemistry": {"C": 0.17, "Mn": 1.05, "P": 0.012, "S": 0.006, "Si": 0.22},
         "yield_strength": {"value": 345, "unit": "ksi"}, "tensile_strength": {"value": 75, "unit": "ksi"},
         "elongation_pct": 22, "elongation_gauge": "8in", "melt_country": "USA"}
    codes = [c for c, _ in check_heat(r, h)]
    assert "READ_CHECK" in codes and "MISSING_VALUE" not in codes
