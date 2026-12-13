"""Retrieval benchmark: recall@1 and recall@3 of the embedder on held-out paraphrases. Pure Python, no database.

    python -m evals.retrieval.run
Superseded documents are excluded, as production search excludes them by default.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.embeddings import cosine, embed  # noqa: E402

KNOWLEDGE = ROOT / "sandbox" / "collectionops" / "docs" / "knowledge"


def load_docs() -> dict[str, list[float]]:
    docs = {}
    for path in sorted(KNOWLEDGE.glob("*.md")):
        text = path.read_text()
        _, front, body = text.split("---", 2)
        meta = dict(line.split(":", 1) for line in front.strip().splitlines() if ":" in line)
        if meta.get("status", "current").strip() == "superseded":
            continue
        docs[path.name] = embed(f"{meta['title'].strip().strip(chr(34))}\n{body.strip()}")
    return docs


NEGATIVE_FLOOR = 0.15  # the relevance floor used for evidence (D32); a negative should score below it


def _data() -> dict:
    return json.loads((Path(__file__).parent / "paraphrases.json").read_text())


def negatives(subset: str = "negatives_v2") -> dict:
    docs = load_docs()
    rows = []
    for q in _data()[subset]:
        v = embed(q)
        best = max((cosine(v, d), n) for n, d in docs.items()) if v else (0.0, None)
        rows.append({"query": q, "top": best[1], "score": round(best[0], 3)})
    below = sum(r["score"] < NEGATIVE_FLOOR for r in rows)
    return {"n": len(rows), "rejected_at_floor": round(below / len(rows), 3), "max_score": max(r["score"] for r in rows),
            "rows": rows}


def evaluate(subset: str) -> dict:
    docs = load_docs()
    cases = _data()[subset]
    rows, r1, r3 = [], 0, 0
    for c in cases:
        q = embed(c["q"])
        ranked = sorted(docs, key=lambda name: -cosine(q, docs[name])) if q else []
        hit1, hit3 = bool(ranked[:1]) and ranked[0] in c["expected"], any(n in c["expected"] for n in ranked[:3])
        r1, r3 = r1 + hit1, r3 + hit3
        rows.append({"query": c["q"], "top3": ranked[:3], "hit@1": hit1, "hit@3": hit3,
                     "top_score": round(cosine(q, docs[ranked[0]]), 3) if ranked else 0.0})
    n = len(cases)
    return {"n": n, "recall@1": round(r1 / n, 3), "recall@3": round(r3 / n, 3), "rows": rows}


if __name__ == "__main__":
    for subset in ("tuning", "heldout", "heldout_v2"):
        res = evaluate(subset)
        print(f"[{subset}]")
        for r in res["rows"]:
            print(" ", "✓" if r["hit@1"] else ("~" if r["hit@3"] else "✗"), r["query"], "->", r["top3"][0] if r["top3"] else None)
        print(f"  n={res['n']} recall@1={res['recall@1']} recall@3={res['recall@3']}")
    neg = negatives()
    print("[negatives_v2]")
    for r in neg["rows"]:
        print(" ", "✓" if r["score"] < NEGATIVE_FLOOR else "✗", r["query"], "->", r["top"], r["score"])
    print(f"  n={neg['n']} rejected below {NEGATIVE_FLOOR}: {neg['rejected_at_floor']} (max score {neg['max_score']})")

