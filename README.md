# mill-cert-agent

[![ci](https://github.com/pg2342-hub/mill-cert-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/pg2342-hub/mill-cert-agent/actions/workflows/ci.yml)

Checks steel mill test reports against grade and PO limits inside an ERP and holds receipts that miss.

**Demo page:** https://pranavgudise.dev/mill-cert-agent/

When plate arrives at a metals service center, someone on the receiving desk reads the mill's test report and checks it against the grade and the purchase order before the plate can be sold. Certs arrive as PDFs from many mills, in different layouts, often as scans. This agent does that check inside the ERP:

1. **Claude reads the cert** (PDF or scan) and reports every heat with its chemistry, strength, elongation, size and melt country, in the units printed. It never decides anything.
2. **Code checks the reading** against the grade limits (`data/grades.json`, with sources) and the PO line: heat match, grade coverage (dual certs count), size, chemistry including the Mn to C ratio, strength with unit conversion, elongation with the wide-plate allowance, carbon equivalent caps and domestic melt.
3. **ERPNext acts:** the cert is attached and a Quality Inspection logs each reading. A clean cert releases the receipt into stock. Any finding rejects the inspection, so ERPNext itself refuses to post the receipt; the agent comments the findings, assigns the receipt to QA and drafts the note to the mill for a person to send.

## Results

| | Right decisions (30 labeled certs) | Bad certs released |
|---|---|---|
| Claude reads, code checks (3 runs) | 30, 30, 30 | 0 |
| Template parser baseline | 22 | 0 (the 7 scans go to QA unread) |

- About $0.014 per cert, including the drafted note to the mill, through the Message Batches API.
- Four real certs from a public Michigan DOT document: every field matched a hand transcription on all three runs. Two documents for heat 362948 disagree on silicon (0.26% and 0.2069%), and the agent flags it.
- ERPNext 16.62 in GitHub Actions: 16 of 16 clean receipts posted, 14 of 14 held receipts rejected at inspection and assigned to QA, and ERPNext refused to post all 14 when tried anyway (`runs/erp/ledger.json`).

## What is in here

| Path | What |
|---|---|
| `millcert/llm.py` | The two Claude jobs (read a cert, draft the note to the mill), structured output, Batches API recorder, replay for CI |
| `millcert/checks.py` | Every release rule, with finding codes |
| `millcert/agent.py` | One receipt end to end |
| `millcert/erp.py` | ERPNext REST client (and an in-memory stand-in for tests) |
| `millcert/baseline.py` | A template parser on the PDF text layer, for comparison |
| `scripts/make_certs.py` | The 30 labeled test certs |
| `erp/run_erp.py` | Seeds a real ERPNext site and runs every receipt through it (`erp.yml`) |

## Run it yourself

```bash
pip install -r requirements.txt
pytest -q                        # rules, labels, agent against the ERP stand-in
python scripts/evaluate.py       # scores recorded runs and the baseline
python scripts/record.py --runs run1   # live run through the Batches API (needs ANTHROPIC_API_KEY)
```

The ERPNext run needs Docker: see `.github/workflows/erp.yml`.

## Data

The 30 test certs are synthetic (invented mills and heats) with defects planted from published limits. Grade limits come from public previews of ASTM A36 and A572 and SSAB's A572 Grade 50 page; a pilot would load the customer's own spec book.
