"""Chronicle API.

Two surfaces, kept apart on purpose:

* **Investigator (read-only, always on).** Serves investigation reports and proof tests from the
  runtime directory (env ``CHRONICLE_RUNTIME``, read on every request). Nothing here writes.
* **Demo harness (off by default).** ``POST /api/run`` and ``GET /api/jobs/{id}`` build a data
  platform, inject faults and investigate. They exist only when ``CHRONICLE_DEMO=1`` *and* a
  ``CHRONICLE_DEMO_TOKEN`` of at least 16 characters is set at request time; otherwise they answer
  404 so they don't advertise themselves. When on, callers must send ``X-Chronicle-Token`` and come
  from loopback (unless ``CHRONICLE_DEMO_ALLOW_REMOTE=1``).

Every demo run is isolated in ``<runtime>/runs/<job_id>/``: a run never touches the main runtime
or another run's data. Reports are listed from ``<runtime>/reports`` ("main") and from each
``<runtime>/runs/<job_id>/reports``.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import re
import threading
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")
RUN_PARAM_PATTERN = r"^(main|[0-9a-f]{32})$"
MAIN_RUN = "main"

DEMO_TOKEN_MIN_LEN = 16
DEMO_TOKEN_HEADER = "X-Chronicle-Token"
SEED_MAX = 1_000_000
# Starlette's TestClient reports its client host as "testclient".
LOOPBACK_NAMES = {"testclient"}

app = FastAPI(title="Chronicle", version="0.2.0")


# ---------------------------------------------------------------- paths


def runtime_dir() -> Path:
    override = os.environ.get("CHRONICLE_RUNTIME")
    return Path(override).resolve() if override else (REPO_ROOT / "runtime").resolve()


def runs_dir() -> Path:
    return runtime_dir() / "runs"


def _check_id(value: str) -> str:
    if not ID_RE.match(value) or value in (".", ".."):
        raise HTTPException(status_code=404, detail="not found")
    return value


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _run_root(run: str) -> Optional[Path]:
    """Runtime root for a run label ("main" or a job id), or None if it isn't a valid run dir."""
    if run == MAIN_RUN:
        return runtime_dir()
    if not JOB_ID_RE.match(run):
        return None
    base = runs_dir().resolve()
    root = (base / run).resolve()
    if root.parent != base or not root.is_dir():
        return None
    return root


def _report_sources() -> list[tuple[str, Path]]:
    """(run label, runtime root) for the main runtime and every isolated run."""
    sources: list[tuple[str, Path]] = [(MAIN_RUN, runtime_dir())]
    base = runs_dir()
    if base.is_dir():
        for child in sorted(base.iterdir()):
            if JOB_ID_RE.match(child.name):
                root = _run_root(child.name)
                if root is not None:
                    sources.append((child.name, root))
    return sources


def _report_path(root: Path, incident_id: str) -> Optional[Path]:
    base = (root / "reports").resolve()
    path = (base / f"{incident_id}.json").resolve()
    if not _is_within(path, base) or not path.is_file():
        return None
    return path


def _load_report(incident_id: str, run: Optional[str] = None) -> tuple[dict[str, Any], Path, str]:
    """Return (report, runtime root it came from, run label).

    With ``run`` the report is looked up in that run only; without it the newest report with that
    id across all runs wins (ids can collide between isolated runs).
    """
    _check_id(incident_id)
    candidates: list[tuple[float, str, Path, Path]] = []
    if run is not None:
        root = _run_root(run)
        path = _report_path(root, incident_id) if root is not None else None
        if root is not None and path is not None:
            candidates.append((0.0, run, root, path))
    else:
        for label, root in _report_sources():
            path = _report_path(root, incident_id)
            if path is None:
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            candidates.append((mtime, label, root, path))
    if not candidates:
        raise HTTPException(status_code=404, detail="incident not found")
    _, label, root, path = max(candidates, key=lambda c: c[0])
    try:
        return json.loads(path.read_text(encoding="utf-8")), root, label
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"unreadable report: {exc}") from exc


# ---------------------------------------------------------------- demo gate


