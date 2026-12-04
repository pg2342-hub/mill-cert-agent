"""Live run: Claude reads every cert through the Message Batches API, then drafts notes for the holds.

    python scripts/record.py --runs run1            # while fixing
    python scripts/record.py --runs run1 run2 run3  # final pass (run1 is reused if already recorded)

Recorded answers go to runs/claude/calls.json. Nothing is re-sent for a run that is already recorded.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from millcert.agent import note_payload  # noqa: E402
from millcert.checks import Receipt, check  # noqa: E402
from millcert.llm import BatchRecorder, extract_params, key, note_params  # noqa: E402


def docs():
    cases = json.loads((ROOT / "data" / "cases.json").read_text())
    for c in cases:
        yield c["case"], (ROOT / "data" / "certs" / f"{c['case']}.pdf").read_bytes(), Receipt(**c["receipt"])
    real = ROOT / "data" / "real" / "real.json"
    if real.exists():
        for d in json.loads(real.read_text()):
            yield d["id"], (ROOT / "data" / "real" / d["file"]).read_bytes(), None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", default=["run1"])
    ap.add_argument("--only", nargs="*", help="case ids to (re)run")
    args = ap.parse_args()
    rec = BatchRecorder()
    items = [d for d in docs() if not args.only or d[0] in args.only]
    for run in args.runs:
        jobs = [("extract", key("extract", pdf), extract_params(pdf), cid) for cid, pdf, _ in items]
        got = rec.run(jobs, run)
        notes = []
        for cid, pdf, r in items:
            k = key("extract", pdf)
            if r is None or k not in got:
                continue
            res = check(r, got[k])
            if not res.release:
                p = note_payload(r, got[k], res)
                notes.append(("note", key("note", p), note_params(p), cid))
        if notes:
            rec.run(notes, run)
        print(run, "recorded", len(got), "readings,", len(notes), "notes")


if __name__ == "__main__":
    main()
