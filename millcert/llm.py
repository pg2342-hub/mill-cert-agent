"""The two jobs Claude does. It never decides release or hold.

1. read a mill test report (a PDF, often a scan) and report what it says, with units as printed,
2. write the note to the mill's quality desk when a receipt is held.

Every answer is checked in code before it is used (see checks.py and agent.py). Live runs go through
the Message Batches API (half price) with the system prompt cached. Each answer is recorded to
runs/claude/calls.json; ReplayLLM serves those recordings so CI and the demo run without an API key.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from pathlib import Path

MODEL = os.environ.get("MILLCERT_MODEL", "claude-opus-5-5")
# Batch prices are half of $4 / $20 per million tokens; cache reads are $0.20 per million, halved too.
PRICE_IN, PRICE_OUT, PRICE_CACHE_READ = 2.0 / 1e6, 10.0 / 1e6, 0.10 / 1e6
RUNS = Path(__file__).resolve().parents[1] / "runs" / "claude"

GRADE_CODES = ["A36", "A572-50", "A992", "A1011-SS33", "OTHER"]
ELEMENTS = ["C", "Mn", "P", "S", "Si", "Cu", "Ni", "Cr", "Mo", "V", "Cb", "N"]

EXTRACT_SYSTEM = """You read steel mill test reports (MTRs, also called mill certs or material test certificates) for the receiving desk of a metals service center. You report what the document says. You do not judge whether the steel passes.

For every heat on the document, report:
- heat_number exactly as printed (keep letters, digits and dashes).
- grade_codes: every grade the heat is certified to, mapped to these codes: A36 (ASTM A36/A36M), A572-50 (ASTM A572/A572M Grade 50), A992 (ASTM A992/A992M), A1011-SS33 (ASTM A1011 SS Grade 33). Use OTHER for any other grade, and put the printed grade text in grades_as_printed. A dual-certified heat ("A36/A572-50") gets both codes.
- product and thickness as printed, with the thickness unit (in or mm). If several sizes share a heat, report the size on the same line as the heat.
- chemistry in weight percent. Mills often print chemistry in hundredths or thousandths of a percent (a column header like "x100" or "x1000", or C printed as 18 meaning 0.18). Convert to percent and say in chemistry_note what you converted. Use null for an element the document does not report.
- yield and tensile strength with the unit printed (ksi, psi or MPa). Do not convert.
- elongation in percent and its gauge length (2in, 8in, 50mm, 200mm, or unknown).
- melt_country and manufacture_country as printed, or "" if absent.

Also report the mill name, the certificate number, the customer PO number printed on the cert (or ""), and whether the document carries a certification statement or signature that the results are correct (signed_or_certified).

If a value is unreadable, use null and say so in reading_notes. Never guess a number. If the document is not a mill test report, set is_mtr to false. If it still prints a heat number with chemistry (a melt letter, for example), report that heat with whatever it prints; otherwise leave heats empty."""

NUM = {"anyOf": [{"type": "number"}, {"type": "null"}]}
STRENGTH = {"type": "object", "additionalProperties": False, "required": ["value", "unit"],
            "properties": {"value": NUM, "unit": {"type": "string", "enum": ["ksi", "psi", "MPa", "unknown"]}}}
HEAT = {
    "type": "object", "additionalProperties": False,
    "required": ["heat_number", "grade_codes", "grades_as_printed", "product", "thickness", "thickness_unit",
                 "chemistry", "chemistry_note", "yield_strength", "tensile_strength", "elongation_pct",
                 "elongation_gauge", "melt_country", "manufacture_country"],
    "properties": {
        "heat_number": {"type": "string"},
        "grade_codes": {"type": "array", "items": {"type": "string", "enum": GRADE_CODES}},
        "grades_as_printed": {"type": "string"},
        "product": {"type": "string"},
        "thickness": NUM,
        "thickness_unit": {"type": "string", "enum": ["in", "mm", "unknown"]},
        "chemistry": {"type": "object", "additionalProperties": False, "required": ELEMENTS,
                      "properties": {e: NUM for e in ELEMENTS}},
        "chemistry_note": {"type": "string"},
        "yield_strength": STRENGTH,
        "tensile_strength": STRENGTH,
        "elongation_pct": NUM,
        "elongation_gauge": {"type": "string", "enum": ["2in", "8in", "50mm", "200mm", "unknown"]},
        "melt_country": {"type": "string"},
        "manufacture_country": {"type": "string"},
    },
}
EXTRACT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["is_mtr", "mill", "cert_number", "customer_po", "signed_or_certified", "heats", "reading_notes"],
    "properties": {
        "is_mtr": {"type": "boolean"},
        "mill": {"type": "string"},
        "cert_number": {"type": "string"},
        "customer_po": {"type": "string"},
        "signed_or_certified": {"type": "boolean"},
        "heats": {"type": "array", "items": HEAT},
        "reading_notes": {"type": "string"},
    },
}

NOTE_SYSTEM = """You write to a steel mill's quality desk for the receiving team of a metals service center. A delivery is on quality hold because its mill test report does not support release. Write one short, polite email (under 150 words, no subject line) asking the mill to send a corrected certificate or to tell us how they want the material handled.

