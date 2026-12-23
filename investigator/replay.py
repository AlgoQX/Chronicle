"""Causal replay: run the faulty and the healthy version of a stage on identical inputs.

Two engines, both restricted:
- Python stage code retrieved from git (for example ingest.py) runs ONLY inside an OS sandbox,
  one process per version: new user, mount, network and PID namespaces (unshare -rmnpf
  --mount-proc), every mount remounted read-only, read-only empty tmpfs over /home /mnt /tmp /root
  /run /opt /srv and over CHRONICLE's own repo, runtime, snapshot and pipeline repo, loopback only,
  an empty environment, `python3 -I -S`, and CPU, memory, file-size and file-count limits. The
  runner checks every one of these itself (no other process visible, no writable path, hidden paths
  empty, no network, no secrets in the environment) and refuses to run the code if any fails.
  If the sandbox can't be created, retrieved Python is never executed: the proof falls back to a
  discrepancy-only witness and says so.
- SQL model code runs in an in-memory DuckDB with external access disabled and the configuration
  locked, so the SQL can't read or write files or reach the network.

Outputs are compared with the defect observed in production, computed independently from the
warehouse, never from the code under test.
"""
from __future__ import annotations

import hashlib
import json
import os
import resource
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import duckdb

# Launcher run as root inside a fresh user + mount + network + PID namespace (unshare -rmnpf --mount-proc).
# 1. Every mount is remounted read-only (the root first, then each submount).
# 2. Read-only empty tmpfs is mounted over /home, /mnt, /tmp, /root, /run, /var/tmp, /dev/shm, /srv,
#    /opt, /workspace and every path in CHRONICLE_HIDE (the CHRONICLE repo, the runtime, the snapshot and
#    the pipeline repo), so neither the platform's data nor CHRONICLE's own files are visible.
# 3. Python starts isolated (-I -S) with an empty environment, and the runner verifies all of this
#    itself before it touches the retrieved code; any failed check means the code is never run.
SANDBOX_SH = r"""
set -e
mount -o remount,bind,ro / 2>/dev/null || exit 97
awk '{print $2}' /proc/self/mounts | sort -u | while read -r m; do
  case "$m" in /|/proc|/proc/*) ;; *) mount -o remount,bind,ro "$m" 2>/dev/null || true ;; esac
done
for d in /home /mnt /tmp /root /run /var/tmp /dev/shm /srv /opt /workspace $CHRONICLE_HIDE; do
  [ -d "$d" ] && { mount -t tmpfs -o ro,nosuid,nodev,noexec,size=4k none "$d" || exit 98; }
done
unset CHRONICLE_HIDE
exec /usr/bin/python3 -I -S -c "$0"
"""

RUNNER = r'''
import json, os, socket, sys
p = json.loads(sys.stdin.read())
iso = {}
iso["home_empty"] = os.listdir("/home") == []
iso["mnt_empty"] = os.listdir("/mnt") == []
iso["hidden_paths_empty"] = all((not os.path.isdir(h)) or os.listdir(h) == [] for h in p.get("hide", []))
try:
    s = socket.socket(); s.settimeout(1); s.connect(("1.1.1.1", 443)); iso["network_blocked"] = False
except OSError:
    iso["network_blocked"] = True
try:
    ifaces = [l.split(":")[0].strip() for l in open("/proc/net/dev").read().splitlines()[2:]]
    iso["only_loopback"] = set(ifaces) <= {"lo"}
except OSError:
    iso["only_loopback"] = False
pids = [d for d in os.listdir("/proc") if d.isdigit()]
iso["own_pid_namespace"] = len(pids) <= 3
writable = []
for d in ["/", "/tmp", "/home", "/root", "/etc", "/usr", "/var", "/dev/shm", "/opt", "/run"] + p.get("hide", []):
    try:
        f = os.path.join(d, ".chronicle_write_probe")
        with open(f, "w") as fh:
            fh.write("x")
        writable.append(d)
        os.unlink(f)
    except OSError:
        pass
iso["no_writable_path"] = writable == []
iso["clean_env"] = not any(k.upper().endswith(("KEY", "TOKEN", "SECRET", "PASSWORD")) or k.startswith("CHRONICLE")
                           for k in os.environ)
if not all(iso.values()):
    print(json.dumps({"isolation": iso, "refused": True, "writable": writable})); sys.exit(0)
if p.get("probe"):
    print(json.dumps({"isolation": iso, "refused": False})); sys.exit(0)

def run(src):
    ns = {"__name__": "retrieved"}
    try:
        exec(compile(src, "<retrieved>", "exec"), ns)
        state = {"blipped": False, "ids": []}
        class W:
            def write(self, rows, offset):
                if offset == p["fail_at"] and not state["blipped"]:
                    state["blipped"] = True
                    raise ns["TransientWriteError"]("replayed transient error")
                state["ids"].extend(r["event_id"] for r in rows)
        ns["write_in_chunks"]([{"event_id": i} for i in p["ids"]], W(), p["chunk"], p["retries"], lambda *a, **k: None)
        return {"written": state["ids"], "error": None}
    except BaseException as e:
        return {"written": None, "error": (type(e).__name__ + ": " + str(e))[:300]}

print(json.dumps({"isolation": iso, "refused": False, "result": run(p["src"])}))
'''


