"""Baseline: a template parser, the way cert capture is often done today.

It reads the PDF text layer (pdftotext -layout) with one template per known cert layout, and matches
the packing-list heat exactly as typed. A scanned cert has no text layer, so it goes to QA unread.
The same code checks (checks.py) then run on whatever it read.
"""

from __future__ import annotations

import re
import subprocess

EL = ["C", "Mn", "P", "S", "Si", "Cu", "Ni", "Cr", "Mo", "V", "Cb"]
GRADE = {"A36/A572-50": ["A36", "A572-50"], "A36/A572 GR50": ["A36", "A572-50"], "A36 + A572 Gr.50": ["A36", "A572-50"],
         "ASTM A36/A36M-19": ["A36"], "A36-19": ["A36"], "ASTM A36": ["A36"],
         "ASTM A572/A572M-21 GR 50": ["A572-50"], "A572-21 GR50": ["A572-50"], "ASTM A572 Gr.50": ["A572-50"]}


def text_of(pdf_path: str) -> str:
    return subprocess.run(["pdftotext", "-layout", pdf_path, "-"], capture_output=True, text=True).stdout


def read(pdf_path: str, packing_heats: list[str]) -> dict:
    txt = text_of(pdf_path)
    if len(txt.strip()) < 40:
        return {"is_mtr": True, "unreadable": True, "heats": [], "signed_or_certified": False}
    signed = "hereby certify" in txt.lower()
    melt = re.search(r"(?:melted(?: and manufactured)? in|COUNTRY OF MELT):?\s*([A-Za-z ]+?)(?:[.,]|\s{2,}|$)", txt, re.I | re.M)
    heats = []
    for line in txt.splitlines():
        parts = line.split()
        if not parts or parts[0] not in packing_heats:  # exact match only, as a lookup table would
            continue
        h = parse_row(line, parts, txt)
        if h:
            h["melt_country"] = melt.group(1).strip() if melt else ""
            heats.append(h)
    return {"is_mtr": True, "mill": "", "cert_number": "", "customer_po": "", "signed_or_certified": signed,
            "heats": heats, "reading_notes": ""}


def grade_codes(line: str) -> tuple[list[str], str]:
    for k in sorted(GRADE, key=len, reverse=True):
        if k in line:
            return GRADE[k], k
    return ["OTHER"], ""


def parse_row(line: str, parts: list[str], txt: str) -> dict | None:
    codes, printed = grade_codes(line)
    rest = line.split(printed, 1)[1].split() if printed else parts[2:]
    nums = [float(x.replace(",", "").replace('"', "")) for x in rest if re.fullmatch(r'[\d.,]+"?', x)]
    try:
        if "x100" in txt:  # hundredths layout: gauge, 11 chem, yield psi, tensile psi, elong 2in
            t, chem, y, ts, el = nums[0], nums[1:12], nums[12], nums[13], nums[14]
            scale = [100 if e in ("C", "Mn", "Si", "Cu", "Ni", "Cr", "Mo") else 1000 for e in EL]
            chem = [v / s for v, s in zip(chem, scale)]
            return mk(codes, printed, t, "in", chem, y, "psi", ts, "psi", el, "2in", parts[0])
        if "ReH" in txt:  # metric layout: t mm, 11 chem, ReH, Rm, A50, A200
            t, chem, y, ts = nums[0], nums[1:12], nums[12], nums[13]
            el, g = (nums[14], "50mm") if len(nums) > 14 else (None, "unknown")
            return mk(codes, printed, t, "mm", chem, y, "MPa", ts, "MPa", el, g, parts[0])
        t, chem, y, ts = nums[0], nums[1:12], nums[12], nums[13]  # percent grid: size, 11 chem, ksi, el 8in, el 2in
        el, g = (nums[14], "8in") if len(nums) > 14 else (None, "unknown")
        return mk(codes, printed, t, "in", chem, y, "ksi", ts, "ksi", el, g, parts[0])
    except IndexError:
        return None


def mk(codes, printed, t, tu, chem, y, yu, ts, tsu, el, g, heat_no):
    c = dict(zip(EL, chem))
    c["N"] = None
    return {"heat_number": heat_no, "grade_codes": codes, "grades_as_printed": printed, "product": "plate",
            "thickness": t, "thickness_unit": tu, "chemistry": c, "chemistry_note": "",
            "yield_strength": {"value": y, "unit": yu}, "tensile_strength": {"value": ts, "unit": tsu},
            "elongation_pct": el, "elongation_gauge": g, "manufacture_country": ""}
