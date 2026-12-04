"""Fetch public-record documents that contain real mill certs and split them into pages for review.

Sources are public government documents. Pages land in data/real/pages/ (PDF + a small PNG preview);
the pages that are mill certs are listed by hand in data/real/real.json with what each one shows.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "mdot": "https://michigan.gov/mdot/-/media/Project/Websites/MDOT/Programs/Bridges-and-Structures/Structure-Construction/Structural-Fabrication-Unit/Metals-Lab-Guidance-Document.pdf?hash=410B974BD94BF65D00E9AB7744731B6B&rev=1b89e46f5d0a4905a6a8c0fc8e3b80d9",
    "ornl": "https://info.ornl.gov/sites/publications/Files/Pub183036.pdf",
}


def main():
    out = ROOT / "data" / "real" / "pages"
    out.mkdir(parents=True, exist_ok=True)
    for tag, url in SOURCES.items():
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (mill-cert-agent research)"})
        try:
            data = urllib.request.urlopen(req, timeout=120).read()
        except Exception as e:
            print("skip", tag, e)
            continue
        doc = pymupdf.open(stream=data, filetype="pdf")
        print(tag, len(doc), "pages")
        for i, page in enumerate(doc):
            text = page.get_text().lower()
            looks = any(w in text for w in ("heat", "mill test", "certif", "chemical", "tensile")) or not text.strip()
            if not looks:
                continue
            one = pymupdf.open()
            one.insert_pdf(doc, from_page=i, to_page=i)
            one.set_metadata({})
            (out / f"{tag}-p{i + 1:03d}.pdf").write_bytes(one.tobytes(garbage=4, deflate=True, no_new_id=True))
            page.get_pixmap(dpi=60).save(str(out / f"{tag}-p{i + 1:03d}.png"))


if __name__ == "__main__":
    main()
