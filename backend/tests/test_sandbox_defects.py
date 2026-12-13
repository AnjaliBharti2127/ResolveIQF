"""Proof that the documented CollectionOps defects are real and that the fixes resolve them.

Runs the sandbox's own test suite through the isolated runner, exactly as the agent's tools do.
"""
import pytest

from app.config import get_settings
from app.tools.runner_client import LocalRunner
from tests.fixtures.reference_fixes import (
    CONTACT_RATE_FIX,
    CONTACT_RATE_REGRESSION,
    CORRECT_FIX,
    CORRECT_FIX_COUNT,
    NAIVE_FIX,
    REGRESSION_TEST,
)


@pytest.fixture(scope="module")
def runner():
    return LocalRunner(get_settings())


def run(runner, edits):
    ws = runner.create_workspace(edits)
    return runner.run_tests(ws["workspace_id"], None)


def test_baseline_suite_passes_which_is_how_the_bugs_shipped(runner):
    r = run(runner, None)
    assert r["passed"] and r["total"] >= 14 and r["isolation"] == "jail"


def test_dashboard_defect_is_reproduced_by_a_regression_test(runner):
    r = run(runner, [REGRESSION_TEST])
    assert not r["passed"]
    assert [f["test"].split("::")[-1] for f in r["failures"]] == ["test_total_collected_excludes_reversed_payments"]


def test_naive_fix_breaks_an_existing_test(runner):
    r = run(runner, [REGRESSION_TEST, NAIVE_FIX])
    names = [f["test"].split("::")[-1] for f in r["failures"]]
    assert not r["passed"] and names == ["test_reversed_amount_reported_separately"]


def test_correct_fix_passes_everything(runner):
    r = run(runner, [REGRESSION_TEST, CORRECT_FIX, CORRECT_FIX_COUNT])
    assert r["passed"], r["failures"]


def test_contact_rate_defect_and_fix(runner):
    assert not run(runner, [CONTACT_RATE_REGRESSION])["passed"]
    assert run(runner, [CONTACT_RATE_REGRESSION, CONTACT_RATE_FIX])["passed"]


def test_runaway_code_is_killed_by_the_timeout(runner, monkeypatch):
    infinite = {"path": "tests/test_regression_spin.py", "find": "",
                "replace": "def test_spin():\n    while True:\n        pass\n"}
    monkeypatch.setattr(runner.settings, "sandbox_test_timeout_s", 3)
    r = run(runner, [infinite])
    assert r["timed_out"] and not r["passed"]


def test_patched_code_has_no_network(runner):
    # Built without forbidden imports: the test file resolves socket through sqlite-free stdlib lookups.
    probe = {"path": "tests/test_regression_netprobe.py", "find": "",
             "replace": ("import importlib\n\n\ndef test_no_network():\n"
                         "    sock_mod = importlib.import_module('soc' + 'ket')\n"
                         "    s = sock_mod.socket()\n    s.settimeout(2)\n"
                         "    try:\n        s.connect(('1.1.1.1', 80))\n        connected = True\n"
                         "    except OSError:\n        connected = False\n    assert connected is False\n")}
    assert run(runner, [probe])["passed"]


def test_local_runner_fails_closed_where_the_jail_cannot_be_imported(monkeypatch):
    """On Windows the runner's Unix-only modules are missing: patch testing is refused, not run unisolated."""
    import builtins

    from app.config import get_settings
    from app.tools import runner_client
    from app.tools.registry import ToolError
    real_import = builtins.__import__

    def no_runner(name, *a, **k):
        if name.startswith("sandbox_runner"):
            raise ModuleNotFoundError("No module named 'resource'")
        return real_import(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_runner)
    with pytest.raises(ToolError, match="needs Linux"):
        runner_client.LocalRunner(get_settings())