def _demo_token() -> Optional[str]:
    """The configured demo token, or None when demo mode is off or misconfigured."""
    if os.environ.get("CHRONICLE_DEMO") != "1":
        return None
    token = os.environ.get("CHRONICLE_DEMO_TOKEN") or ""
    if len(token) < DEMO_TOKEN_MIN_LEN:
        return None
    return token


def demo_enabled() -> bool:
    return _demo_token() is not None


def is_loopback_host(host: Optional[str]) -> bool:
    if not host:
        return False
    if host in LOOPBACK_NAMES:
        return True
    try:
        addr = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return addr.is_loopback


def _remote_allowed() -> bool:
    return os.environ.get("CHRONICLE_DEMO_ALLOW_REMOTE") == "1"


def require_demo(
    request: Request,
    token: Optional[str] = Header(None, alias=DEMO_TOKEN_HEADER),
) -> None:
    """Gate for demo-harness routes: 404 when off, 403 non-loopback, 401 bad token."""
    expected = _demo_token()
    if expected is None:
        raise HTTPException(status_code=404, detail="Not Found")
    host = request.client.host if request.client else None
    if not _remote_allowed() and not is_loopback_host(host):
        raise HTTPException(status_code=403, detail="demo harness only accepts loopback clients")
    supplied = (token or "").encode("utf-8")
    if not hmac.compare_digest(supplied, expected.encode("utf-8")):
        raise HTTPException(status_code=401, detail="missing or invalid demo token")


# ---------------------------------------------------------------- read-only investigator routes


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"demo_mode": demo_enabled()}


@app.get("/api/incidents")
def list_incidents() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for label, root in _report_sources():
        base = root / "reports"
        if not base.is_dir():
            continue
        for path in base.glob("*.json"):
            if not ID_RE.match(path.stem):
                continue
            try:
                report = json.loads(path.read_text(encoding="utf-8"))
                mtime = path.stat().st_mtime
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(report, dict):
                continue
            causes = report.get("root_causes") or []
            first = causes[0] if causes and isinstance(causes[0], dict) else None
            items.append(
                {
                    "incident_id": report.get("incident_id", path.stem),
                    "run": label,
                    "scenario": report.get("scenario"),
                    "verdict": report.get("verdict"),
                    "created": datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat(),
                    "top_cause": first.get("category") if first else None,
                    "confidence": first.get("confidence") if first else None,
                    "_mtime": mtime,
                }
            )
    items.sort(key=lambda x: x["_mtime"], reverse=True)
    for item in items:
        item.pop("_mtime", None)
    return items


@app.get("/api/incidents/{incident_id}")
def get_incident(
    incident_id: str,
    run: Optional[str] = Query(None, pattern=RUN_PARAM_PATTERN),
) -> dict[str, Any]:
    report, _, _ = _load_report(incident_id, run)
    return report


@app.get("/api/incidents/{incident_id}/remediation", response_model=None)
def get_remediation(
    incident_id: str,
    run: Optional[str] = Query(None, pattern=RUN_PARAM_PATTERN),
    format: Literal["json", "markdown"] = "json",
) -> JSONResponse | PlainTextResponse:
    """Build a read-only review package for one incident in its selected runtime."""
    from remediation.package import build, markdown

    report, root, _ = _load_report(incident_id, run)
    path = root / "reports" / f"{incident_id}.json"
    if not isinstance(report, dict) or report.get("incident_id") != incident_id:
        raise HTTPException(status_code=422, detail="incident evidence could not be verified")
    if path.is_symlink() or path.parent.resolve() != path.parent:
        raise HTTPException(status_code=422, detail="incident evidence could not be verified")
    try:
        package = build(path, root)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="incident evidence could not be verified") from exc

    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if format == "markdown":
        return PlainTextResponse(markdown(package), headers=headers)
    return JSONResponse(package, headers=headers)


