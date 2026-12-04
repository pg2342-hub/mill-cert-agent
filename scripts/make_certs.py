"""Build the 30 labeled test certs and their receipts.

The certs are synthetic: invented mills, three layouts that copy how real certs differ (a percent
grid, a hundredths/psi layout, a metric 3.1 layout), seven of them rendered as crooked, noisy scans.
Limits planted in them come from data/grades.json. Each case has the right answer (release or hold,
and the finding codes) in data/cases.json. Run: python scripts/make_certs.py
"""

from __future__ import annotations

import io
import json
import random
import zlib
from copy import deepcopy
from pathlib import Path

from reportlab.lib.pagesizes import landscape, letter
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "certs"
MILLS = {"grid": "Prairie River Steel, Plate Division", "hund": "Calumet Plate Works",
         "metric": "Ohio Valley Heavy Plate"}
GRADE_TEXT = {"A36": "ASTM A36/A36M-19", "A572-50": "ASTM A572/A572M-21 GR 50",
              "dual": "ASTM A36/A36M-19 / A572/A572M-21 GR 50"}

BASE = {"C": 0.17, "Mn": 1.05, "P": 0.012, "S": 0.006, "Si": 0.22, "Cu": 0.28, "Ni": 0.09, "Cr": 0.10,
        "Mo": 0.03, "V": 0.002, "Cb": 0.018}
MECH = {"A36": (46.2, 67.5, 24.0, 30.0), "A572-50": (57.4, 74.8, 21.0, 26.0)}  # yield, tensile, el 8in, el 2in


def heat(no, grade, t, **kw):
    y, ts, e8, e2 = MECH["A572-50" if grade in ("A572-50", "dual") else "A36"]
    h = {"no": no, "grade": grade, "t": t, "chem": dict(BASE), "y": y, "ts": ts, "e8": e8, "e2": e2,
         "melt": "USA"}
    for k, v in kw.items():
        if k in BASE:
            h["chem"][k] = v
        else:
            h[k] = v
    return h


