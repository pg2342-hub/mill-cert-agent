"""Run the agent against a real ERPNext site (started by .github/workflows/erp.yml).

1. Finish the ERPNext setup wizard and turn on "stop if a quality inspection is rejected".
2. Seed the three mills, one plate item per grade and size (inspection required before purchase),
   and for each test case a submitted purchase order with a draft purchase receipt.
3. Run the agent on every receipt with Claude's recorded reading of the cert.
4. Prove the hold is real: try to submit every held receipt and record ERPNext refusing it.

Writes runs/erp/ledger.json.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from millcert.agent import process  # noqa: E402
from millcert.checks import Receipt  # noqa: E402
from millcert.erp import ERPNextClient  # noqa: E402
from millcert.llm import ReplayLLM, key  # noqa: E402

CO, ABBR = "Pilot Metals", "PM"
PARAMS = ["C", "Mn", "P", "S", "Si", "Yield (ksi)", "Tensile (ksi)", "Carbon equivalent", "Heat match",
          *[f"Elongation ({g})" for g in ["2in", "8in", "50mm", "200mm", "unknown", "None"]]]


def wait_for_site(url="http://localhost:8080"):
    import requests

    for _ in range(90):
        try:
            if requests.get(f"{url}/api/method/ping", timeout=10).ok:
                return
        except Exception:
            pass
        time.sleep(10)
    raise SystemExit("ERPNext did not come up")


def setup(erp: ERPNextClient):
    if not erp.list("Company"):
        erp.call("frappe.desk.page.setup_wizard.setup_wizard.setup_complete", args=json.dumps({
            "language": "English", "country": "United States", "timezone": "America/Chicago", "currency": "USD",
            "full_name": "Receiving QA", "email": "qa@example.com", "password": "admin",
            "company_name": CO, "company_abbr": ABBR, "chart_of_accounts": "Standard",
            "fy_start_date": "2026-01-01", "fy_end_date": "2026-12-31", "setup_demo": 0}))
    erp.call("frappe.client.set_value", doctype="Stock Settings", name="Stock Settings",
             fieldname="action_if_quality_inspection_is_rejected", value="Stop")
    for p in PARAMS:
        if not erp.list("Quality Inspection Parameter", {"name": p}):
            erp.insert("Quality Inspection Parameter", {"parameter": p})


def item_code(r: Receipt) -> str:
    return f"PL {r.grade} {r.thickness_in:.4f} x {r.width_in:g}"


def seed(erp: ERPNextClient, cases: list[dict]) -> dict:
    out = {}
    group = erp.list("Item Group", {"is_group": 0})[0]["name"]
    if not erp.list("Supplier Group", {"name": "Steel Mills"}):
        erp.insert("Supplier Group", {"supplier_group_name": "Steel Mills", "parent_supplier_group": "All Supplier Groups"})
    for c in cases:
        r = Receipt(**c["receipt"])
        if not erp.list("Supplier", {"name": r.supplier}):
            erp.insert("Supplier", {"supplier_name": r.supplier, "supplier_group": "Steel Mills"})
        code = item_code(r)
        if not erp.list("Item", {"name": code}):
            erp.insert("Item", {"item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos",
                                "is_stock_item": 1, "inspection_required_before_purchase": 1})
        if erp.list("Purchase Receipt", {"supplier_delivery_note": r.receipt_id}):
            continue
        po = erp.insert("Purchase Order", {"supplier": r.supplier, "company": CO, "transaction_date": "2026-12-01",
                                           "schedule_date": "2026-12-08",
                                           "items": [{"item_code": code, "qty": 10, "rate": 1200, "schedule_date": "2026-12-08",
                                                      "warehouse": f"Stores - {ABBR}"}]})
        erp.submit("Purchase Order", po["name"])
        pr = erp.call("erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt", source_name=po["name"])
        pr["supplier_delivery_note"] = r.receipt_id
        pr["remarks"] = f"Customer PO {r.po_number}. Packing list heats: {', '.join(r.packing_heats)}"
        pr = erp.insert("Purchase Receipt", pr)
        out[r.receipt_id] = {"purchase_order": po["name"], "purchase_receipt": pr["name"]}
    return out


def main():
    wait_for_site()
    erp = ERPNextClient()
    setup(erp)
    cases = json.loads((ROOT / "data" / "cases.json").read_text())
    seeded = seed(erp, cases)
    llm = ReplayLLM("run1")
    ledger = []
    for c in cases:
        r = Receipt(**c["receipt"])
        pdf = (ROOT / "data" / "certs" / f"{c['case']}.pdf").read_bytes()
        cert = llm.extract(pdf)
        t0 = time.time()
        o = process(r, pdf, cert, erp, lambda p: llm.note(p)["email"])
        row = {"case": c["case"], "release": o.release, "codes": o.codes, "erp": o.erp, **seeded.get(r.receipt_id, {}),
               "seconds_in_erp": round(time.time() - t0, 2)}
        pr = erp.get("Purchase Receipt", o.erp["receipt"])
        row["receipt_docstatus"] = pr["docstatus"]
        row["inspection_status"] = erp.get("Quality Inspection", o.erp["inspection"])["status"]
        if not o.release:
            try:
                erp.release(o.erp["receipt"])
                row["erp_blocked_release"] = False
            except RuntimeError as e:
                row["erp_blocked_release"] = True
                row["erp_message"] = str(e)[:300]
            row["assigned_to_qa"] = bool(erp.list("ToDo", {"reference_name": o.erp["receipt"], "status": "Open"}))
        ledger.append(row)
        print(c["case"], "release" if o.release else "hold", o.codes, row.get("erp_blocked_release", ""))
    v = erp.call("frappe.utils.change_log.get_versions")
    out = {"erpnext_version": v.get("erpnext", {}).get("version"), "frappe_version": v.get("frappe", {}).get("version"),
           "rows": ledger}
    (ROOT / "runs" / "erp").mkdir(parents=True, exist_ok=True)
    (ROOT / "runs" / "erp" / "ledger.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
