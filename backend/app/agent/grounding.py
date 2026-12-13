"""Does cited evidence actually support the claim it is cited for? (D32, D34)

Existence is checked elsewhere (an id must name recorded evidence). Here each cited item gets a verdict:

- outdated:   a knowledge document that is not the current version of its rule;
- irrelevant: its content shares too little with the claim (similarity below RELEVANCE_FLOOR);
- supporting: neither of the above.

Separately, every significant number in the claim must appear in the output of a cited item (amounts may be in
rupees or paise). A number that no cited output shows is reported as unverified: the model may have computed it,
misremembered it or invented it, and nobody can check it from the record. Tool inputs are excluded, so a number
the model put into its own query does not count as evidence for itself.

`sufficiency()` turns this into a gate for consequential steps (opening a pull request): supporting evidence from
at least two kinds of source, nothing outdated, no unverified numbers. These are deterministic checks, not
entailment: wording that contradicts the claim while sharing its vocabulary is caught only through numbers.
"""
import json
import re
import uuid
from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from app.embeddings import cosine, embed
from app.models import Evidence, KnowledgeDocument, Message, ToolExecution

# Calibrated on the CollectionOps corpus: unrelated claim/evidence pairs scored <= 0.13, related >= 0.24.
RELEVANCE_FLOOR = 0.15
MIN_SOURCE_FAMILIES = 2
_MAX_CHARS = 6000
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w])")

FAMILY_OF_TOOL = {
    "search_application_logs": "logs", "inspect_api_response": "api", "query_readonly_database": "database",
    "read_source_file": "source", "search_source_code": "source", "run_test_suite": "tests",
    "retrieve_business_rules": "knowledge", "find_similar_issues": "history",
}


def _numbers(text: str) -> set[Decimal]:
    out = set()
    for m in _NUMBER.findall(text):
        try:
            out.add(Decimal(m.replace(",", "")))
        except InvalidOperation:
            pass
    return out


def claimed_numbers(claim: str) -> list[Decimal]:
    """Numbers worth checking: three or more digits, not a year. Small counts and times are left alone."""
    keep = []
    for n in _numbers(claim or ""):
        digits = len(str(n).replace(".", "").lstrip("0"))
        if digits >= 3 and not (n == n.to_integral_value() and 1900 <= n <= 2100):
            keep.append(n)
    return sorted(keep)


def _found(n: Decimal, pool: set[Decimal]) -> bool:
    return n in pool or n * 100 in pool or n / 100 in pool  # rupees and paise


def evidence_text(db, ev: Evidence, *, include_input: bool = True) -> str:
    parts = [ev.summary]
    if ev.tool_execution_id:
        te = db.get(ToolExecution, ev.tool_execution_id)
        if te is not None:
            if include_input:
                parts.append(json.dumps(te.input, default=str))
            parts.append(json.dumps(te.output, default=str)[:_MAX_CHARS])
    if ev.knowledge_id:
        doc = db.get(KnowledgeDocument, ev.knowledge_id)
        if doc is not None:
            parts += [doc.title, doc.content[:_MAX_CHARS]]
    if ev.message_id:
        msg = db.get(Message, ev.message_id)
        if msg is not None:
            parts.append(msg.content[:_MAX_CHARS])
    return "\n".join(parts)


def _family(db, ev: Evidence) -> str:
    if ev.message_id:
        return "requester"
    if ev.tool_execution_id:
        te = db.get(ToolExecution, ev.tool_execution_id)
        if te is not None:
            return FAMILY_OF_TOOL.get(te.tool_name, te.tool_name)
    return ev.kind


def _rows(db, issue_id: uuid.UUID, refs: list[str]) -> list[Evidence]:
    seqs = {int(r[1:]) for r in refs if r[:1] == "E" and r[1:].isdigit()}
    if not seqs:
        return []
    return list(db.scalars(select(Evidence).where(Evidence.issue_id == issue_id, Evidence.seq.in_(seqs))
                           .order_by(Evidence.seq)))


def assess(db, issue_id: uuid.UUID, claim: str, refs: list[str]) -> dict:
    claim_vec = embed(claim or "")
    verdicts, families, pool = {}, set(), set()
    for ev in _rows(db, issue_id, refs):
        family = _family(db, ev)
        doc = db.get(KnowledgeDocument, ev.knowledge_id) if ev.knowledge_id else None
        vec = embed(evidence_text(db, ev))
        score = round(cosine(claim_vec, vec), 3) if (claim_vec and vec) else 0.0
        if doc is not None and doc.status != "current":
            verdict, reason = "outdated", f"{doc.rule_key or doc.title} v{doc.version} is {doc.status}"
        elif claim_vec is not None and score < RELEVANCE_FLOOR:
            verdict, reason = "irrelevant", f"similarity {score} is below {RELEVANCE_FLOOR}"
        else:
            verdict, reason = "supporting", f"similarity {score}"
            families.add(family)
        verdicts[ev.ref] = {"verdict": verdict, "family": family, "score": score, "reason": reason}
        pool |= _numbers(evidence_text(db, ev, include_input=False))
    unverified = [str(n) for n in claimed_numbers(claim) if not _found(n, pool)]
    return {"refs": verdicts, "supporting_families": sorted(families), "unverified_numbers": unverified}


def by_verdict(report: dict, verdict: str) -> list[str]:
    return [r for r, v in report["refs"].items() if v["verdict"] == verdict]


def sufficiency(report: dict) -> list[str]:
    """Reasons the evidence is not enough for a consequential step; empty when it is."""
    problems = []
    if len(report["supporting_families"]) < MIN_SOURCE_FAMILIES:
        problems.append(f"supporting evidence comes from {len(report['supporting_families'])} kind(s) of source "
                        f"({', '.join(report['supporting_families']) or 'none'}); at least {MIN_SOURCE_FAMILIES} "
                        "are needed (for example logs and the database, or the API and a reproduction test)")
    if outdated := by_verdict(report, "outdated"):
        problems.append(f"cites superseded policy: {', '.join(outdated)}")
    if report["unverified_numbers"]:
        problems.append(f"states numbers no cited tool output shows: {', '.join(report['unverified_numbers'])}")
    return problems


def relevance(db, issue_id: uuid.UUID, claim: str, refs: list[str]) -> dict[str, float]:
    return {r: v["score"] for r, v in assess(db, issue_id, claim, refs)["refs"].items()}


def weakly_related(db, issue_id: uuid.UUID, claim: str, refs: list[str]) -> list[str]:
    return by_verdict(assess(db, issue_id, claim, refs), "irrelevant")
