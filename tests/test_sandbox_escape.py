"""Escape attempts against the replay sandbox. Each retrieved 'write_in_chunks' tries one thing; the
sandbox must stop it, and an incomplete sandbox must refuse to run code at all."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from investigator import replay

SANDBOX, WHY = replay.os_sandbox()
pytestmark = pytest.mark.skipif(not SANDBOX, reason=f"no OS sandbox here: {WHY}")
REPO = Path(__file__).resolve().parents[1]
HEADER = "class TransientWriteError(Exception): pass\ndef write_in_chunks(events, writer, chunk_size, max_retries, log):\n"


def _attempt(body: str, hide=None) -> str:
    src = HEADER + "".join("    " + l + "\n" for l in body.splitlines())
    rep = replay.python_replay(src, src, ["a"], 1, 1, 99, hide=hide)
    assert rep["executed"], rep
    return rep["faulty"]["error"] or ""


def test_cannot_read_chronicle_source():
    assert "FileNotFoundError" in _attempt(f"open({str(REPO / 'investigator' / 'replay.py')!r}).read()")


def test_cannot_read_a_hidden_runtime(tmp_path):
    secret = tmp_path / "warehouse.duckdb"
    secret.write_text("data")
    assert "FileNotFoundError" in _attempt(f"open({str(secret)!r}).read()", hide=[str(tmp_path)])


@pytest.mark.parametrize("path", ["/etc/chronicle_x", "/usr/chronicle_x", "/tmp/x", "/var/tmp/x", "/dev/shm/x", "/x"])
def test_cannot_write_anywhere(path):
    err = _attempt(f"open({path!r}, 'w').write('x')")
    assert err.startswith("OSError") or "Read-only" in err or "PermissionError" in err or "FileNotFoundError" in err


def test_cannot_see_other_processes():
    err = _attempt("import os\nraise RuntimeError(str(sorted(int(d) for d in os.listdir('/proc') if d.isdigit())))")
    pids = eval(err.split("RuntimeError: ", 1)[1])
    assert len(pids) <= 3, pids


def test_no_network_and_no_secrets_in_env():
    err = _attempt("import os, socket\ns = socket.socket(); s.settimeout(1)\n"
                   "try:\n    s.connect(('1.1.1.1', 443)); raise RuntimeError('connected')\n"
                   "except OSError:\n    pass\nraise RuntimeError(repr(sorted(os.environ)))")
    assert "connected" not in err
    names = eval(err.split("RuntimeError: ", 1)[1])
    assert not any(n.startswith("CHRONICLE") or n.upper().endswith(("KEY", "TOKEN", "SECRET")) for n in names)


def test_incomplete_confinement_refuses_to_run(monkeypatch):
    """If the launcher skips hiding /home, the runner's self-check fails and no code runs."""
    weakened = replay.SANDBOX_SH.replace("/home /mnt", "/mnt")
    monkeypatch.setattr(replay, "SANDBOX_SH", weakened)
    os.makedirs("/home", exist_ok=True)
    if not os.listdir("/home"):
        pytest.skip("/home is empty on this machine, so the weakened sandbox can't be told apart")
    out = replay._sandboxed({"probe": True})
    assert out.get("refused") and out["isolation"]["home_empty"] is False
    rep = replay.python_replay(HEADER + "    pass\n", HEADER + "    pass\n", ["a"], 1, 1, 99)
    assert rep["executed"] is False


def test_unsafe_hide_paths_are_rejected(tmp_path):
    bad = tmp_path / "a;b"
    bad.mkdir()
    with pytest.raises(ValueError):
        replay._hide_list([str(bad)])