@app.get("/api/incidents/{incident_id}/proof", response_class=PlainTextResponse)
def get_proof(
    incident_id: str,
    i: int = Query(0, ge=0),
    run: Optional[str] = Query(None, pattern=RUN_PARAM_PATTERN),
) -> PlainTextResponse:
    report, root, _ = _load_report(incident_id, run)
    causes = report.get("root_causes") or []
    if i >= len(causes) or not isinstance(causes[i], dict):
        raise HTTPException(status_code=404, detail="no such root cause")
    proof = causes[i].get("proof") or {}
    test_path = proof.get("test_path") if isinstance(proof, dict) else None
    if not test_path or not isinstance(test_path, str):
        raise HTTPException(status_code=404, detail="no proof test for this root cause")
    # Confine to the proofs dir of the runtime this report came from.
    proofs = (root / "proofs").resolve()
    candidate = Path(test_path)
    resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
    if not _is_within(resolved, proofs) or not resolved.is_file():
        raise HTTPException(status_code=404, detail="proof test not found")
    return PlainTextResponse(resolved.read_text(encoding="utf-8", errors="replace"))


def _scenario_catalog() -> list[dict[str, Any]]:
    try:
        from chronicle_platform.scenarios import list_scenarios as _list  # type: ignore
    except ImportError:
        return []
    out = []
    for item in _list() or []:
        if isinstance(item, dict):
            out.append({"name": item.get("name"), "description": item.get("description", "")})
        else:
            out.append({"name": str(item), "description": ""})
    return out


@app.get("/api/scenarios")
def list_scenarios() -> list[dict[str, Any]]:
    if not demo_enabled():
        return []
    return _scenario_catalog()


# ---------------------------------------------------------------- demo-harness routes


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: StrictStr = Field("hero", min_length=1, max_length=64)
    seed: Optional[StrictInt] = Field(None, ge=0, le=SEED_MAX)


_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()
_active_job: dict[str, Optional[str]] = {"id": None}


def _run_job(job_id: str, scenario: str, seed: Optional[int], run_root: Path) -> None:
    try:
        from chronicle_platform.runtime import Runtime  # type: ignore
        from chronicle_platform.scenarios import run_scenario  # type: ignore

        result = run_scenario(scenario, seed=seed, runtime=Runtime(run_root))
        with _jobs_lock:
            if isinstance(result, str):
                _jobs[job_id].update(status="done", incident_id=result)
            else:
                fired = isinstance(result, dict) and result.get("alert") is not None
                _jobs[job_id].update(
                    status="done",
                    incident_id=None,
                    note="alert fired but no investigation ran" if fired else "no alert fired",
                )
    except Exception as exc:  # noqa: BLE001 - surfaced to the UI
        traceback.print_exc()
        with _jobs_lock:
            _jobs[job_id].update(status="error", error=f"{type(exc).__name__}: {exc}")
    finally:
        with _jobs_lock:
            if _active_job["id"] == job_id:
                _active_job["id"] = None


@app.post("/api/run", dependencies=[Depends(require_demo)])
def run(req: RunRequest) -> dict[str, Any]:
    allowed = {s.get("name") for s in _scenario_catalog() if isinstance(s.get("name"), str)}
    if req.scenario not in allowed:
        raise HTTPException(status_code=422, detail="unknown scenario")
    base = runs_dir()
    with _jobs_lock:
        if _active_job["id"] is not None:
            raise HTTPException(status_code=409, detail="a run is already in progress")
        job_id = uuid.uuid4().hex
        run_root = (base / job_id).resolve()
        if run_root.exists() or run_root.parent != base.resolve():
            raise HTTPException(status_code=500, detail="could not allocate an isolated run directory")
        base.mkdir(parents=True, exist_ok=True)
        _jobs[job_id] = {
            "job_id": job_id,
            "run": job_id,
            "status": "running",
            "scenario": req.scenario,
            "seed": req.seed,
            "incident_id": None,
            "note": None,
            "error": None,
            "started": datetime.now(timezone.utc).isoformat(),
        }
        _active_job["id"] = job_id
    threading.Thread(
        target=_run_job, args=(job_id, req.scenario, req.seed, run_root), daemon=True
    ).start()
    return {"job_id": job_id, "run": job_id}


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_demo)])
def get_job(job_id: str) -> dict[str, Any]:
    if not JOB_ID_RE.match(job_id):
        raise HTTPException(status_code=404, detail="job not found")
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return dict(job)


# ---------------------------------------------------------------- UI


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html")
