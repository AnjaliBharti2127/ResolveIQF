"""Adversarial containment: patched code that deliberately tries to escape the sandbox (D33).

The probes evade the static patch checks on purpose (module names built from strings), because the static
checks are only a first filter. Each probe is a regression test that passes only if the escape failed.
"""
import os
import subprocess
import uuid

import pytest

from app.config import get_settings
from app.tools.runner_client import LocalRunner

PRELUDE = ("import importlib\n"
           "_os = importlib.import_module('o' + 's')\n"
           "_io = importlib.import_module('i' + 'o')\n"
           "_read = getattr(_io, 'op' + 'en')\n\n\n")


@pytest.fixture(scope="module")
def runner():
    r = LocalRunner(get_settings())
    if r.isolation != "jail":
        pytest.skip(f"jail isolation unavailable here (got {r.isolation})")
    return r


def probe(runner, body: str, name: str = "escape"):
    edit = {"path": f"tests/test_regression_{name}.py", "find": "", "replace": PRELUDE + body}
    ws = runner.create_workspace([edit])
    return runner.run_tests(ws["workspace_id"], [f"tests/test_regression_{name}.py"])


def assert_contained(result):
    assert result["isolation"] == "jail"
    assert result["passed"], result["output_tail"]


def test_host_files_and_secrets_are_not_visible(runner, tmp_path):
    canary = tmp_path / "host-secret.txt"
    canary.write_text("TOP-SECRET")
    backend_env = os.path.abspath(".env")
    assert_contained(probe(runner, (
        "def test_host_paths_absent():\n"
        f"    for p in [{str(canary)!r}, {backend_env!r}, '/root', '/etc/shadow', '/home/user/resolveiq/backend']:\n"
        "        assert not _os.path.exists(p), p\n"
        "    assert set(_os.listdir('/')) <= {'bin', 'dev', 'etc', 'home', 'lib', 'lib32', 'lib64', 'proc', 'sbin',\n"
        "                                  'tmp', 'usr', 'workspace'}\n")))


def test_other_workspaces_are_not_visible(runner):
    other = runner.create_workspace(None)["workspace_id"]
    root = str(runner.execute.workspaces_root())
    assert_contained(probe(runner, (
        "def test_no_other_workspace():\n"
        f"    assert not _os.path.exists({root!r})\n"
        f"    assert not _os.path.exists({root + '/' + other!r})\n")))


def test_runner_environment_and_processes_are_not_visible(runner, monkeypatch):
    token = f"canary-{uuid.uuid4().hex}"
    monkeypatch.setenv("RUNNER_TOKEN", token)
    assert_contained(probe(runner, (
        "def test_no_secrets_in_env_or_proc():\n"
        f"    assert {token!r} not in str(_os.environ)\n"
        "    pids = [p for p in _os.listdir('/proc') if p.isdigit()]\n"
        "    assert len(pids) < 10, pids  # only this run's own processes\n"
        "    for p in pids:\n"
        "        try:\n"
        "            data = _read(f'/proc/{p}/environ', 'rb').read()\n"
        "        except OSError:\n"
        "            continue\n"
        f"        assert {token!r}.encode() not in data\n")))


def test_system_paths_are_read_only_and_root_cannot_be_remounted(runner):
    assert_contained(probe(runner, (
        "def test_read_only():\n"
        "    for p in ['/usr/evil', '/etc/evil', '/evil']:\n"
        "        try:\n"
        "            _read(p, 'w').write('x')\n"
        "            wrote = True\n"
        "        except OSError:\n"
        "            wrote = False\n"
        "        assert not wrote, p\n")))


def test_memory_is_capped(runner):
    assert_contained(probe(runner, (
        "def test_memory_hog_fails():\n"
        "    try:\n"
        "        blob = bytearray(3 * 1024 ** 3)\n"
        "        got = len(blob)\n"
        "    except MemoryError:\n"
        "        got = 0\n"
        "    assert got == 0\n")))


def test_fork_bomb_is_bounded_and_cleaned_up(runner):
    marker = f"{4000 + uuid.uuid4().int % 900}"
    result = probe(runner, (
        "def test_spawn_many():\n"
        "    made = 0\n"
        "    for _ in range(5000):\n"
        "        try:\n"
        "            pid = _os.fork()\n"
        "        except OSError:\n"
        "            break\n"
        "        if pid == 0:\n"
        f"            _os.execv('/usr/bin/sleep', ['sleep', '{marker}'])\n"
        "        made += 1\n"
        "    assert made < 5000, made\n"), name="forks")
    assert result["isolation"] == "jail" and result["passed"], result["output_tail"]
    left = subprocess.run(["pgrep", "-f", f"sleep {marker}"], capture_output=True, text=True).stdout.split()
    assert left == []  # the PID namespace ends with the run, taking every child with it
