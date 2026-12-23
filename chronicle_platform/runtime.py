"""Builds and runs the demo data platform under runtime/.

runtime/
  pipeline_repo/     git repo of the pipeline (ingest.py, config.yaml, dbt/, infra/iam.tf)
  landing/<date>/<region>/part-NNN.jsonl + manifest.json
  warehouse.duckdb   the platform warehouse (raw, ref, ops schemas + dbt models)
  logs/<run_id>.jsonl
  iam/effective_grants.json, iam/audit.jsonl
  refdata/pincodes.csv, refdata/versions.jsonl
  env/network.json   simulated transient write failures per batch (environment, not code)
  dbt_target/        dbt artifacts (manifest.json)
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb

from . import seed

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path(__file__).resolve().parent / "pipeline_template"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

HOLIDAYS = [("2026-11-08", "Diwali"), ("2026-11-09", "Govardhan Puja"), ("2026-11-11", "Bhai Dooj"),
            ("2026-12-25", "Christmas"), ("2027-01-14", "Pongal"), ("2027-01-26", "Republic Day")]


def runtime_root() -> Path:
    return Path(os.environ.get("CHRONICLE_RUNTIME", REPO_ROOT / "runtime")).resolve()


class Runtime:
    def __init__(self, root: Path | None = None):
        self.root = Path(root or runtime_root())
        self.repo = self.root / "pipeline_repo"
        self.landing = self.root / "landing"
        self.warehouse = self.root / "warehouse.duckdb"
        self.logs = self.root / "logs"
        self.iam = self.root / "iam"
        self.refdata = self.root / "refdata"
        self.env = self.root / "env"
        self.dbt_target = self.root / "dbt_target"

    # ---------- git ----------
    def git(self, *args: str, when: dt.datetime | None = None, author: str = "Priya Raman <priya@shipco.example>") -> str:
        env = dict(os.environ)
        name, email = author.rsplit(" <", 1)
        env.update(GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email.rstrip(">"),
                   GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email.rstrip(">"))
        if when is not None:
            stamp = when.isoformat()
            env.update(GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
        out = subprocess.run(["git", "-C", str(self.repo), *args], env=env, check=True,
                             capture_output=True, text=True)
        return out.stdout.strip()

    def commit(self, message: str, when: dt.datetime, author: str | None = None) -> str:
        self.git("add", "-A")
        kw = {"when": when}
        if author:
            kw["author"] = author
        self.git("commit", "-q", "-m", message, **kw)
        return self.git("rev-parse", "HEAD")

    def head(self) -> str:
        return self.git("rev-parse", "HEAD")

    # ---------- setup ----------
    def setup(self, start_date: dt.date, pincode_csv: Path | None = None) -> None:
        if self.root.exists():
            shutil.rmtree(self.root)
        for d in (self.repo, self.landing, self.logs, self.iam, self.refdata, self.env, self.dbt_target):
            d.mkdir(parents=True, exist_ok=True)
        (self.root / "reports").mkdir()
        (self.root / "proofs").mkdir()
        (self.env / "network.json").write_text("{}")

        pins = seed.load_pincode_csv(pincode_csv) if pincode_csv else seed.generate_pincodes()
        seed.write_pincodes_csv(pins, self.refdata / "pincodes.csv")
        loaded = dt.datetime.combine(start_date - dt.timedelta(days=90), dt.time(10, 0), IST)
        self._log_jsonl(self.refdata / "versions.jsonl", {
            "dataset": "ref.pincodes", "version": "2026.09", "loaded_at": loaded.isoformat(),
            "rows": len(pins), "source": "All India Pincode Directory (synthetic sample)"})

        # pipeline repo history: a few benign commits weeks before the demo window
        shutil.copytree(TEMPLATE, self.repo, dirs_exist_ok=True)
        (self.repo / ".gitignore").write_text("dbt/target/\ndbt/logs/\n__pycache__/\n")
        self.git("init", "-q", "-b", "main")
        t0 = dt.datetime.combine(start_date - dt.timedelta(days=40), dt.time(11, 0), IST)
        self.commit("Initial shipment events pipeline", t0)
        self._edit("dbt/models/int_shipment_events_valid.sql", "-- Valid business events",
                   "-- Valid business events (TEST pings excluded)")
        self.commit("int: document TEST exclusion", t0 + dt.timedelta(days=12),
                    "Arjun Mehta <arjun@shipco.example>")
        self._edit("config.yaml", "max_retries: 2", "max_retries: 3", must=False)
        self._edit("dbt/models/fct_shipment_events.sql", "-- Daily partition",
                   "-- Daily partition (delete+insert by batch)")
        self.commit("fct: clarify partition strategy", t0 + dt.timedelta(days=25),
                    "Arjun Mehta <arjun@shipco.example>")
        self.apply_iam(t0 + dt.timedelta(minutes=5), actor="terraform")

        con = duckdb.connect(str(self.warehouse))
        con.execute("create schema raw; create schema ref; create schema ops;")
        con.execute("""create table raw.ingested_events (
            event_id varchar, shipment_id varchar, status varchar, event_ts varchar,
            origin_pin varchar, dest_pin varchar, region varchar, weight_kg double,
            payment_mode varchar, shipper_gstin varchar, consignee_mobile varchar,
            consignee_kyc varchar, batch_date date, run_id varchar)""")
        con.execute(f"create table ref.pincodes as select * from read_csv('{self.refdata / 'pincodes.csv'}', all_varchar=true)")
        con.execute("create table ref.holidays (holiday_date date, name varchar)")
        con.executemany("insert into ref.holidays values (?, ?)", HOLIDAYS)
        con.execute("""create table ops.pipeline_runs (
            run_id varchar, batch_date date, started_at timestamp, finished_at timestamp,
            git_sha varchar, config_version integer, rows_landed integer, rows_ingested integer,
            retries integer, warnings integer, status varchar)""")
        con.close()

    def _edit(self, rel: str, old: str, new: str, must: bool = True) -> None:
        p = self.repo / rel
        text = p.read_text()
        if old not in text:
            if must:
                raise ValueError(f"{old!r} not found in {rel}")
            return
        p.write_text(text.replace(old, new, 1))

    @staticmethod
    def _log_jsonl(path: Path, rec: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(json.dumps(rec) + "\n")

    # ---------- IAM (simulated cloud bucket policy, applied from infra/iam.tf) ----------
    def apply_iam(self, when: dt.datetime, actor: str = "terraform") -> None:
        tf = (self.repo / "infra" / "iam.tf").read_text()
        prefixes = re.findall(r'"(landing/[a-z]+/)"', tf)
        sa = re.search(r'service_account\s*=\s*"([^"]+)"', tf).group(1)
        path = self.iam / "effective_grants.json"
        before = set(json.loads(path.read_text()).get(sa, [])) if path.exists() else set()
        path.write_text(json.dumps({sa: sorted(prefixes)}, indent=2))
        commit = self.git("rev-parse", "--short", "HEAD") if (self.repo / ".git").exists() else None
        self._log_jsonl(self.iam / "audit.jsonl", {
            "ts": when.isoformat(), "actor": actor, "action": "SetIamPolicy", "principal": sa,
            "resource": "landing_bucket", "added": sorted(set(prefixes) - before),
            "removed": sorted(before - set(prefixes)), "source_commit": commit})

    # ---------- landing ----------
    def land(self, batch_date: dt.date, events: list[dict], part_size: int = 1000) -> None:
        day = self.landing / str(batch_date)
        day.mkdir(parents=True, exist_ok=True)
        by_region: dict[str, list[dict]] = {}
        for e in events:
            by_region.setdefault(e["region"], []).append(e)
        for region, evs in sorted(by_region.items()):
            rdir = day / region
            rdir.mkdir(parents=True, exist_ok=True)
            for i in range(0, len(evs), part_size):
                with (rdir / f"part-{i // part_size:03d}.jsonl").open("w") as f:
                    for e in evs[i:i + part_size]:
                        f.write(json.dumps(e) + "\n")
        manifest = {"batch_date": str(batch_date), "total_events": len(events),
                    "regions": {r: len(v) for r, v in sorted(by_region.items())},
                    "shipments": len({e["shipment_id"] for e in events})}
        (day / "manifest.json").write_text(json.dumps(manifest, indent=2))

    def set_flaky(self, batch_date: dt.date, offsets: list[int]) -> None:
        p = self.env / "network.json"
        data = json.loads(p.read_text())
        data[str(batch_date)] = offsets
        p.write_text(json.dumps(data, indent=2))

    # ---------- run ----------
    def run_batch(self, batch_date: dt.date) -> dict:
        started = dt.datetime.combine(batch_date + dt.timedelta(days=1), dt.time(0, 30), IST)
        run_id = f"run-{batch_date:%Y%m%d}-0030"
        log_path = self.logs / f"{run_id}.jsonl"
        clock = [started]
        counters = {"warning": 0, "retry": 0}

        def log(level: str, event: str, **fields):
            clock[0] += dt.timedelta(seconds=2)
            counters["warning"] += level == "warning"
            counters["retry"] += event == "retry"
            self._log_jsonl(log_path, {"ts": clock[0].isoformat(), "level": level, "run_id": run_id,
                                       "stage": "ingest", "event": event, **fields})

        sha = self.head()
        spec = importlib.util.spec_from_file_location(f"ingest_{sha[:8]}_{run_id}", self.repo / "ingest.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        flaky = json.loads((self.env / "network.json").read_text()).get(str(batch_date), [])
        log("info", "run_started", batch_date=str(batch_date), git_sha=sha[:10])
        stats = mod.run(batch_date=batch_date, landing_root=self.landing, warehouse=self.warehouse,
                        run_id=run_id, grants_path=self.iam / "effective_grants.json",
                        flaky_offsets=flaky, log=log)
        dbt_ok = self.run_dbt(batch_date)
        log("info" if dbt_ok else "error", "dbt_run", success=dbt_ok)
        manifest = json.loads((self.landing / str(batch_date) / "manifest.json").read_text())
        import yaml
        cfg_version = yaml.safe_load((self.repo / "config.yaml").read_text())["version"]
        con = duckdb.connect(str(self.warehouse))
        con.execute("insert into ops.pipeline_runs values (?,?,?,?,?,?,?,?,?,?,?)", [
            run_id, batch_date, started.astimezone(dt.timezone.utc).replace(tzinfo=None),
            clock[0].astimezone(dt.timezone.utc).replace(tzinfo=None), sha, cfg_version,
            manifest["total_events"], stats["rows_written"], counters["retry"], counters["warning"],
            "success" if dbt_ok else "failed"])
        con.close()
        return {"run_id": run_id, "git_sha": sha, **stats}

    def run_dbt(self, batch_date: dt.date) -> bool:
        env = dict(os.environ, CHRONICLE_WAREHOUSE=str(self.warehouse), DO_NOT_TRACK="1",
                   DBT_SEND_ANONYMOUS_USAGE_STATS="false")
        dbt_bin = Path(sys.executable).parent / "dbt"
        res = subprocess.run([
            str(dbt_bin), "run", "--quiet", "--project-dir", str(self.repo / "dbt"),
            "--profiles-dir", str(self.repo / "dbt"), "--target-path", str(self.dbt_target),
            "--log-path", str(self.root / "dbt_logs"), "--vars", json.dumps({"batch_date": str(batch_date)})],
            env=env, capture_output=True, text=True)
        if res.returncode != 0:
            (self.root / "dbt_logs").mkdir(exist_ok=True)
            (self.root / "dbt_logs" / f"failed-{batch_date}.txt").write_text(res.stdout + res.stderr)
        return res.returncode == 0
