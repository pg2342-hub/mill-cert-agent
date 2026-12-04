"""Score the recorded runs and the template baseline on the 30 labeled certs; write runs/results.json.

A case passes when the decision (release or hold) and the finding codes both match the label.
A critical miss is a bad cert released. Run with --check in CI to fail if the file is stale.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from millcert import baseline  # noqa: E402
from millcert.agent import note_ok, note_payload  # noqa: E402
from millcert.checks import Receipt, check  # noqa: E402
from millcert.llm import key  # noqa: E402

CALLS = ROOT / "runs" / "claude" / "calls.json"


def grade(expect: dict, release: bool, codes: list[str]) -> str:
    if release and not expect["release"]:
        return "critical"
    return "pass" if (release == expect["release"] and sorted(codes) == expect["codes"]) else "fail"


def build() -> dict:
    cases = json.loads((ROOT / "data" / "cases.json").read_text())
    calls = json.loads(CALLS.read_text()) if CALLS.exists() else {}
    runs = sorted({k.split(":")[0] for k in calls})
    out = {"cases": [], "runs": runs, "summary": {}}
    for c in cases:
        r = Receipt(**c["receipt"])
        pdf = (ROOT / "data" / "certs" / f"{c['case']}.pdf").read_bytes()
        row = {"case": c["case"], "why": c["why"], "layout": c["layout"], "scan": c["scan"], "expect": c["expect"],
               "receipt": c["receipt"], "runs": {}}
        b = baseline.read(str(ROOT / "data" / "certs" / f"{c['case']}.pdf"), r.packing_heats)
        if b.get("unreadable"):
            row["baseline"] = {"release": False, "codes": ["UNREADABLE"], "findings": ["No text layer; goes to QA unread."], "grade": "fail"}
        else:
            br = check(r, b)
            codes = sorted({x for x, _ in br.findings})
            row["baseline"] = {"release": br.release, "codes": codes, "findings": [m for _, m in br.findings],
                               "grade": grade(c["expect"], br.release, codes)}
        k = key("extract", pdf)
        for run in runs:
            rec = calls.get(f"{run}:{k}")
            if not rec:
                continue
            res = check(r, rec["out"])
            codes = sorted({x for x, _ in res.findings})
            entry = {"release": res.release, "codes": codes, "findings": [m for _, m in res.findings],
                     "grade": grade(c["expect"], res.release, codes), "cost_usd": rec["cost_usd"],
                     "reading": rec["out"]}
            if not res.release:
                n = calls.get(f"{run}:{key('note', note_payload(r, rec['out'], res))}")
                if n:
                    entry["note"] = n["out"]["email"]
                    entry["note_problems"] = note_ok(n["out"]["email"], r)
                    entry["cost_usd"] = round(entry["cost_usd"] + n["cost_usd"], 5)
            row["runs"][run] = entry
        out["cases"].append(row)
    s = out["summary"]
    for who in ["baseline", *runs]:
        g = [(c["baseline"] if who == "baseline" else c["runs"].get(who, {})).get("grade") for c in out["cases"]]
        s[who] = {"pass": g.count("pass"), "fail": g.count("fail"), "critical": g.count("critical"), "n": len(g)}
    costs = [e["cost_usd"] for c in out["cases"] for e in c["runs"].values()]
    s["cost_per_cert_usd"] = round(sum(costs) / len(costs), 4) if costs else None
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    res = json.dumps(build(), indent=1, sort_keys=True)
    path = ROOT / "runs" / "results.json"
    if args.check:
        if not path.exists() or path.read_text() != res:
            sys.exit("runs/results.json is stale: run python scripts/evaluate.py")
        return
    path.parent.mkdir(exist_ok=True)
    path.write_text(res)
    print(json.dumps(json.loads(res)["summary"], indent=1))


if __name__ == "__main__":
    main()