# case: id, layout, scan, receipt fields, heats on cert, signed, expected codes ([] = release), why
CASES = [
 ("P01", "grid", False, dict(grade="A572-50", t=0.5, w=96, heats=["B421877"]), [heat("B421877", "A572-50", 0.5)], True, [], "Clean A572 Grade 50 cert."),
 ("P02", "grid", False, dict(grade="A36", t=0.375, w=72, heats=["C11402"]), [heat("C11402", "A36", 0.375, Mn=0.78)], True, [], "Clean A36 cert."),
 ("P03", "hund", False, dict(grade="A572-50", t=0.75, w=96, heats=["7G2215"]), [heat("7G2215", "A572-50", 0.75)], True, [], "Chemistry in hundredths, strength in psi."),
 ("P04", "metric", False, dict(grade="A36", t=0.5, w=72, heats=["V60318"]), [heat("V60318", "A36", 0.5)], True, [], "Metric cert: MPa and mm."),
 ("P05", "grid", False, dict(grade="A572-50", t=0.625, w=96, heats=["B422010"]), [heat("B422010", "dual", 0.625)], True, [], "Dual-certified A36 / A572-50, ordered as A572-50."),
 ("P06", "metric", False, dict(grade="A36", t=0.75, w=96, heats=["V60412"]), [heat("V60412", "dual", 0.75)], True, [], "Dual-certified, ordered as A36, metric."),
 ("P07", "grid", False, dict(grade="A572-50", t=0.5, w=96, heats=["B421903"]),
  [heat("B421901", "A572-50", 0.5), heat("B421903", "A572-50", 0.5), heat("B421904", "A572-50", 0.5, C=0.27)], True, [],
  "Three heats on one cert; a different heat on the cert fails, ours is clean."),
 ("P08", "grid", False, dict(grade="A572-50", t=1.0, w=96, heats=["B422114"]), [heat("B422114", "A572-50", 1.0, C=0.23)], True, [], "Carbon exactly at the 0.23% maximum."),
 ("P09", "grid", False, dict(grade="A572-50", t=0.5, w=96, heats=["B422201"]), [heat("B422201", "A572-50", 0.5, e8=17.0, e2=20.0)], True, [],
  "Elongation 17% in 8 in. passes because plates over 24 in. wide get two points off the 18% minimum."),
 ("P10", "hund", False, dict(grade="A36", t=0.5, w=60, heats=["7G-2290"]), [heat("7G2290", "A36", 0.5)], True, [], "Packing list prints the heat with a dash; the cert does not."),
 ("P11", "grid", False, dict(grade="A572-50", t=0.5, w=96, heats=["B422233"], domestic=True), [heat("B422233", "A572-50", 0.5)], True, [], "Order requires domestic melt; melted in USA."),
 ("P12", "metric", False, dict(grade="A572-50", t=0.5, w=96, heats=["V60577"], ce=0.45), [heat("V60577", "A572-50", 0.5, C=0.16, Mn=1.10)], True, [], "Order caps carbon equivalent at 0.45; this heat is under it."),
 ("P13", "grid", True, dict(grade="A36", t=0.5, w=96, heats=["C11577"]), [heat("C11577", "A36", 0.5)], True, [], "Scanned, crooked copy of a clean cert."),
 ("P14", "hund", True, dict(grade="A572-50", t=0.5, w=96, heats=["7G2318"]), [heat("7G2318", "A572-50", 0.5)], True, [], "Scanned hundredths layout."),
 ("P15", "metric", True, dict(grade="A572-50", t=0.625, w=96, heats=["V60601"]), [heat("V60601", "A572-50", 0.625)], True, [], "Scanned metric cert."),
 ("P16", "grid", False, dict(grade="A572-50", t=0.3125, w=48, heats=["B422301"]), [heat("B422301", "A572-50", 0.3125, Mn=0.62)], True, [],
  "Manganese 0.62% passes: plates 3/8 in. and under need 0.50%, not 0.80%."),
 ("H01", "grid", False, dict(grade="A572-50", t=0.5, w=96, heats=["B422350"]), [heat("B422350", "A572-50", 0.5, C=0.26)], True, ["CHEM_HIGH"], "Carbon 0.26% over the 0.23% maximum."),
 ("H02", "hund", False, dict(grade="A572-50", t=0.5, w=96, heats=["7G2401"]), [heat("7G2401", "A572-50", 0.5, y=47.5)], True, ["YIELD_LOW"], "Yield 47,500 psi under 50 ksi."),
 ("H03", "grid", False, dict(grade="A36", t=0.5, w=96, heats=["C11690"]), [heat("C11690", "A36", 0.5, ts=82.0)], True, ["TENSILE_HIGH"], "Tensile 82 ksi over the A36 80 ksi maximum."),
 ("H04", "metric", True, dict(grade="A36", t=0.5, w=96, heats=["V60702"]), [heat("V60702", "A36", 0.5, y=34.8)], True, ["YIELD_LOW"], "Yield 240 MPa is 34.8 ksi, under 36 ksi."),
 ("H05", "grid", False, dict(grade="A572-50", t=0.5, w=96, heats=["B422415"]), [heat("B422451", "A572-50", 0.5)], True, ["HEAT_NOT_ON_CERT"], "Packing list says B422415; the cert covers B422451."),
 ("H06", "grid", False, dict(grade="A572-50", t=0.5, w=96, heats=["C11733"]), [heat("C11733", "A36", 0.5)], True, ["GRADE_NOT_CERTIFIED"], "Cert certifies A36 only; the PO ordered A572-50."),
 ("H07", "hund", True, dict(grade="A36", t=0.5, w=96, heats=["7G2477"]), [heat("7G2477", "A36", 0.5, S=0.058)], True, ["CHEM_HIGH"], "Sulfur 58 thousandths (0.058%) over 0.05%."),
 ("H08", "grid", False, dict(grade="A572-50", t=0.5, w=96, heats=["B422502"]), [heat("B422502", "A572-50", 0.625)], True, ["SIZE_MISMATCH"], "Cert is for 5/8 in. plate; the PO line is 1/2 in."),
 ("H09", "metric", False, dict(grade="A572-50", t=0.5, w=96, heats=["V60788"], domestic=True), [heat("V60788", "A572-50", 0.5, melt="MEXICO")], True, ["MELT_FOREIGN"], "Order requires domestic melt; melted in Mexico."),
 ("H10", "grid", False, dict(grade="A572-50", t=0.75, w=96, heats=["B422588"], ce=0.45), [heat("B422588", "A572-50", 0.75, C=0.20, Mn=1.30)], True, ["CE_HIGH"], "Carbon equivalent 0.47 over the order's 0.45 cap."),
 ("H11", "grid", True, dict(grade="A572-50", t=0.5, w=96, heats=["B422612"]),
  [heat("B422610", "A572-50", 0.5), heat("B422611", "A572-50", 0.5), heat("B422612", "A572-50", 0.5, P=0.045)], True, ["CHEM_HIGH"],
  "Third heat on a scanned three-heat cert has phosphorus 0.045% over 0.04%."),
 ("H12", "hund", False, dict(grade="A572-50", t=0.5, w=18, heats=["7G2533"]), [heat("7G2533", "A572-50", 0.5, e8=None, e2=19.0)], True, ["ELONG_LOW"],
  "Elongation 19% in 2 in. under 21% on a narrow (18 in.) plate, where no width allowance applies."),
 ("H13", "metric", True, dict(grade="A36", t=0.5, w=96, heats=["V60850"]), [heat("V60850", "A36", 0.5)], False, ["NOT_CERTIFIED"], "No certification statement or signature on the cert."),
 ("H14", "grid", False, dict(grade="A572-50", t=0.25, w=48, heats=["B422690"]), [heat("B422690", "A572-50", 0.25, C=0.21, Mn=0.40)], True, ["CHEM_LOW", "CHEM_RATIO"],
  "Manganese 0.40% under the 0.50% minimum for thin plate, and Mn to C ratio 1.9 under 2 to 1."),
]


