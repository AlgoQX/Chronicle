"""Small independent source-failure fixtures; no dbt build or external provider."""
import hashlib
import json
import shutil
import subprocess

import duckdb
import pytest

from investigator.evidence import verify_report
from investigator.graph import investigate
from investigator.llm import LLM
from investigator.tools import Toolbox, ToolError
from remediation import package

DAY = "2026-12-20"
PREV = "2026-12-19"
ALERT = {"batch_date": DAY, "name": "volume_anomaly", "dataset": "fct_shipment_events", "message": "synthetic volume alert"}
INPUTS = ("warehouse.duckdb", "dbt_target", "landing", "logs", "iam", "refdata", "pipeline_repo")


def _fingerprint(root):
    """Compare only original source files, never the investigator's output dirs."""
    out = {}
    for name in INPUTS:
        path = root / name
        files = [path] if path.is_symlink() or path.is_file() else list(path.rglob("*")) if path.is_dir() else []
        for f in sorted(files):
            if f.is_symlink():
                out[f.relative_to(root).as_posix()] = "link:" + str(f.readlink())
            elif f.is_file():
                out[f.relative_to(root).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for key in ("CHRONICLE_LLM_BASE_URL", "CHRONICLE_LLM_API_KEY", "CHRONICLE_LLM_MODEL", "CHRONICLE_PYTHON_REPLAY"):
        monkeypatch.delenv(key, raising=False)


def _source(root, days=None):
    days = days if days is not None else {DAY: 0}
    git = root / "pipeline_repo"
    (git / "dbt/models").mkdir(parents=True)
    (git / "config.yaml").write_text("contracts:\n  ingest:\n    upstream: landing.events\n    target: raw.ingested_events\n    event_key: event_id\n    cardinality: one_to_one\n  \nstage_files:\n  ingest: [ingest.py]\n")
    (git / "dbt/models/schema.yml").write_text("models:\n  - name: fct_shipment_events\n    meta:\n      chronicle:\n        upstream: raw.ingested_events\n        event_key: event_id\n        cardinality: one_to_one\n")
    subprocess.run(["git", "-C", str(git), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(git), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(git), "-c", "user.name=Synthetic QA", "-c", "user.email=qa@example.invalid",
                    "commit", "-qm", "test fixture"], check=True)
    sha = subprocess.check_output(["git", "-C", str(git), "rev-parse", "HEAD"], text=True).strip()
    con = duckdb.connect(str(root / "warehouse.duckdb"))
    con.execute("create schema raw; create schema ops; create schema ref")
    con.execute("create table raw.ingested_events(event_id varchar, batch_date date, region varchar)")
    con.execute("create table main.fct_shipment_events(event_id varchar, batch_date date, region varchar)")
    con.execute("create table ref.holidays(holiday_date date, name varchar)")
    con.execute("""create table ops.pipeline_runs(run_id varchar, batch_date date, started_at timestamp,
                 finished_at timestamp, git_sha varchar, config_version int, rows_landed int, rows_ingested int,
                 retries int, warnings int, status varchar)""")
    (root / "dbt_target").mkdir(); (root / "dbt_target/manifest.json").write_text("{}")
    for folder, name, record in (
        ("iam", "audit.jsonl", {"ts": f"{PREV}T00:00:00Z", "actor": "fixture", "action": "SetIamPolicy",
                                 "principal": "test", "resource": "landing", "added": ["landing/south/"],
                                 "removed": [], "source_commit": sha}),
        ("refdata", "versions.jsonl", {"dataset": "ref.pincodes", "version": "fixture", "loaded_at": f"{PREV}T00:00:00Z",
                                         "rows": 1, "source": "synthetic fixture"}),
    ):
        (root / folder).mkdir(); (root / folder / name).write_text(json.dumps(record) + "\n")
    (root / "logs").mkdir()
    for day, count in days.items():
        landing = root / "landing" / day
        landing.mkdir(parents=True)
        (landing / "manifest.json").write_text(json.dumps({"batch_date": day, "total_events": count,
                                                          "shipments": count, "regions": {"south": count} if count else {}}))
        con.execute("insert into ops.pipeline_runs values (?, ?, ?, ?, ?, 1, ?, ?, 0, 0, 'success')",
                    [f"run-{day}", day, f"{day} 00:00:00", f"{day} 00:01:00", sha, count, count])
        if count:
            rows = [{"event_id": f"ev-{day}-{i}", "region": "south"} for i in range(count)]
            (landing / "south").mkdir()
            (landing / "south/part-1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            for row in rows:
                for rel in ("raw.ingested_events", "main.fct_shipment_events"):
                    con.execute(f"insert into {rel} values (?, ?, ?)", [row["event_id"], day, "south"])
        rec = {"ts": f"{day}T00:01:00Z", "level": "info", "run_id": f"run-{day}", "stage": "ingest", "event": "write_complete"}
        (root / "logs" / f"{day}.jsonl").write_text(json.dumps(rec) + "\n")
    con.close()


def _report(root, expected):
    before = _fingerprint(root)
    r = investigate(dict(ALERT), root, label="malformed")
    assert r["verdict"] == expected
    assert _fingerprint(root) == before
    path = root / "reports" / f"{r['incident_id']}.json"
    persisted = json.loads(path.read_text())
    assert verify_report(persisted, evidence_log=path.with_suffix(".evidence.jsonl")) == []
    review = package.build(path, root)
    assert package.verify(review, root) == review
    assert review["gate"] == {"human_decision_required": True, "execution_enabled": False}
    return r, review


def _abstention(root, stage, failure):
    r, review = _report(root, "insufficient_evidence")
    assert not r["root_causes"] and not review["recommendations"]
    assert review["status"] == "insufficient_evidence"
    assert r["stats"]["llm_calls"] == 0
    assert any(e["tool"] == "investigation_evidence_gap" and e["args"] == {"stage": stage}
               and e["result"]["failure_type"] == failure and e["result"]["completed"] is False for e in r["evidence"])
    assert r["evidence_gaps"] and stage in r["summary"]
    return r


def test_missing_warehouse_seals_abstention(tmp_path, monkeypatch):
    # Even if a model is configured, no failure narrative may send a provider call.
    monkeypatch.setenv("CHRONICLE_LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setattr(LLM, "narrative", lambda *a: pytest.fail("model called on structural failure"))
    r = _abstention(tmp_path, "snapshot", "FileNotFoundError")
    assert r["stats"]["tool_calls"] == 0


def test_malformed_landing_seals_abstention(tmp_path):
    _source(tmp_path, {DAY: 1})
    (tmp_path / "landing" / DAY / "south/part-1.jsonl").write_text("{not-json}\n")
    _abstention(tmp_path, "snapshot", "JSONDecodeError")


def test_empty_landing_is_observed_zero_not_missing_schema(tmp_path):
    _source(tmp_path)
    r, review = _report(tmp_path, "incident")
    assert any(x["kind"] == "empty_batch" for x in r["operational"])
    assert not r["root_causes"] and not review["recommendations"]
    assert not any(e["tool"] == "investigation_evidence_gap" for e in r["evidence"])


def test_missing_runs_tool_seals_gap_without_raw_error_text(tmp_path, monkeypatch):
    _source(tmp_path, {DAY: 1})
    def fail(*a, **k):
        raise ToolError("PRIVATE_FIXTURE_SENTINEL_SHOULD_NOT_LEAK")
    monkeypatch.setattr(Toolbox, "_t_runs", fail)
    r = _abstention(tmp_path, "reconcile", "ToolError")
    assert "PRIVATE_FIXTURE_SENTINEL" not in json.dumps(r)


def test_operational_tool_failure_preserves_prior_evidence(tmp_path, monkeypatch):
    _source(tmp_path, {DAY: 1})
    def fail(*a, **k):
        raise ToolError("PRIVATE_FIXTURE_SENTINEL_SHOULD_NOT_LEAK")
    monkeypatch.setattr(Toolbox, "_t_logs", fail)
    r = _abstention(tmp_path, "operational", "ToolError")
    assert len(r["evidence"]) > 1
    assert "PRIVATE_FIXTURE_SENTINEL" not in json.dumps(r)


def test_malformed_run_log_is_gap_not_false_alarm(tmp_path):
    _source(tmp_path, {PREV: 1, DAY: 3})
    with (tmp_path / "logs" / f"{DAY}.jsonl").open("a") as f:
        f.write("{invalid-json}\n")
    r, review = _report(tmp_path, "insufficient_evidence")
    assert not r["root_causes"] and not review["recommendations"]
    marker = next(e["result"]["log_source_gaps"][0] for e in r["evidence"] if e["tool"] == "logs")
    assert marker == {"source": f"logs/{DAY}.jsonl", "batch_date": DAY, "line": 2,
                      "failure_type":"JSONDecodeError", "completed": False}
    assert any(f"logs/{DAY}.jsonl line 2" in g["gap"] for g in r["evidence_gaps"])


def test_valid_volume_spike_still_clears(tmp_path):
    _source(tmp_path, {PREV: 1, DAY: 3})
    r, review = _report(tmp_path, "false_alarm")
    assert review["status"] == "no_change" and not review["recommendations"]
    assert not any(e["tool"] == "investigation_evidence_gap" for e in r["evidence"])


@pytest.mark.parametrize("source,payload,failure,line", [
    (f"landing/{DAY}/manifest.json", None, "FileNotFoundError", None),
    (f"landing/{DAY}/south/part-1.jsonl", b'{"event_id":"valid","region":"south"}\n{', "JSONDecodeError", 2),
    ("iam/audit.jsonl", None, "FileNotFoundError", None),
    ("refdata/versions.jsonl", None, "FileNotFoundError", None),
    ("dbt_target/manifest.json", None, "FileNotFoundError", None),
    ("dbt_target/manifest.json", b'{', "JSONDecodeError", 1),
    (f"landing/{DAY}/manifest.json", b'{', "JSONDecodeError", 1),
    ("iam/audit.jsonl", b'{', "JSONDecodeError", 1),
    (f"landing/{DAY}/south/part-1.jsonl", b'[]\n', "NonObjectJSON", 1),
    (f"landing/{DAY}/south/part-1.jsonl", b'\xff\n', "UnicodeDecodeError", 1),
    (f"logs/{DAY}.jsonl", b'\xff\n', "UnicodeDecodeError", 1),
    ("refdata/versions.jsonl", b'{', "JSONDecodeError", 1),
    ("iam/audit.jsonl", b'', "EmptySource", None),
    ("refdata/versions.jsonl", b'\n  \n', "EmptySource", None),
])
def test_required_source_failure_has_precise_safe_locator(tmp_path, source, payload, failure, line):
    _source(tmp_path, {PREV: 1, DAY: 3})
    path = tmp_path / source
    if payload is None:
        path.unlink()
    else:
        path.write_bytes(payload)
    if source.startswith(("iam/", "refdata/")):
        r, review = _report(tmp_path, "insufficient_evidence")
        assert not r["root_causes"] and not review["recommendations"]
        marker = next(g for e in r["evidence"] if e["tool"] == "snapshot_source_gaps"
                      for g in e["result"] if g["source"] == source and g["failure_type"] == failure)
        assert marker.pop("scope") == source.split("/")[0]
    else:
        r = _abstention(tmp_path, "snapshot", failure)
        marker = next(e["result"] for e in r["evidence"] if e["tool"] == "investigation_evidence_gap")
    assert marker == {"failure_type": failure, "completed": False, "source": source, "batch_date": DAY, "line": line}
    assert any(source in g["gap"] for g in r["evidence_gaps"])


@pytest.mark.parametrize("mode", ["exact", "later_unchanged", "later_comment", "later_relation", "later_replace", "later_reintroduced", "generic", "wrong_model", "stale_revision", "comment_only", "gap_generic", "gap_exact"])
def test_failed_build_cites_exact_model_before_after(tmp_path, mode):
    _source(tmp_path, {PREV: 1, DAY: 1})
    git = tmp_path / "pipeline_repo"
    relative = "dbt/models/stg_shipment_events.sql"
    f = git / relative

    def commit_file(path, message):
        subprocess.run(["git", "-C", str(git), "add", path], check=True)
        subprocess.run(["git", "-C", str(git), "-c", "user.name=Synthetic QA", "-c", "user.email=qa@example.invalid",
                        "commit", "-qm", message], check=True)
        return subprocess.check_output(["git", "-C", str(git), "rev-parse", "HEAD"], text=True).strip()

    good_sql = "select\n    event_id,\n    batch_date\nfrom raw.ingested_events\n"
    if mode == "comment_only":
        good_sql += "/* synthetic comment\n*/\n"
    f.write_text(good_sql)
    before = commit_file(relative, "working model")
    faulty_sql = (good_sql.replace("/* synthetic comment\n", "/* synthetic comment\n    cod_amount,\n")
                  if mode == "comment_only" else good_sql.replace("    event_id,\n", "    event_id,\n    cod_amount,\n"))
    f.write_text(faulty_sql)
    after = commit_file(relative, "broken model")
    deployed = after
    if mode == "later_unchanged":
        (git / "README.md").write_text("unrelated synthetic documentation\n")
        deployed = commit_file("README.md", "unrelated docs")
    elif mode == "later_comment":
        f.write_text("-- synthetic review comment\n"+faulty_sql)
        deployed=commit_file(relative,"comment only")
    elif mode == "later_relation":
        f.write_text(faulty_sql.replace("raw.ingested_events","raw.other_events"))
        deployed=commit_file(relative,"replace source relation")
    elif mode == "later_replace":
        f.write_text(faulty_sql.replace("cod_amount,","cast(cod_amount as varchar),"))
        deployed=commit_file(relative,"replace projected expression")
    elif mode == "later_reintroduced":
        f.write_text(good_sql);commit_file(relative,"remove unsupported projection")
        f.write_text(faulty_sql);deployed=commit_file(relative,"reintroduce unsupported projection")
    elif mode == "stale_revision":
        f.write_text("select event_id, batch_date from raw.ingested_events\n")
        deployed = commit_file(relative, "remove unsupported projection")
    con = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    con.execute("update ops.pipeline_runs set git_sha=? where batch_date=?", [before, PREV])
    con.execute("update ops.pipeline_runs set git_sha=?, status='failed' where batch_date=?", [deployed, DAY]); con.close()
    (tmp_path / "dbt_logs").mkdir()
    model = "fct_shipment_events" if mode == "wrong_model" else "stg_shipment_events"
    error = f'Database Error in model {model} (models/{model}.sql)\nBinder Error: Referenced column "cod_amount" not found in FROM clause!\n'
    if mode in ("generic", "gap_generic"):
        error = 'Binder Error: column "cod_amount" not found\n'
    (tmp_path / "dbt_logs" / f"failed-{DAY}.txt").write_text(error)
    if mode in ("gap_generic", "gap_exact"):
        (tmp_path / "iam" / "audit.jsonl").write_text("")
    r, review = _report(tmp_path, "incident")
    if mode in ("later_replace", "later_reintroduced"):
        # Competing addition matches are explicitly ambiguous; record the
        # failed run but do not select either revision or recommend an edit.
        assert not any(c.get("establishes_cause") for c in r["root_causes"])
        assert not review["recommendations"]
        return
    lead = next(c for c in r["root_causes"] if c["category"] == "build_break")
    assert lead["stage"] == "stg_shipment_events" and lead["source_file"] == relative
    cited = [e for e in r["evidence"] if e["id"] in lead["supporting"] and e["tool"] == "git_show"]
    expected = {before, after, deployed} if mode in ("later_unchanged", "later_comment", "later_relation", "later_replace", "stale_revision") else {before, after}
    assert {e["result"]["sha"] for e in cited} == expected
    assert all(e["result"]["path"] == relative for e in cited)
    assert lead["proof"]["reproduced"] is False
    assert r["affected_dates"][0]["batch_date"] == DAY
    assert set(r["domains"]) >= {"operational"}
    assert {event["kind"] for event in r["timeline"]} >= {"run_started", "run_finished", "alert_received", "git_author_time"}
    assert r["causal_chain"][0]["reproduced"] is False
    exact = mode in ("exact", "later_unchanged", "later_comment", "gap_exact")
    assert lead["establishes_cause"] is exact
    if exact:
        assert lead["role"] == "cause"
        assert review["recommendations"] and review["recommendations"][0]["change_type"] == "operational_restore"
        assert review["recommendations"][0]["validation"]["status"] == "needs_review"
        assert not review["recommendations"][0]["approval_eligibility"]["eligible"]
    else:
        assert lead["role"] == "lead or observation" and lead["confidence"] <= .4
        assert not review["recommendations"]
    if mode in ("gap_generic", "gap_exact"):
        assert any("iam/audit.jsonl" in g["gap"] for g in r["evidence_gaps"])


@pytest.mark.parametrize("source,payload,failure", [
    (f"landing/{DAY}/manifest.json", b"[]", "NonObjectJSON"),
    ("dbt_target/manifest.json", b"[]", "NonObjectJSON"),
    (f"landing/{DAY}/manifest.json", b'{"batch_date":"2026-12-20","total_events":"PRIVATE_MALFORMED_COUNT_SENTINEL","shipments":1,"regions":{}}', "InvalidRequiredField"),
])
def test_manifest_shape_and_count_never_leaks(tmp_path, source, payload, failure):
    _source(tmp_path, {DAY: 1})
    (tmp_path / source).write_bytes(payload)
    r = _abstention(tmp_path, "snapshot", failure)
    assert "PRIVATE_MALFORMED_COUNT_SENTINEL" not in json.dumps(r)


def test_absent_logs_directory_is_explicit_gap(tmp_path):
    _source(tmp_path, {DAY: 1})
    shutil.rmtree(tmp_path / "logs")
    r = _abstention(tmp_path, "snapshot", "FileNotFoundError")
    assert any(e["result"].get("source") == "logs" for e in r["evidence"] if e["tool"] == "investigation_evidence_gap")


def test_absent_current_landing_day_not_observed_zero(tmp_path):
    _source(tmp_path, {PREV: 1, DAY: 3})
    shutil.rmtree(tmp_path / "landing" / DAY)
    r = _abstention(tmp_path, "snapshot", "FileNotFoundError")
    assert any(f"landing/{DAY}/manifest.json" in g["gap"] for g in r["evidence_gaps"])
    assert not r["findings"] and not r["operational"]
    assert "landed 0" not in r["summary"]


def test_linked_landing_outside_platform_refused_without_read(tmp_path):
    root = tmp_path / "platform"; root.mkdir()
    _source(root, {DAY: 1})
    outside = tmp_path / "outside"
    (root / "landing").rename(outside)
    (root / "landing").symlink_to(outside, target_is_directory=True)
    before = hashlib.sha256((outside / DAY / "manifest.json").read_bytes()).hexdigest()
    r = _abstention(root, "snapshot", "SymlinkSource")
    assert any(e["result"].get("source") == "landing" for e in r["evidence"] if e["tool"] == "investigation_evidence_gap")
    assert hashlib.sha256((outside / DAY / "manifest.json").read_bytes()).hexdigest() == before
    assert str(outside) not in json.dumps(r)


def test_blank_identity_does_not_hide_300_valid_losses_in_later_boundary(tmp_path):
    _source(tmp_path, {DAY: 301})
    landing = tmp_path / "landing" / DAY / "south/part-1.jsonl"
    with landing.open("a") as stream:
        stream.write(json.dumps({"event_id": None, "region": "south"}) + "\n")
        stream.write(json.dumps({"event_id": "", "region": "south"}) + "\n")
    manifest = tmp_path / "landing" / DAY / "manifest.json"
    m = json.loads(manifest.read_text()); m["total_events"] = 303; manifest.write_text(json.dumps(m))
    con = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    con.execute("insert into raw.ingested_events values (NULL, ?, 'south'), ('', ?, 'south')", [DAY, DAY])
    con.execute("delete from main.fct_shipment_events where event_id <> ?", [f"ev-{DAY}-0"])
    con.execute("update ops.pipeline_runs set rows_landed=303, rows_ingested=303 where batch_date=?", [DAY]); con.close()
    before = _fingerprint(tmp_path)
    r = investigate(dict(ALERT), tmp_path, label="invalid-identities")
    assert r["verdict"] == "incident" and not r["root_causes"] and _fingerprint(tmp_path) == before
    reconciliations = [e["result"] for e in r["evidence"] if e["tool"] == "reconcile"]
    assert any(x["upstream_null_ids"] == 1 and x["upstream_blank_ids"] == 1 for x in reconciliations)
    assert any(x["missing"] == 300 and x["extra"] == 0 for x in reconciliations)
    assert any(x["missing"] == 300 and x["upstream_null_ids"] == 1 for x in r["findings"])
    assert any("NULL or blank identity" in g["gap"] for g in r["evidence_gaps"])
    path = tmp_path / "reports" / f"{r['incident_id']}.json"
    assert verify_report(json.loads(path.read_text()), evidence_log=path.with_suffix(".evidence.jsonl")) == []

    review = package.build(path, tmp_path)
    assert review["status"] == "insufficient_evidence" and not review["recommendations"]
    assert package.verify(review, tmp_path) == review


def test_deployed_model_checks_every_intermediate_revision():
    from investigator.engine import _continuous_deployed_model, _unchanged_build_model
    code="{{ config(materialized='table') }}\nselect event_id, cod_amount from raw.ingested_events\n"
    comment=code.replace("select", "-- independent review note\nselect",1)
    assert _unchanged_build_model(code,comment,DAY)
    assert not _unchanged_build_model(code,comment.replace("review note","{{ dangerous() }}"),DAY)
    assert not _unchanged_build_model(code,code.replace("materialized='table'","materialized='view'"),DAY)
    commits=[{"sha":"new","parent_sha":"mid","parents":["mid"]},{"sha":"mid","parent_sha":"fault","parents":["fault"]}]
    class TB:
        def __init__(self,mid):self.mid=mid
        def call(self,name,sha,path):
            assert name=="git_show"; return sha,{"sha":sha,"path":path,"content":comment if sha=="new" else self.mid}
    assert _continuous_deployed_model(TB(code),commits,"fault","new","model.sql",code,DAY)==(True,["new","mid"])
    assert _continuous_deployed_model(TB(code.replace(", cod_amount","")),commits,"fault","new","model.sql",code,DAY)==(False,["new","mid"])
    assert not _continuous_deployed_model(TB(code),commits[:1],"fault","new","model.sql",code,DAY)[0]