def _limits():
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))


def default_hide() -> list[str]:
    """Paths the retrieved code must never see: CHRONICLE's own code and the configured runtime."""
    here = Path(__file__).resolve().parents[1]
    out = [str(here)]
    rt = os.environ.get("CHRONICLE_RUNTIME")
    if rt:
        out.append(str(Path(rt).resolve()))
    return out


def _hide_list(extra: list[str] | None) -> list[str]:
    paths = []
    for h in default_hide() + list(extra or []):
        rp = str(Path(h).resolve())
        if rp in ("/", "/proc", "/dev", "/sys", "/usr", "/bin", "/lib", "/lib64", "/etc") or not Path(rp).is_dir():
            continue
        if any(c in rp for c in " \t\n'\"$`\\;&|<>*?"):
            raise ValueError(f"refusing to hide an unsafe path: {rp!r}")
        paths.append(rp)
    return sorted(set(paths))


def _sandboxed(payload: dict, timeout: int = 60, hide: list[str] | None = None) -> dict:
    paths = _hide_list(hide)
    payload = dict(payload, hide=paths)
    res = subprocess.run(["unshare", "-rmnpf", "--mount-proc", "sh", "-c", SANDBOX_SH, RUNNER], input=json.dumps(payload),
                         capture_output=True, text=True, timeout=timeout,
                         env={"PATH": "/usr/bin:/bin", "CHRONICLE_HIDE": " ".join(paths)},
                         preexec_fn=_limits, cwd="/")
    if res.returncode != 0 or not res.stdout.strip():
        return {"refused": True, "error": (res.stderr or "sandbox exited without output")[-300:]}
    return json.loads(res.stdout.strip().splitlines()[-1])


@lru_cache(maxsize=1)
def os_sandbox() -> tuple[bool, str]:
    """Whether retrieved code can be run in a verified no-network, private-mount sandbox here."""
    if os.environ.get("CHRONICLE_DISABLE_SANDBOX") == "1":
        return False, "sandbox disabled by CHRONICLE_DISABLE_SANDBOX"
    if not shutil.which("unshare") or not os.path.exists("/usr/bin/python3"):
        return False, "unshare or /usr/bin/python3 not available"
    try:
        out = _sandboxed({"probe": True}, timeout=20)
    except Exception as exc:  # noqa: BLE001
        return False, f"sandbox probe failed: {type(exc).__name__}"
    if out.get("refused"):
        return False, f"sandbox not isolated: {out.get('isolation') or out.get('error')}"
    return True, ("user+mount+network+PID namespaces, every mount read-only, read-only tmpfs over /home /mnt /tmp "
                  "/root /run /opt and CHRONICLE's own paths, no writable path, loopback only, rlimits, empty env")


