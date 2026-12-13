import json

from app.routers import evals


def _result(run_id: str) -> dict:
    return {"run_id": run_id, "suite": "deterministic", "started_at": "2026-12-12T10:00:00Z", "finished_at": "2026-12-12T10:01:00Z",
            "git_commit": "abc", "model": "scripted",
            "summary": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "not_executed": 0, "by_category": {}},
            "metrics": {}, "cases": [{"id": "C1", "category": "x", "title": "t", "status": "passed"}]}


def test_eval_results_are_listed_newest_first_and_readable_by_staff_only(api, tmp_path, monkeypatch):
    monkeypatch.setattr(evals, "RESULTS_DIR", tmp_path)
    for rid in ("20261211T100000-deterministic", "20261212T100000-deterministic"):
        (tmp_path / f"{rid}.json").write_text(json.dumps(_result(rid)))
    (tmp_path / "broken.json").write_text("{not json")

    r = api.as_("arjun").get("/evals")
    assert r.status_code == 200
    body = r.json()
    assert [x["run_id"] for x in body["items"]] == ["20261212T100000-deterministic", "20261211T100000-deterministic"]
    assert "cases" not in body["items"][0]
    assert body["unreadable"] == ["broken.json"]

    detail = api.as_("arjun").get("/evals/20261212T100000-deterministic")
    assert detail.status_code == 200 and detail.json()["cases"][0]["id"] == "C1"

    assert api.as_("riya").get("/evals").status_code == 403


def test_eval_run_id_cannot_escape_the_results_directory(api, tmp_path, monkeypatch):
    monkeypatch.setattr(evals, "RESULTS_DIR", tmp_path / "results")
    (tmp_path / "results").mkdir()
    (tmp_path / "secret.json").write_text("{}")
    assert api.as_("arjun").get("/evals/..%2Fsecret").status_code == 404
    assert api.as_("arjun").get("/evals/missing").status_code == 404