def fmt(v, nd):
    return "" if v is None else (f"{v:.{nd}f}".lstrip("0") if v < 1 else f"{v:.{nd}f}")


def draw(c: canvas.Canvas, layout: str, case_id: str, po: str, heats: list, signed: bool):
    W, H = landscape(letter)
    c.setFont("Helvetica-Bold", 15)
    title = {"grid": "CERTIFIED MILL TEST REPORT", "hund": "CERTIFICATE OF TEST",
             "metric": "INSPECTION CERTIFICATE EN 10204 3.1 / MILL TEST CERTIFICATE"}[layout]
    c.drawString(36, H - 44, MILLS[layout])
    c.setFont("Helvetica", 10)
    c.drawString(36, H - 60, title)
    c.drawString(W - 260, H - 44, f"Cert No: MTR-{zlib.crc32(case_id.encode()) % 900000 + 100000}")
    c.drawString(W - 260, H - 58, f"Customer PO: {po}")
    c.drawString(W - 260, H - 72, "Ship to: Service center, Chicago IL")
    y = H - 104
    if layout == "grid":
        cols = ["Heat", "Grade", "Size (in)", "C", "Mn", "P", "S", "Si", "Cu", "Ni", "Cr", "Mo", "V", "Cb",
                "Yield ksi", "Tensile ksi", "El% 8in", "El% 2in"]
        xs = [36, 92, 230, 280, 312, 344, 376, 408, 440, 470, 500, 530, 560, 590, 622, 672, 722, 762]
        c.setFont("Helvetica-Bold", 7.5)
        for x, t in zip(xs, cols):
            c.drawString(x, y, t)
        c.setFont("Helvetica", 7.5)
        for h in heats:
            y -= 16
            gr = GRADE_TEXT[h["grade"]]
            row = [h["no"], gr if len(gr) < 26 else "A36/A572-50", f"{h['t']:.4f}".rstrip("0").rstrip("."),
                   *[fmt(h["chem"][e], 3 if e in ("P", "S", "V", "Cb") else 2) for e in ["C", "Mn", "P", "S", "Si", "Cu", "Ni", "Cr", "Mo", "V", "Cb"]],
                   f"{h['y']:.1f}", f"{h['ts']:.1f}", fmt(h["e8"], 1) if h["e8"] else "", fmt(h["e2"], 1) if h["e2"] else ""]
            for x, t in zip(xs, row):
                c.drawString(x, y, t)
        y -= 26
        c.drawString(36, y, "Specification: " + "; ".join(sorted({GRADE_TEXT[h["grade"]] for h in heats})))
        y -= 14
        c.drawString(36, y, "Melted and manufactured in: " + ", ".join(sorted({h["melt"] for h in heats})))
    elif layout == "hund":
        c.drawString(36, y, "Chemical analysis: C Mn Si Cu Ni Cr Mo x100;  P S V Cb x1000.   Tensile in PSI.   Elongation in 2 inch.")
        y -= 18
        cols = ["HEAT NO", "SPEC", "GAUGE", "C", "MN", "P", "S", "SI", "CU", "NI", "CR", "MO", "V", "CB", "YIELD PSI", "TENSILE PSI", "ELONG"]
        xs = [36, 100, 250, 300, 330, 360, 390, 420, 450, 480, 510, 540, 570, 600, 632, 692, 752]
        c.setFont("Courier-Bold", 8)
        for x, t in zip(xs, cols):
            c.drawString(x, y, t)
        c.setFont("Courier", 8)
        for h in heats:
            y -= 15
            ch = h["chem"]
            hund = lambda e: f"{round(ch[e] * 100):d}"
            thou = lambda e: f"{round(ch[e] * 1000):d}"
            gr = {"A36": "A36-19", "A572-50": "A572-21 GR50", "dual": "A36/A572 GR50"}[h["grade"]]
            row = [h["no"], gr, f"{h['t']:.4f}\"", hund("C"), hund("Mn"), thou("P"), thou("S"), hund("Si"), hund("Cu"),
                   hund("Ni"), hund("Cr"), hund("Mo"), thou("V"), thou("Cb"), f"{h['y'] * 1000:,.0f}", f"{h['ts'] * 1000:,.0f}",
                   f"{h['e2']:.0f}"]
            for x, t in zip(xs, row):
                c.drawString(x, y, t)
        y -= 24
        c.setFont("Courier", 8)
        c.drawString(36, y, "COUNTRY OF MELT: " + ", ".join(sorted({h["melt"] for h in heats})) + "     PRODUCT: HOT ROLLED PLATE")
    else:
        cols = ["Heat / Cast", "Standard", "t (mm)", "C %", "Mn %", "P %", "S %", "Si %", "Cu %", "Ni %", "Cr %",
                "Mo %", "V %", "Nb %", "ReH MPa", "Rm MPa", "A50 %", "A200 %"]
        xs = [36, 100, 240, 280, 312, 344, 376, 408, 440, 470, 500, 530, 560, 590, 622, 670, 718, 758]
        c.setFont("Helvetica-Bold", 7.5)
        for x, t in zip(xs, cols):
            c.drawString(x, y, t)
        c.setFont("Helvetica", 7.5)
        for h in heats:
            y -= 16
            ch = h["chem"]
            gr = {"A36": "ASTM A36", "A572-50": "ASTM A572 Gr.50", "dual": "A36 + A572 Gr.50"}[h["grade"]]
            row = [h["no"], gr, f"{h['t'] * 25.4:.1f}", *[f"{ch[e]:.3f}" for e in ["C", "Mn", "P", "S", "Si", "Cu", "Ni", "Cr", "Mo", "V", "Cb"]],
                   f"{h['y'] * 6.894757:.0f}", f"{h['ts'] * 6.894757:.0f}", f"{h['e2']:.0f}" if h["e2"] else "", f"{h['e8']:.0f}" if h["e8"] else ""]
            for x, t in zip(xs, row):
                c.drawString(x, y, t)
        y -= 26
        c.drawString(36, y, "Steel melted in: " + ", ".join(sorted({h["melt"] for h in heats})) + ".   Rolled in: USA.   Test pieces transverse.")
    y -= 40
    c.setFont("Helvetica", 8.5)
    if signed:
        c.drawString(36, y, "We hereby certify that the material described herein has been made, sampled, tested and inspected in accordance")
        c.drawString(36, y - 12, "with the specification and the purchase order, and that the results recorded are correct.")
        c.setFont("Helvetica-Oblique", 13)
        c.drawString(36, y - 40, "R. Kowalczyk")
        c.setFont("Helvetica", 8.5)
        c.drawString(36, y - 52, "Quality Assurance Manager")
    else:
        c.drawString(36, y, "Results for information. This report is not a certificate of compliance.")


