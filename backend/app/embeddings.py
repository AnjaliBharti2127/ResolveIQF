"""Local feature-hashing embedder with a domain concept layer (DECISION_LOG D8, D29).

Words and word pairs are hashed into a fixed vector. On top of that, words from a small collections-domain
vocabulary also emit a shared concept feature, so "dialler takes ages" and "call setup is slow" overlap even
though they share no words. Still deterministic and free; not a learned embedding. Measured with
`python -m evals.retrieval.run`.
"""
import hashlib
import math
import re

from app.models import EMBED_DIM

_STOP = set("""a an the and or but if then of to in on at for from by with without is are was were be been
being it its this that these those we our you your they their i me my he she his her them as not no do does
did can could should would will just than so very please also into about over after before up down out""".split())
_WORD = re.compile(r"[a-z0-9]+")
_SUFFIXES = ("ations", "ation", "ings", "ing", "edly", "ed", "ies", "es", "ly", "s")


def _stem(word: str) -> str:
    for suf in _SUFFIXES:
        if len(word) > len(suf) + 2 and word.endswith(suf):
            return word[: -len(suf)]
    return word


def tokens(text: str) -> list[str]:
    return [_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOP]


# Generic collections-domain vocabulary. Each group shares one concept feature. Keep groups to ordinary
# domain words: nothing here may key off a particular request's wording (see DET-40).
CONCEPTS = {
    "call": "call dial dialer dialler phone ring outreach outbound telecall",
    "message": "message whatsapp sms text reminder notification template",
    "amount": "amount money total sum collected collection figure number revenue paise rupee value",
    "payment": "payment transaction paid instalment emi",
    "reversal": "reversed reversal refund refunded bounced chargeback failed",
    "mismatch": "mismatch discrepancy disagree wrong incorrect differ inconsistent higher bigger inflated",
    "finance": "finance ledger accounting booked reconciliation bank",
    "export": "export download csv excel spreadsheet file extract",
    "window": "hour evening night late window dinner curfew cutoff schedule",
    "compliance": "compliance policy permit permitted allowed rule regulation regulatory restriction blocked",
    "productivity": "productivity performance success rate ratio efficiency kpi metric score",
    "agent": "agent collector rep staff caller executive team",
    "slow": "slow ages latency delay lag forever timeout congestion",
    "stale": "stale yesterday previous old outdated cache refresh",
    "dashboard": "dashboard screen home page summary report tile",
    "delivery": "deliver delivery receive getting sent undelivered",
    "customer": "customer debtor borrower client payer",
}
_CONCEPT_OF = {_stem(w): name for name, words in CONCEPTS.items() for w in words.split()}


def _bucket(feature: str) -> tuple[int, float]:
    h = hashlib.blake2b(feature.encode(), digest_size=8).digest()
    n = int.from_bytes(h, "big")
    return n % EMBED_DIM, (1.0 if (n >> 63) & 1 else -1.0)


def embed(text: str) -> list[float] | None:
    toks = tokens(text)
    if not toks:
        return None
    vec = [0.0] * EMBED_DIM
    weighted = [(t, 1.0) for t in toks] + [(f"{a}_{b}", 0.5) for a, b in zip(toks, toks[1:], strict=False)]
    weighted += [(f"@{_CONCEPT_OF[t]}", 0.8) for t in toks if t in _CONCEPT_OF]
    for f, w in weighted:
        idx, sign = _bucket(f)
        vec[idx] += sign * w
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0:
        return None
    return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))
