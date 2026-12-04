"""The ERP side. The agent only ever does four things in the ERP:

1. read the open purchase receipt (what the PO ordered, what the packing list says arrived),
2. attach the cert and log a Quality Inspection with every reading it checked,
3. release: submit the receipt so the plate becomes available stock,
4. hold: leave the receipt in draft, comment the findings, and assign it to QA.

ERPNextClient talks to a real ERPNext site over its REST API. FakeERP keeps the same interface in
memory for unit tests.
"""

from __future__ import annotations

import json
import os


class FakeERP:
    def __init__(self):
        self.receipts: dict[str, dict] = {}
        self.inspections: list[dict] = []
        self.comments: list[dict] = []
        self.todos: list[dict] = []
        self.files: list[str] = []

    def open_receipt(self, receipt) -> str:
        name = receipt.receipt_id
        self.receipts[name] = {"docstatus": 0, "receipt": receipt}
        return name

    def attach(self, receipt_name: str, filename: str, data: bytes) -> None:
        self.files.append(f"{receipt_name}/{filename}")

    def inspect(self, receipt_name, receipt, readings: list[dict], accepted: bool, remarks: str) -> str:
        qi = f"QI-{len(self.inspections) + 1:04d}"
        self.inspections.append({"name": qi, "receipt": receipt_name, "readings": readings,
                                 "status": "Accepted" if accepted else "Rejected", "remarks": remarks})
        self.receipts[receipt_name]["qi"] = qi
        return qi

    def release(self, receipt_name: str) -> None:
        r = self.receipts[receipt_name]
        qi = next(i for i in self.inspections if i["name"] == r.get("qi"))
        if qi["status"] != "Accepted":
            raise RuntimeError("Quality Inspection rejected; receipt cannot be submitted")
        r["docstatus"] = 1

    def hold(self, receipt_name: str, comment: str, assign_to: str) -> None:
        self.comments.append({"receipt": receipt_name, "text": comment})
        self.todos.append({"receipt": receipt_name, "assigned_to": assign_to})


class ERPNextClient:
    """Minimal ERPNext REST client (Frappe /api/resource and /api/method)."""

    def __init__(self, url: str | None = None, user: str = "Administrator", password: str | None = None):
        import requests

        self.url = (url or os.environ.get("ERP_URL", "http://localhost:8080")).rstrip("/")
        self.s = requests.Session()
        r = self.s.post(f"{self.url}/api/method/login",
                        data={"usr": user, "pwd": password or os.environ.get("ERP_PASSWORD", "admin")}, timeout=60)
        r.raise_for_status()

    # generic helpers
    def get(self, doctype: str, name: str) -> dict:
        r = self.s.get(f"{self.url}/api/resource/{doctype}/{name}", timeout=60)
        r.raise_for_status()
        return r.json()["data"]

    def list(self, doctype: str, filters: dict | None = None, fields: list | None = None) -> list:
        r = self.s.get(f"{self.url}/api/resource/{doctype}",
                       params={"filters": json.dumps(filters or {}), "fields": json.dumps(fields or ["name"]),
                               "limit_page_length": 500}, timeout=60)
        r.raise_for_status()
        return r.json()["data"]

    def insert(self, doctype: str, doc: dict) -> dict:
        r = self.s.post(f"{self.url}/api/resource/{doctype}", json=doc, timeout=120)
        if not r.ok:
            raise RuntimeError(f"insert {doctype} failed: {r.status_code} {r.text[:600]}")
        return r.json()["data"]

    def update(self, doctype: str, name: str, fields: dict) -> dict:
        r = self.s.put(f"{self.url}/api/resource/{doctype}/{name}", json=fields, timeout=120)
        if not r.ok:
            raise RuntimeError(f"update {doctype} {name} failed: {r.status_code} {r.text[:600]}")
        return r.json()["data"]

    def submit(self, doctype: str, name: str) -> dict:
        doc = self.get(doctype, name)
        r = self.s.post(f"{self.url}/api/method/frappe.client.submit", json={"doc": doc}, timeout=120)
        if not r.ok:
            raise RuntimeError(f"submit {doctype} {name} refused: {r.status_code} {r.text[:600]}")
        return r.json()["message"]

    def call(self, method: str, **kw) -> dict:
        r = self.s.post(f"{self.url}/api/method/{method}", json=kw, timeout=300)
        if not r.ok:
            raise RuntimeError(f"{method} failed: {r.status_code} {r.text[:800]}")
        return r.json().get("message")

    # the agent's four actions
    def open_receipt(self, receipt) -> str:
        rows = self.list("Purchase Receipt", {"supplier_delivery_note": receipt.receipt_id, "docstatus": 0})
        if not rows:
            raise LookupError(f"no open purchase receipt for {receipt.receipt_id}")
        return rows[0]["name"]

    def attach(self, receipt_name: str, filename: str, data: bytes) -> None:
        import base64

        self.call("frappe.client.attach_file", filename=filename, filedata=base64.b64encode(data).decode(),
                  doctype="Purchase Receipt", docname=receipt_name, is_private=1, decode_base64=1)

    def inspect(self, receipt_name, receipt, readings: list[dict], accepted: bool, remarks: str) -> str:
        pr = self.get("Purchase Receipt", receipt_name)
        item = pr["items"][0]
        qi = self.insert("Quality Inspection", {
            "inspection_type": "Incoming", "reference_type": "Purchase Receipt", "reference_name": receipt_name,
            "item_code": item["item_code"], "sample_size": 1, "inspected_by": "Administrator",
            "manual_inspection": 1, "status": "Accepted" if accepted else "Rejected",
            "remarks": remarks[:2000],
            "readings": [{"specification": r["parameter"], "manual_inspection": 1, "numeric": 0,
                          "reading_value": str(r["value"]), "status": r["status"]} for r in readings],
        })
        self.submit("Quality Inspection", qi["name"])
        self.s.post(f"{self.url}/api/method/frappe.client.set_value",
                    json={"doctype": "Purchase Receipt Item", "name": item["name"],
                          "fieldname": "quality_inspection", "value": qi["name"]}, timeout=60).raise_for_status()
        return qi["name"]

    def release(self, receipt_name: str) -> None:
        self.submit("Purchase Receipt", receipt_name)

    def hold(self, receipt_name: str, comment: str, assign_to: str) -> None:
        self.insert("Comment", {"comment_type": "Comment", "reference_doctype": "Purchase Receipt",
                                "reference_name": receipt_name, "content": comment})
        self.call("frappe.desk.form.assign_to.add", doctype="Purchase Receipt", name=receipt_name,
                  assign_to=[assign_to], description="Mill cert hold: review findings and the draft note to the mill.")