Use only the facts given: the PO number, the heat number, and each finding with the value the cert shows and the requirement it misses. Name every finding. Do not guess at causes, do not threaten returns or charges, and do not mention any customer of ours. Sign it "Receiving Quality". No placeholders in brackets."""

NOTE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["email"],
               "properties": {"email": {"type": "string"}}}


# A prompt or schema change gets new keys, so old recordings are never replayed against a new prompt.
PROMPT_VERSION = {
    "extract": hashlib.sha256((EXTRACT_SYSTEM + json.dumps(EXTRACT_SCHEMA, sort_keys=True)).encode()).hexdigest()[:8],
    "note": hashlib.sha256((NOTE_SYSTEM + json.dumps(NOTE_SCHEMA, sort_keys=True)).encode()).hexdigest()[:8],
}


def key(kind: str, payload: bytes | str) -> str:
    b = payload if isinstance(payload, bytes) else payload.encode()
    return hashlib.sha256(f"{kind}:{PROMPT_VERSION[kind]}".encode() + b"\n" + b).hexdigest()[:16]


def extract_params(pdf: bytes) -> dict:
    return dict(
        model=MODEL, max_tokens=16000,
        system=[{"type": "text", "text": EXTRACT_SYSTEM, "cache_control": {"type": "ephemeral"}}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": EXTRACT_SCHEMA}},
        messages=[{"role": "user", "content": [
            {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                            "data": base64.b64encode(pdf).decode()}},
            {"type": "text", "text": "Report this document."}]}],
    )


def note_params(payload: str) -> dict:
    return dict(
        model=MODEL, max_tokens=4000,
        system=[{"type": "text", "text": NOTE_SYSTEM, "cache_control": {"type": "ephemeral"}}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": NOTE_SCHEMA}},
        messages=[{"role": "user", "content": payload}],
    )


def cost(usage: dict) -> float:
    return (usage.get("input_tokens", 0) * PRICE_IN + usage.get("output_tokens", 0) * PRICE_OUT
            + usage.get("cache_read_input_tokens", 0) * PRICE_CACHE_READ
            + usage.get("cache_creation_input_tokens", 0) * PRICE_IN * 1.25)


class ReplayLLM:
    """Serves recorded answers. A call with no recording raises, so CI never silently runs on made-up output."""

    def __init__(self, run: str = "run1", path: Path = RUNS / "calls.json"):
        self.run = run
        self.calls = json.loads(path.read_text()) if path.exists() else {}

    def _get(self, k: str) -> dict:
        if f"{self.run}:{k}" not in self.calls:
            raise KeyError(f"no recorded call {self.run}:{k}; run scripts/record.py")
        return self.calls[f"{self.run}:{k}"]["out"]

    def extract(self, pdf: bytes) -> dict:
        return self._get(key("extract", pdf))

    def note(self, payload: str) -> dict:
        return self._get(key("note", payload))


class BatchRecorder:
    """Sends every call that has no recording yet as one Message Batch, then records the answers."""

    def __init__(self, path: Path = RUNS / "calls.json"):
        import anthropic

        self.client = anthropic.Anthropic()
        self.path = path
        self.calls = json.loads(path.read_text()) if path.exists() else {}

    def run(self, jobs: list[tuple[str, str, dict, str]], run_tag: str) -> dict:
        """jobs: (kind, key, params, label). Returns {key: out}. Calls already recorded under run_tag are reused."""
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request

        todo = [j for j in jobs if f"{run_tag}:{j[1]}" not in self.calls]
        if todo:
            reqs = [Request(custom_id=f"{kind}-{k}", params=MessageCreateParamsNonStreaming(**params))
                    for kind, k, params, _ in todo]
            batch = self.client.messages.batches.create(requests=reqs)
            t0 = time.time()
            while self.client.messages.batches.retrieve(batch.id).processing_status != "ended":
                time.sleep(20)
            wall = time.time() - t0
            labels = {f"{kind}-{k}": (kind, k, label) for kind, k, _, label in todo}
            for r in self.client.messages.batches.results(batch.id):
                kind, k, label = labels[r.custom_id]
                if r.result.type != "succeeded":
                    print("FAILED", r.custom_id, r.result.type)
                    continue
                msg = r.result.message
                if msg.stop_reason == "refusal":
                    print("REFUSED", r.custom_id)
                    continue
                text = next(b.text for b in msg.content if b.type == "text")
                usage = msg.usage.model_dump()
                self.calls[f"{run_tag}:{k}"] = {"kind": kind, "label": label, "model": msg.model,
                                                "out": json.loads(text), "usage": usage,
                                                "cost_usd": round(cost(usage), 5), "batch_wall_s": round(wall)}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.calls, indent=1, sort_keys=True))
        return {j[1]: self.calls[f"{run_tag}:{j[1]}"]["out"] for j in jobs if f"{run_tag}:{j[1]}" in self.calls}