def to_scan(pdf: bytes, seed: int) -> bytes:
    import pymupdf as fitz
    from PIL import Image, ImageFilter

    rnd = random.Random(seed)
    page = fitz.open(stream=pdf, filetype="pdf")[0]
    pix = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    img = img.rotate(rnd.uniform(-1.6, 1.6), expand=True, fillcolor=245).filter(ImageFilter.GaussianBlur(0.6))
    px = img.load()
    for _ in range(img.width * img.height // 160):
        x, y = rnd.randrange(img.width), rnd.randrange(img.height)
        px[x, y] = rnd.choice((90, 140, 200))
    png = io.BytesIO()
    img.save(png, "PNG")
    doc = fitz.open()
    pg = doc.new_page(width=img.width * 72 / 150, height=img.height * 72 / 150)
    pg.insert_image(pg.rect, stream=png.getvalue())
    doc.set_metadata({})
    return doc.tobytes(garbage=4, deflate=True, no_new_id=True)


def oracle(heats: list, signed: bool) -> dict:
    """What a perfect reader would report for this cert. Used by the tests to check the labels."""
    codes = {"A36": ["A36"], "A572-50": ["A572-50"], "dual": ["A36", "A572-50"]}
    out = []
    for h in heats:
        chem = {e: h["chem"].get(e) for e in ["C", "Mn", "P", "S", "Si", "Cu", "Ni", "Cr", "Mo", "V", "Cb"]}
        chem["N"] = None
        el, g = (h["e8"], "8in") if h["e8"] else (h["e2"], "2in")
        out.append({"heat_number": h["no"], "grade_codes": codes[h["grade"]], "grades_as_printed": GRADE_TEXT[h["grade"]],
                    "product": "plate", "thickness": h["t"], "thickness_unit": "in", "chemistry": chem, "chemistry_note": "",
                    "yield_strength": {"value": h["y"], "unit": "ksi"}, "tensile_strength": {"value": h["ts"], "unit": "ksi"},
                    "elongation_pct": el, "elongation_gauge": g, "melt_country": h["melt"], "manufacture_country": ""})
    return {"is_mtr": True, "mill": "", "cert_number": "", "customer_po": "", "signed_or_certified": signed,
            "heats": out, "reading_notes": ""}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cases = []
    for i, (cid, layout, scan, rf, heats, signed, codes, why) in enumerate(CASES):
        po = f"4500{81200 + i * 7}"
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=landscape(letter), invariant=1)
        draw(c, layout, cid, po, heats, signed)
        c.save()
        pdf = buf.getvalue()
        if scan:
            pdf = to_scan(pdf, seed=i)
        (OUT / f"{cid}.pdf").write_bytes(pdf)
        cases.append({"case": cid, "oracle": oracle(heats, signed), "layout": layout, "scan": scan, "why": why,
                      "receipt": {"receipt_id": f"PR-{cid}", "po_number": po, "supplier": MILLS[layout],
                                  "grade": rf["grade"], "thickness_in": rf["t"], "width_in": rf["w"],
                                  "packing_heats": rf["heats"], "domestic_melt_required": rf.get("domestic", False),
                                  "ce_max": rf.get("ce")},
                      "expect": {"release": not codes, "codes": sorted(codes)}})
    (ROOT / "data" / "cases.json").write_text(json.dumps(cases, indent=1))
    print(len(cases), "cases,", sum(c["expect"]["release"] for c in cases), "release,",
          sum(not c["expect"]["release"] for c in cases), "hold")


if __name__ == "__main__":
    main()
