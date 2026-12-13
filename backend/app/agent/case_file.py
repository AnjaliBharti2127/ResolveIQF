"""The case file: the agent's structured, persistent working memory for one issue.

Stored as JSON in agent_state.state. Everything here is deterministic so that
memory behaviour (deduplication, answered questions) can be tested without a model.
"""
from copy import deepcopy
from datetime import UTC, datetime

from app.embeddings import tokens

REDUNDANCY_THRESHOLD = 0.6


def new_case_file() -> dict:
    return {
        "understanding": "",
        "facts": [],             # {id, statement, source, added_at}
        "questions": [],         # {id, question, why, status: open|answered|dropped, asked_at, answered_at}
        "assumptions": [],       # {id, statement, status: unverified|challenged|confirmed|rejected}
        "root_cause": None,      # {hypothesis, evidence_ids, status}
        "proposed_actions": [],  # {action, summary, at}
        "warnings": [],          # deterministic warnings (e.g. conflicting knowledge)
        "counters": {"runs": 0, "patch_attempts": 0, "suppressed_questions": 0, "questions_asked": 0},
    }


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _next_id(items: list[dict], prefix: str) -> str:
    nums = [int(i["id"][len(prefix):]) for i in items if i.get("id", "").startswith(prefix) and i["id"][len(prefix):].isdigit()]
    return f"{prefix}{max(nums, default=0) + 1}"


def similarity(a: str, b: str) -> float:
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def is_redundant_question(case: dict, question: str) -> dict | None:
    """Return the existing question this one duplicates (open or already answered), if any."""
    for q in case["questions"]:
        if q["status"] in ("open", "answered") and similarity(q["question"], question) >= REDUNDANCY_THRESHOLD:
            return q
    return None


def merge_outcome(case: dict, outcome: dict, *, valid_evidence: set[str]) -> tuple[dict, dict]:
    """Merge a validated AgentOutcome (as dict) into the case file.

    Returns (new_case, report). The report lists what was dropped and why, so the
    caller can audit it (suppressed questions, ungrounded evidence references).
    """
    case = deepcopy(case)
    report = {"suppressed_questions": [], "ungrounded_refs": [], "answered": [], "added_questions": []}

    if outcome.get("understanding"):
        case["understanding"] = outcome["understanding"]

    for qid in outcome.get("answered_question_ids", []):
        for q in case["questions"]:
            if q["id"] == qid and q["status"] == "open":
                q["status"], q["answered_at"] = "answered", _now()
                report["answered"].append(qid)

    for qid in outcome.get("dropped_question_ids", []):
        for q in case["questions"]:
            if q["id"] == qid and q["status"] == "open":
                q["status"] = "dropped"

    existing_facts = [f["statement"] for f in case["facts"]]
    for fact in outcome.get("new_facts", []):
        statement = fact["statement"].strip()
        if not statement or any(similarity(statement, e) >= 0.85 for e in existing_facts):
            continue
        source = fact.get("source", "user")
        if source.startswith("E") and source not in valid_evidence:
            report["ungrounded_refs"].append(source)
            source = "unverified"
        case["facts"].append({"id": _next_id(case["facts"], "F"), "statement": statement, "source": source,
                              "added_at": _now()})
        existing_facts.append(statement)

    for nq in outcome.get("new_questions", []):
        text = nq["question"].strip()
        dup = is_redundant_question(case, text)
        if dup is not None:
            report["suppressed_questions"].append({"question": text, "duplicate_of": dup["id"]})
            case["counters"]["suppressed_questions"] += 1
            continue
        q = {"id": _next_id(case["questions"], "Q"), "question": text, "why": nq.get("why_it_matters", ""),
             "status": "open", "asked_at": _now(), "answered_at": None}
        case["questions"].append(q)
        case["counters"]["questions_asked"] += 1
        report["added_questions"].append(q["id"])

    for a in outcome.get("assumptions", []):
        statement = a["statement"].strip()
        match = next((x for x in case["assumptions"] if similarity(x["statement"], statement) >= 0.7), None)
        if match:
            match["status"] = a.get("status", match["status"])
        elif statement:
            case["assumptions"].append({"id": _next_id(case["assumptions"], "A"), "statement": statement,
                                        "status": a.get("status", "unverified")})

    if rc := outcome.get("root_cause"):
        refs = rc.get("evidence_ids", [])
        grounded = [r for r in refs if r in valid_evidence]
        report["ungrounded_refs"].extend(r for r in refs if r not in valid_evidence)
        case["root_cause"] = {"hypothesis": rc["hypothesis"], "evidence_ids": grounded, "status": rc.get("status", "suspected")}

    if outcome.get("next_action"):
        case["proposed_actions"].append({"action": outcome["next_action"],
                                         "summary": outcome.get("decision_summary", ""), "at": _now()})
        case["proposed_actions"] = case["proposed_actions"][-20:]
    return case, report


def open_questions(case: dict) -> list[dict]:
    return [q for q in case["questions"] if q["status"] == "open"]
