"""Guards the measured retrieval quality (docs/EVALUATION_REPORT.md) against regressions in app/embeddings.py."""
from evals.retrieval.run import evaluate


def test_heldout_paraphrase_recall_does_not_regress():
    res = evaluate("heldout")
    assert res["recall@1"] >= 0.7 and res["recall@3"] >= 1.0, res["rows"]


def test_tuning_set_recall_does_not_regress():
    res = evaluate("tuning")
    assert res["recall@1"] >= 0.78 and res["recall@3"] >= 0.85