def sha256_json(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def signature(expected: list[str], produced: list[str]) -> dict:
    """Signed multiset difference between what should come out and what did, for every id.

    lost: expected ids that never came out; partial: ids that came out fewer times than expected;
    duplicated: id -> excess copies; extra: id -> copies of ids that were never expected. All empty
    means the stage accounted for every input exactly. Two signatures are equal only if every id has
    the same multiplicity error, so a replay can't pass by matching a total or one defect class while
    disturbing rows that were correct."""
    want: dict[str, int] = {}
    for i in expected:
        want[i] = want.get(i, 0) + 1
    got: dict[str, int] = {}
    for i in produced:
        got[i] = got.get(i, 0) + 1
    return {"lost": sorted(i for i in want if i not in got),
            "partial": {i: want[i] - got[i] for i in sorted(want) if 0 < got.get(i, 0) < want[i]},
            "duplicated": {i: got[i] - want[i] for i in sorted(got) if i in want and got[i] > want[i]},
            "extra": {i: got[i] for i in sorted(got) if i not in want}}


CLEAN = {"lost": [], "partial": {}, "duplicated": {}, "extra": {}}


def python_replay(faulty_src: str, control_src: str, ids: list[str], chunk: int, retries: int, fail_at: int,
                  hide: list[str] | None = None) -> dict:
    """Run each version in its own sandboxed process on byte-identical inputs.

    Off by default: retrieved Python is untrusted code, and the namespace sandbox is partial
    containment (it runs with user-namespace privileges and the child controls its own stdout), not
    a hardened jail. Without CHRONICLE_PYTHON_REPLAY=sandbox the proof is discrepancy-only."""
    if os.environ.get("CHRONICLE_PYTHON_REPLAY") != "sandbox":
        inputs = {"ids": ids, "chunk": chunk, "retries": retries, "fail_at": fail_at}
        return {"engine": "python-os-sandbox", "executed": False, "inputs_sha256": sha256_json(inputs),
                "mode": "identical_inputs",
                "sandbox": "retrieved Python is not executed by default (set CHRONICLE_PYTHON_REPLAY=sandbox to run it "
                           "in the namespace sandbox, which is partial containment, not a hardened jail)"}
    ok, why = os_sandbox()
    inputs = {"ids": ids, "chunk": chunk, "retries": retries, "fail_at": fail_at}
    base = {"engine": "python-os-sandbox", "sandbox": why, "inputs_sha256": sha256_json(inputs),
            "mode": "identical_inputs", "processes": "one sandboxed process per version"}
    if not ok:
        return {**base, "executed": False}
    res = {}
    for k, src in (("faulty", faulty_src), ("control", control_src)):
        out = _sandboxed({**inputs, "src": src}, hide=hide)
        if out.get("refused"):
            return {**base, "executed": False, "sandbox": f"refused: {out.get('isolation') or out.get('error')}"}
        res[k] = out
    return {**base, "executed": True, "isolation": res["faulty"]["isolation"],
            "faulty": res["faulty"]["result"], "control": res["control"]["result"]}


def _load(con, name: str, rows: list[dict]) -> None:
    cols = list(rows[0].keys())
    con.execute(f"create table {name} (" + ", ".join(f'"{c}" varchar' for c in cols) + ")")
    con.executemany(f"insert into {name} values (" + ",".join("?" * len(cols)) + ")",
                    [[None if r[c] is None else str(r[c]) for c in cols] for r in rows])


def sql_replay(upstream_name: str, rows: list[dict], reference: list[dict], model_sql: str,
               reject_sql: str = "", filtered: set[str] | None = None, cast_ts: bool = True) -> dict:
    """Run one model version on the sample; return the signed multiset signature of its output.

    Each input row (minus declared filters) is expected once, either in the model output or in the
    rejection model. Duplicates and ids that appear from nowhere count against the version too."""
    con = duckdb.connect(":memory:", config={"enable_external_access": "false", "lock_configuration": "true",
                                             "autoinstall_known_extensions": "false", "autoload_known_extensions": "false"})
    try:
        _load(con, "upstream_raw", rows)
        ts = "cast(event_ts as timestamp) as event_ts, " if cast_ts else ""
        con.execute(f"create table {upstream_name} as select * replace ({ts}cast(batch_date as date) as batch_date, "
                    f"cast(weight_kg as double) as weight_kg) from upstream_raw")
        if reference:
            _load(con, "ref_pincodes", reference)
        out = [r[0] for r in con.execute(f"select event_id from ({model_sql})").fetchall()]
        rej = [r[0] for r in con.execute(f"select event_id from ({reject_sql})").fetchall()] if reject_sql else []
        expected = [r["event_id"] for r in rows if r["event_id"] not in (filtered or set())]
        sig = signature(expected, out + rej)
        return {"signature": sig, "unaccounted": sig["lost"], "error": None}
    except Exception as exc:  # noqa: BLE001
        return {"signature": None, "unaccounted": None, "error": f"{type(exc).__name__}: {exc}"[:300]}
    finally:
        con.close()
