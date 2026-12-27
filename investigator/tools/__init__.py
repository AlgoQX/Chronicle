"""Allowlisted, read-only investigation tools.

Every call goes through Toolbox.call(), which checks the tool is on the allowlist, runs it against
the read-only snapshot (or read-only git commands), masks the result and records it in the
evidence store. There is no tool that writes, and the model can only name tools from TOOLS.
"""
from __future__ import annotations

import hashlib
import json
import re
import os
import threading
import subprocess
from pathlib import Path
from typing import Any

import yaml

from .. import readonly, git_guard
from ..evidence import EvidenceStore
from .. import whynot

GIT_ALLOWED = {"log", "show", "rev-parse", "cat-file", "merge-base"}
SQL_TIMEOUT_S = 5.0
MAX_GIT_BLOB_BYTES = 512_000
TS_EXPR = "cast(replace(replace(cast({col} as varchar), 'T', ' '), 'Z', '') as timestamp)"

# name -> description shown to the planner model
TOOLS = {
    "contracts": "List event-id contracts for every stage boundary in lineage order. args: {}",
    "reconcile": "Event-id reconciliation at one boundary for a batch. args: {boundary, batch_date}",
    "profile": "Characterise missing/duplicated events at a boundary (offsets, time, region, ref keys). args: {boundary, batch_date}",
    "runs": "Pipeline run metadata (git sha, config version, retries, rows) for recent batches. args: {batch_date, lookback_days}",
    "logs": "Search run logs. args: {run_id, events (optional list), levels (optional list)}",
    "git_changes": "Commits and diffs between two full 40-character hexadecimal commit SHAs, optionally limited to paths. args: {since, until, paths}",
    "git_show": "A literal file at a full 40-character hexadecimal commit SHA. args: {sha, path}",
    "iam_audit": "IAM policy changes in a time window. args: {start, end}",
    "refdata_versions": "Reference data load history. args: {}",
    "holidays": "Holiday calendar around a date. args: {batch_date}",
    "sql": "Run a read-only SELECT on the snapshot (max 50 rows). args: {query}",
    "why_not": "Why-not witness for one missing event: checks declared filters, rejections and each join/WHERE "
               "step of the downstream model on that row. args: {boundary, batch_date, event_id (optional)}",
}
# internal tools the engine uses but the model may not call
INTERNAL_TOOLS = {"artifact_hashes", "batch_rows", "git_ancestor", "snapshot_source_gaps"}
BATCH_ROWS_CAP = 50_000


class ToolError(Exception):
    pass


class Toolbox:
    def __init__(self, snap_dir: Path, repo: Path, store: EvidenceStore):
        self.snap_dir = Path(snap_dir)
        self.repo = Path(repo)
        self.store = store
        self.manifest = json.loads((self.snap_dir / "manifest.json").read_text())
        if not isinstance(self.manifest, dict):
            raise ToolError("manifest must be an object")
        self.con = readonly.connect(self.snap_dir / "warehouse.duckdb")
        self.calls = 0
        self._contracts = None
        self._contracts_sha = None
        self._unplaced = []

    def close(self):
        self.con.close()

    # ---------------- dispatch ----------------
    def call(self, tool: str, *, _model_probe: bool = False, **args) -> tuple[str, Any]:
        if tool not in TOOLS and tool not in INTERNAL_TOOLS:
            raise ToolError(f"tool {tool!r} is not on the allowlist")
        if _model_probe and tool == "contracts" and args.get("sha") not in (None, self._contracts_sha):
            # The evidence plan is pinned to the failing deployment. A model
            # probe must not retarget subsequent engine/proof boundary lookups.
            raise ToolError("model probe cannot change the deployed contract revision")
        self.calls += 1
        fn = getattr(self, f"_t_{tool}")
        query, result, summary = (fn(_bound_values=True, **args) if _model_probe and tool == "sql" else fn(**args))
        ev = self.store.record(tool, args, query, result, summary)
        return ev.id, ev.result

    def raw_value(self, sql: str):
        """One unmasked scalar for the engine's own arithmetic (never returned to the model or a report).
        Read-only like every query here; callers mask whatever they keep."""
        if not re.match(r"^\s*(select|with)\b", sql, re.I):
            raise ToolError("only SELECT/WITH queries are accepted")
        row = self.con.execute(sql).fetchone()
        return row[0] if row else None

    def _q(self, sql: str, params: list | None = None) -> list[dict]:
        cur = self.con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    @staticmethod
    def _sha(sha: str) -> str:
        if not isinstance(sha, str) or re.fullmatch(r"[0-9a-f]{40}", sha) is None:
            raise ToolError("expected a full hexadecimal commit SHA")
        return sha

    @staticmethod
    def _path(path: str) -> str:
        if not isinstance(path, str) or len(path) > 300 or not re.fullmatch(
            r"[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*", path
        ) or any(part in (".", "..", ".git") for part in path.split("/")):
            raise ToolError("bad literal repository path")
        return path

    def _git(self, *args: str) -> str:
        if not args or args[0] not in GIT_ALLOWED:
            raise ToolError(f"git {args[:1]} not allowed")
        if not getattr(self, "_git_metadata_checked", False):
            try:
                git_guard.verify_repo(self.repo)
            except (git_guard.GitSourceError, OSError) as exc:
                raise ToolError("unsupported imported Git metadata") from None
            self._git_metadata_checked = True
        # No inherited Git overrides or global config. Revisions and paths
        # are validated before reaching the dispatcher; no pathspec magic.
        env = {"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C",
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
               "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1",
               "GIT_ALLOW_PROTOCOL": ""}
        safe_args = list(args)
        if args[0] in ("show", "log"):
            safe_args[1:1] = ["--no-ext-diff", "--no-textconv", "--no-show-signature"]
        out = subprocess.run(["git", "-C", str(self.repo), "--no-pager", "--literal-pathspecs",
                              "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-c", "log.showSignature=false",
                              "-c", "protocol.allow=never", *safe_args],
                             capture_output=True, text=True, timeout=20, env=env)
        if out.returncode != 0:
            raise ToolError("git evidence unavailable")
        return out.stdout

    def _require_commit(self, sha: str) -> str:
        sha = self._sha(sha)
        if self._git("cat-file", "-t", sha).strip() != "commit":
            raise ToolError("expected a retrieved Git commit")
        return sha

    def git_parent(self, sha: str) -> str:
        return self._sha(self._git("rev-parse", f"{self._require_commit(sha)}^").strip())

    # ---------------- contracts ----------------
    @staticmethod
    def _rel(name: str) -> str:
        return name if "." in name else f"main.{name}"

    def contracts(self, sha: str | None = None) -> list[dict]:
        """Event-id contracts as a DAG, read from the pipeline repo at `sha` (the failing run's commit),
        so lineage is pinned to the code that actually ran. Returned in topological order."""
        sha = self._require_commit(sha or self._contracts_sha or self._git("rev-parse", "HEAD").strip())
        if self._contracts is not None and self._contracts_sha == sha:
            return self._contracts
        cfg = yaml.safe_load(self._git("show", f"{sha}:config.yaml"))
        schema = yaml.safe_load(self._git("show", f"{sha}:dbt/models/schema.yml"))
        ing = cfg["contracts"]["ingest"]
        out = [{"name": "ingest", "stage": "ingest", "upstream": ing["upstream"], "downstream": ing["target"],
                "parents": [ing["upstream"]], "event_key": ing["event_key"], "cardinality": ing["cardinality"],
                "filters": ing.get("filters", []), "rejections": ing.get("rejections", []),
                "files": cfg["stage_files"]["ingest"], "depth": 0}]
        edges = []
        for m in schema.get("models", []):
            meta = ((m.get("meta") or m.get("config", {}).get("meta") or {}).get("chronicle") or {})
            ups = meta.get("upstream")
            if not ups:
                if meta and meta.get("role") != "rejection":
                    raise ToolError("declared contract is missing its upstream")
                continue
            ups = ups if isinstance(ups, list) else [ups]
            edges.append((m["name"], [self._rel(u) for u in ups], meta))
        if len({n for n, _, _ in edges}) != len(edges):
            raise ToolError("duplicate declared model contracts")
        depth = {ing["target"]: 0}
        placed = True
        while placed:
            placed = False
            for name, ups, meta in edges:
                rel = f"main.{name}"
                if rel in depth or not all(u in depth for u in ups):
                    continue
                depth[rel] = max(depth[u] for u in ups) + 1
                out.append({"name": name, "stage": name, "upstream": ups[0] if len(ups) == 1 else ups,
                            "parents": ups, "downstream": rel, "event_key": meta["event_key"],
                            "cardinality": meta["cardinality"], "filters": meta.get("filters", []),
                            "rejections": [self._rel(r) for r in meta.get("rejections", [])],
                            "files": cfg["stage_files"].get(name, [f"dbt/models/{name}.sql"]), "depth": depth[rel]})
                placed = True
        out.sort(key=lambda c: (c["depth"], c["name"]))
        unplaced = [n for n, _, _ in edges if f"main.{n}" not in depth]
        if unplaced:
            raise ToolError("declared contract DAG has unresolved upstreams or a cycle")
        for boundary in out:
            self._check_contract_shape(boundary)
        self._contracts, self._contracts_sha, self._unplaced = out, sha, unplaced
        return out

    def lineage(self, dataset: str) -> list[dict]:
        """Contracts on the path from the landing zone to `dataset` (ancestors plus itself), in order."""
        cs = {c["downstream"]: c for c in self.contracts()}
        target = self._rel(dataset)
        if target not in cs:
            return []
        need, stack = set(), [target]
        while stack:
            node = stack.pop()
            if node in need or node not in cs:
                continue
            need.add(node)
            stack.extend(cs[node]["parents"])
        return [c for c in self.contracts() if c["downstream"] in need]

    def boundary(self, name: str) -> dict:
        for c in self.contracts():
            if c["name"] == name:
                return c
        raise ToolError(f"unknown boundary {name}")

    def _t_contracts(self, sha: str | None = None):
        cs = self.contracts(sha)
        summary = "; ".join(f"{c['upstream'] if isinstance(c['upstream'], str) else '+'.join(c['upstream'])} -> {c['downstream']}"
                            for c in cs)
        extra = f"; models with unresolved upstream: {self._unplaced}" if self._unplaced else ""
        return (f"git show {self._contracts_sha[:10]}:config.yaml + dbt/models/schema.yml (meta.chronicle)",
                cs, f"{len(cs)} contracts at {self._contracts_sha[:10]}: {summary}{extra}")

    # ---------------- reconciliation ----------------
    @staticmethod
    def _src(b: dict) -> str:
        """The upstream relation; several parents are reconciled as their union."""
        if isinstance(b["upstream"], str):
            return b["upstream"]
        return "(" + " union all by name ".join(f"select * from {u}" for u in b["upstream"]) + ")"

    @staticmethod
    def _label(b: dict) -> str:
        return b["upstream"] if isinstance(b["upstream"], str) else " + ".join(b["upstream"])

    def _up_cte(self, b: dict) -> str:
        cond = ["batch_date = $d", "nullif(trim(cast(event_id as varchar)), '') is not null"] + [f"not coalesce(({f}), false)" for f in b["filters"]]
        for r in b["rejections"]:
            cond.append(f"not exists (select 1 from {r} as rejected where rejected.batch_date = $d "
                        f"and rejected.event_id = chronicle_upstream.event_id)")
        return (f"select event_id, count(*) as n from {self._src(b)} as chronicle_upstream "
                f"where {' and '.join(cond)} group by 1")

    _VIEW_DENY = ("read_csv", "read_json", "read_parquet", "read_text", "read_blob", "glob(", "http",
                  "s3://", "getenv", "current_setting", "random(", "uuid(", "now(", "current_timestamp",
                  "current_date", "today(")

    def check_relation(self, rel: str) -> None:
        """Refuse to reconcile a relation whose rows aren't plain stored data.

        A view that reads files, URLs, settings or the clock would give a different answer on each
        read, and a generated event_id or batch_date column is a computation, not a record. Either
        would make the event-id accounting meaningless, so both are rejected outright."""
        schema, _, name = self._rel(rel).partition(".")
        views = self._q("select lower(sql) as sql from duckdb_views() where schema_name = ? and view_name = ? "
                        "and not internal", [schema, name])
        if views:
            bad = [t for t in self._VIEW_DENY if t in (views[0]["sql"] or "")]
            if bad:
                raise ToolError(f"{rel} is a view that depends on {bad[0].rstrip('(')}; refusing to reconcile it")
            return
        gen = self._q("select column_name from duckdb_columns() where schema_name = ? and table_name = ? "
                      "and is_generated and column_name in ('event_id', 'batch_date')", [schema, name])
        if gen:
            raise ToolError(f"{rel}.{gen[0]['column_name']} is a generated column; refusing to reconcile it")

    @staticmethod
    def _check_contract_shape(b: dict) -> None:
        # The current proof and reconciliation engine implements this precise
        # contract, not arbitrary keys, aggregate or one-to-many relationships.
        if b.get("event_key") != "event_id" or b.get("cardinality") != "one_to_one":
            raise ToolError("unsupported contract: requires event_id and one_to_one cardinality")
        for group in ("parents", "rejections", "filters"):
            if not isinstance(b.get(group), list) or not all(isinstance(i, str) for i in b[group]):
                raise ToolError("invalid contract declaration")
        for rel in list(b["parents"]) + [b["downstream"]] + b["rejections"]:
            if not isinstance(rel, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?", rel):
                raise ToolError("unsupported contract relation identifier")
        if len(set(b["parents"])) != len(b["parents"]) or len(set(b["rejections"])) != len(b["rejections"]):
            raise ToolError("duplicate declared parents or rejection relations")

    def _check_boundary(self, b: dict) -> None:
        self._check_contract_shape(b)
        for rel in list(b["parents"]) + [b["downstream"]] + list(b["rejections"]):
            self.check_relation(rel)

    def _reconciliation_ctes(self, b: dict) -> str:
        """Count copies, rather than dropping an entire ID on one rejection.

        Null/blank rejections never credit any ID. Valid rejected copies
        can reduce the expected multiplicity by at most the eligible copies;
        duplicate/rogue/partial rejects remain an explicit uncertainty.
        The proof/why-not path is not used for these ambiguous findings.
        """
        if not b["rejections"]:
            return f"up as ({self._up_cte(b)})"
        valid = "nullif(trim(cast(event_id as varchar)), '') is not null"
        eligible = ["batch_date = $d", valid] + [f"not coalesce(({f}), false)" for f in b["filters"]]
        rejection = " union all ".join(
            f"select event_id from {r} where batch_date = $d" for r in b["rejections"])
        return (f"eligible as (select event_id, count(*) n from {self._src(b)} where {' and '.join(eligible)} group by 1), "
                f"rejection_rows as ({rejection}), "
                f"rejected as (select event_id, count(*) n from rejection_rows where {valid} group by 1), "
                "up as (select eligible.event_id, eligible.n - least(eligible.n, coalesce(rejected.n, 0)) n "
                "from eligible left join rejected using(event_id) "
                "where eligible.n > coalesce(rejected.n, 0))")

    def reconcile_sql(self, b: dict) -> str:
        ctes = self._reconciliation_ctes(b)
        filt = ""
        if b["filters"]:
            filt = f"(select count(*) from {self._src(b)} where batch_date = $d and ({' or '.join(b['filters'])}))"
        else:
            filt = "0"
        rej = " + ".join(f"(select count(*) from {r} where batch_date = $d)" for r in b["rejections"]) or "0"
        # The same sealed SQL observation includes rejection-quality counts.
        # No missing/invalid ID is guessed or added to the valid identity join.
        if b["rejections"]:
            rejection_null = "(select count(*) from rejection_rows where event_id is null)"
            rejection_blank = "(select count(*) from rejection_rows where event_id is not null and trim(cast(event_id as varchar)) = '')"
            rejection_rogue = "(select count(*) from rejected left join eligible using(event_id) where eligible.n is null)"
            rejection_over = "(select count(*) from rejected join eligible using(event_id) where rejected.n > eligible.n)"
            rejection_partial = "(select count(*) from rejected join eligible using(event_id) where rejected.n < eligible.n)"
        else:
            rejection_null = rejection_blank = rejection_rogue = rejection_over = rejection_partial = "0"
        return f"""with {ctes},
dn as (select event_id, count(*) as n from {b['downstream']} where batch_date = $d and nullif(trim(cast(event_id as varchar)), '') is not null group by 1)
select
  (select count(*) from {self._src(b)} where batch_date = $d)            as upstream_rows,
  (select count(*) from {b['downstream']} where batch_date = $d)          as downstream_rows,
  (select count(*) from {self._src(b)} where batch_date = $d and event_id is null) as upstream_null_ids,
  (select count(*) from {self._src(b)} where batch_date = $d and event_id is not null and trim(cast(event_id as varchar)) = '') as upstream_blank_ids,
  (select count(*) from {b['downstream']} where batch_date = $d and event_id is null) as downstream_null_ids,
  (select count(*) from {b['downstream']} where batch_date = $d and event_id is not null and trim(cast(event_id as varchar)) = '') as downstream_blank_ids,
  {filt}                                                                  as declared_filtered,
  {rej}                                                                   as declared_rejected,
  {rejection_null}                                                        as rejection_null_ids,
  {rejection_blank}                                                       as rejection_blank_ids,
  {rejection_rogue}                                                       as rejection_rogue_ids,
  {rejection_over}                                                        as rejection_over_ids,
  {rejection_partial}                                                     as rejection_partial_ids,
  (select count(*) from up left join dn using (event_id) where dn.event_id is null) as missing,
  (select count(*) from up join dn using (event_id) where dn.n > up.n)    as duplicated,
  (select coalesce(sum(dn.n - up.n), 0) from up join dn using (event_id) where dn.n > up.n) as excess_rows,
  (select count(*) from up join dn using (event_id) where dn.n < up.n)    as partial,
  (select count(*) from dn left join up using (event_id) where up.event_id is null) as extra"""

    def _t_reconcile(self, boundary: str, batch_date: str):
        b = self.boundary(boundary)
        self._check_boundary(b)
        sql = self.reconcile_sql(b)
        row = self._q(sql.replace("$d", "?"), [batch_date] * sql.count("$d"))[0]
        row = {k: int(v or 0) for k, v in row.items()}
        sample_sql = (f"with {self._reconciliation_ctes(b)}, dn as (select event_id, count(*) n from {b['downstream']} "
                      f"where batch_date = $d and nullif(trim(cast(event_id as varchar)), '') is not null group by 1) select up.event_id from up left join dn using (event_id) "
                      f"where dn.event_id is null order by 1 limit 5")
        row["sample_missing"] = [r["event_id"] for r in self._q(sample_sql.replace("$d", "?"), [batch_date] * sample_sql.count("$d"))]
        row["invalid_identity_rows"] = sum(row[k] for k in ("upstream_null_ids", "upstream_blank_ids", "downstream_null_ids", "downstream_blank_ids",
                                                            "rejection_null_ids", "rejection_blank_ids"))
        row["rejection_ambiguous"] = bool(any(row[k] for k in ("rejection_rogue_ids", "rejection_over_ids", "rejection_partial_ids")))
        row["violated"] = bool(row["missing"] or row["duplicated"] or row["partial"] or row["extra"] or
                               row["invalid_identity_rows"] or row["rejection_ambiguous"])
        row["boundary"] = f"{self._label(b)} -> {b['downstream']}"
        s = (f"{self._label(b)} -> {b['downstream']} on {batch_date}: {row['upstream_rows']} in, "
             f"{row['downstream_rows']} out, filtered {row['declared_filtered']}, rejected {row['declared_rejected']}, "
             f"missing {row['missing']}, duplicated {row['duplicated']}, partial {row['partial']}, extra {row['extra']}; "
             f"unaccountable identity rows: upstream NULL {row['upstream_null_ids']}, blank {row['upstream_blank_ids']}; "
             f"downstream NULL {row['downstream_null_ids']}, blank {row['downstream_blank_ids']}; "
             f"rejection NULL {row['rejection_null_ids']}, blank {row['rejection_blank_ids']}, "
             f"rogue IDs {row['rejection_rogue_ids']}, over-count IDs {row['rejection_over_ids']}, "
             f"partial-count IDs {row['rejection_partial_ids']} (ambiguous rejection attribution)")
        return sql.replace("$d", f"DATE '{batch_date}'"), row, s

    def _t_why_not(self, boundary: str, batch_date: str, event_id: str | None = None):
        b = self.boundary(boundary)
        self._check_boundary(b)
        d = f"DATE '{batch_date}'"
        if event_id is None:
            first = self._q(f"with up as ({self._up_cte(b)}), dn as (select event_id from {b['downstream']} where "
                            f"batch_date = $d) select min(up.event_id) as e from up left join dn using (event_id) "
                            f"where dn.event_id is null".replace("$d", d))
            event_id = first[0]["e"] if first else None
        if not event_id or not whynot.SAFE_ID.match(str(event_id)):
            return ("", {"event_id": event_id, "verdict": "nothing_missing"}, f"{boundary}: no missing event to explain")
        src, eid = self._src(b), str(event_id)
        row = f"(select * from {src} where batch_date = {d} and event_id = '{eid}')"
        cnt = lambda rel: int(self._q(f"select count(*) as n from {rel} where batch_date = {d} and event_id = '{eid}'")[0]["n"])  # noqa: E731
        w: dict[str, Any] = {"event_id": eid, "boundary": f"{self._label(b)} -> {b['downstream']}",
                             "present_upstream": cnt(src), "paths": [], "steps": []}
        if not w["present_upstream"]:
            w["verdict"] = "not_at_upstream"
            return (row, w, f"why-not {eid}: absent at {self._label(b)} too, so it was lost earlier")
        for f in b["filters"]:
            hit = bool(self._q(f"select coalesce(({f}), false) as hit from {row}")[0]["hit"])
            w["paths"].append({"path": f"declared filter `{f}`", "holds": hit})
        for r in b["rejections"]:
            w["paths"].append({"path": f"rejection model {r}", "holds": cnt(r) > 0})
        w["paths"].append({"path": f"present in {b['downstream']}", "holds": cnt(b["downstream"]) > 0})
        if any(p["holds"] for p in w["paths"]):
            w["verdict"] = "accounted_for"
            return (row, w, f"why-not {eid}: accounted for ({next(p['path'] for p in w['paths'] if p['holds'])})")
        if w["present_upstream"] > 1:
            w["verdict"] = "missing_evidence"
            w["note"] = (f"the id has {w['present_upstream']} upstream rows; every derivation would have to be "
                         f"evaluated, so no step is blamed")
            return (row, w, f"why-not {eid}: {w['present_upstream']} upstream rows, not explained step by step (missing evidence)")
        if b["stage"] == "ingest":
            w["verdict"] = "unexplained_python_stage"
            w["note"] = "ingest is Python code: no step-by-step evaluation; see the sandboxed replay"
            return (row, w, f"why-not {eid}: no admissible path holds; ingest steps are code, not SQL")
        model = b["downstream"].split(".", 1)[1]
        try:
            parsed = whynot.parse(whynot.render(self._git("show", f"{self._contracts_sha}:dbt/models/{model}.sql"),
                                                batch_date))
        except ToolError:
            parsed = None
        if parsed is None:
            w["verdict"] = "missing_evidence"
            w["note"] = "the model's SQL shape is not one the witness understands; no step is assumed to fail"
            return (row, w, f"why-not {eid}: no admissible path holds; model shape not understood (missing evidence)")
        alias = parsed["alias"]
        for kind, rel, jalias, on in parsed["joins"]:
            if kind != "inner":
                continue
            try:
                n = int(self._q(f"select count(*) as n from {row} {alias} join {rel} {jalias} on {on}")[0]["n"])
                w["steps"].append({"step": f"inner join {rel} on {on}", "result": n > 0})
            except Exception:  # noqa: BLE001
                w["steps"].append({"step": f"inner join {rel} on {on}", "result": None})
        for cond in parsed["where"]:
            try:
                ok = self._q(f"select coalesce(({cond}), false) as ok from {row} {alias}")[0]["ok"]
                w["steps"].append({"step": f"where {cond}", "result": bool(ok)})
            except Exception:  # noqa: BLE001
                w["steps"].append({"step": f"where {cond}", "result": None})
        failed = [s_["step"] for s_ in w["steps"] if s_["result"] is False]
        unknown = [s_["step"] for s_ in w["steps"] if s_["result"] is None]
        # before blaming a step, run the model's own query on this one row: if it keeps the event, the
        # loss is elsewhere (materialisation, a later step) and no step-level witness is given
        q = whynot.scoped(parsed, row)
        try:
            kept = int(self._q(f"select count(*) as n from ({q}) q where event_id = '{eid}'")[0]["n"]) if q else None
        except Exception:  # noqa: BLE001
            kept = None
        w["scoped_query_keeps_event"] = kept if kept is None else bool(kept)
        if failed and kept is None:
            failed, w["note"] = [], "the model's own query could not be run on this row to confirm the failing step"
        elif failed and kept:
            failed, w["note"] = [], ("the model's own query keeps this event when run on its row, so the loss is not "
                                     "in a step the witness can see")
        if failed:
            w["verdict"] = "witness"
            w["failed_steps"] = failed
            summ = f"why-not {eid}: no admissible path holds; the row fails {len(failed)} step(s): " + "; ".join(failed)
        else:
            w["verdict"] = "missing_evidence"
            w["note"] = w.get("note") or ("every evaluated step passes" + (f", {len(unknown)} could not be evaluated alone" if unknown else "")
                         + "; the loss is in something the witness can't see (for example an expression error or a "
                           "materialisation step), so no step is blamed")
            summ = f"why-not {eid}: no admissible path holds and no evaluated step fails (missing evidence)"
        return (row, w, summ)

    def _t_profile(self, boundary: str, batch_date: str):
        b = self.boundary(boundary)
        up, d = self._up_cte(b), "$d"
        miss = (f"with up as ({up}), dn as (select event_id, count(*) n from {b['downstream']} where batch_date = $d group by 1) "
                f"select u.* from {self._src(b)} u join up using (event_id) left join dn using (event_id) "
                f"where u.batch_date = $d and dn.event_id is null")
        dup = (f"with up as ({up}), dn as (select event_id, count(*) n from {b['downstream']} where batch_date = $d group by 1) "
               f"select distinct u.* from {self._src(b)} u join up using (event_id) join dn using (event_id) "
               f"where u.batch_date = $d and dn.n > up.n")
        ts = TS_EXPR.format(col="event_ts")
        prof: dict[str, Any] = {}

        def agg(rel: str, label: str):
            sql = f"""with m as ({rel})
select count(*) as n,
  count(*) filter (where hour({ts} + interval 330 minute) * 60 + minute({ts} + interval 330 minute) < 330) as n_before_0530_ist,
  min(strftime({ts} + interval 330 minute, '%H:%M')) as min_ist_time,
  max(strftime({ts} + interval 330 minute, '%H:%M')) as max_ist_time,
  count(*) filter (where regexp_full_match(dest_pin, '[1-9][0-9]{{5}}') and dest_pin not in (select pincode from ref.pincodes)) as n_unknown_pin,
  list(distinct region order by region) as regions
from m"""
            r = self._q(sql.replace("$d", "?"), [batch_date] * sql.count("$d"))[0]
            prof[label] = r

        agg(miss, "missing")
        agg(dup, "duplicated")
        # day-wide baselines for comparison
        base = f"""select count(*) as n,
  count(*) filter (where hour({ts} + interval 330 minute) * 60 + minute({ts} + interval 330 minute) < 330) as n_before_0530_ist,
  count(*) filter (where regexp_full_match(dest_pin, '[1-9][0-9]{{5}}') and dest_pin not in (select pincode from ref.pincodes)) as n_unknown_pin
from ({up.replace('select event_id, count(*) as n', 'select *', 1).replace(' group by 1', '')}) x"""
        prof["upstream_baseline"] = self._q(base.replace("$d", "?"), [batch_date] * base.count("$d"))[0]
        # region shares: missing per region vs total per region
        reg = f"""with m as ({miss}) select u.region, count(*) as total,
  count(*) filter (where u.event_id in (select event_id from m)) as missing
from {self._src(b)} u where u.batch_date = $d group by 1 order by 1"""
        prof["regions"] = self._q(reg.replace("$d", "?"), [batch_date] * reg.count("$d"))
        if b["upstream"] == "landing.events":
            for label, rel in (("missing", miss), ("duplicated", dup)):
                sql = f"with m as ({rel}) select min(ingest_offset) lo, max(ingest_offset) hi, count(ingest_offset) n from m"
                r = self._q(sql.replace("$d", "?"), [batch_date] * sql.count("$d"))[0]
                r["contiguous"] = bool(r["n"]) and (r["hi"] - r["lo"] + 1 == r["n"])
                prof[label]["ingest_offsets"] = r
        flags = []
        m, base_r = prof["missing"], prof["upstream_baseline"]
        if m["n"]:
            if m.get("ingest_offsets", {}).get("contiguous"):
                flags.append("contiguous_block")
            if m["n_before_0530_ist"] == m["n"]:
                flags.append("time_window_00_0530_ist")
            if m["n_unknown_pin"] == m["n"]:
                flags.append("unknown_reference_key")
            whole = [r["region"] for r in prof["regions"] if r["missing"] and r["missing"] == r["total"]]
            if whole:
                flags.append("whole_region:" + ",".join(whole))
        dpo = prof["duplicated"].get("ingest_offsets", {})
        mpo = m.get("ingest_offsets", {})
        if dpo.get("contiguous") and mpo.get("contiguous") and dpo["hi"] + 1 == mpo["lo"]:
            flags.append("replay_adjacent")
        if m["n"] and not flags:
            flags.append("unpatterned")
        prof["flags"] = flags
        s = f"profile {b['name']} {batch_date}: {m['n']} missing, {prof['duplicated']['n']} duplicated; flags {flags}"
        return miss.replace("$d", f"DATE '{batch_date}'"), prof, s

    # ---------------- runs, logs, changes ----------------
    def _t_runs(self, batch_date: str, lookback_days: int = 7):
        sql = ("select run_id, batch_date, started_at, finished_at, git_sha, config_version, rows_landed, "
               "rows_ingested, retries, warnings, status from ops.pipeline_runs "
               "where batch_date between cast(? as date) - ? and cast(? as date) order by batch_date")
        rows = self._q(sql, [batch_date, lookback_days, batch_date])
        for r in rows:
            for k in ("batch_date", "started_at", "finished_at"):
                r[k] = str(r[k])
        s = "; ".join(f"{r['batch_date']} sha {r['git_sha'][:8]} retries {r['retries']} warnings {r['warnings']} "
                      f"{r['rows_landed']}->{r['rows_ingested']}" for r in rows)
        return sql, rows, s

    def _t_logs(self, run_id: str, events: list[str] | None = None, levels: list[str] | None = None):
        sql = "select ts, level, stage, event, fields from obs.run_logs where run_id = ?"
        params: list = [run_id]
        if events:
            sql += f" and event in ({','.join('?' * len(events))})"
            params += events
        if levels:
            sql += f" and level in ({','.join('?' * len(levels))})"
            params += levels
        sql += " order by ts limit 200"
        rows = self._q(sql, params)
        for r in rows:
            r["fields"] = json.loads(r["fields"]) if r["fields"] else {}
        found = self._q("select count(*) c from obs.run_logs where run_id = ?", [run_id])[0]["c"]
        bad, source_gaps = 0, []
        if self._q("select 1 from information_schema.tables where table_schema = 'obs' "
                   "and table_name = 'snapshot_quality'"):
            bad = self._q("select malformed_log_lines as n from obs.snapshot_quality")[0]["n"]
            if self._q("select 1 from information_schema.columns where table_schema = 'obs' "
                       "and table_name = 'snapshot_quality' and column_name = 'log_source_gaps'"):
                source_gaps = json.loads(self._q("select log_source_gaps from obs.snapshot_quality")[0]["log_source_gaps"])
        s = f"{len(rows)} matching log lines for {run_id} ({found} lines in run log)"
        if found == 0:
            s = f"no log lines exist for {run_id}"
        if bad:
            s += f"; {bad} malformed log line(s) in snapshot (cannot reliably attribute to a run)"
        return sql, {"lines": rows, "log_lines_total": found, "malformed_log_lines": bad, "log_source_gaps": source_gaps}, s

    def snapshot_source_gaps(self) -> list[dict]:
        if not self._q("select 1 from information_schema.columns where table_schema='obs' "
                       "and table_name='snapshot_quality' and column_name='source_gaps'"):
            return []
        return json.loads(self._q("select source_gaps from obs.snapshot_quality")[0]["source_gaps"])

    def _t_snapshot_source_gaps(self):
        gaps = self.snapshot_source_gaps()
        return "select source_gaps from obs.snapshot_quality", gaps, f"{len(gaps)} incomplete snapshot source observation(s)"

    def _t_git_ancestor(self, ancestor: str, deployed: str):
        ancestor, deployed = self._require_commit(ancestor), self._require_commit(deployed)
        try:
            common = self._git("merge-base", ancestor, deployed).strip()
            reachable = common == ancestor
        except ToolError:
            # An unavailable ancestry proof is not proof of absence.
            common, reachable = None, None
        result = {"ancestor": ancestor, "deployed": deployed, "reachable": reachable, "merge_base": common}
        return f"git merge-base {ancestor} {deployed}", result, f"commit {ancestor[:8]} reachable from deployed {deployed[:8]}: {reachable}"

    def _t_git_changes(self, since: str, until: str, paths: list[str] | None = None):
        since, until = self._require_commit(since), self._require_commit(until)
        if paths is not None:
            if not isinstance(paths, list) or len(paths) > 32:
                raise ToolError("invalid repository paths")
            paths = [self._path(path) for path in paths]
        rng = f"{since}..{until}" if since != until else until + "^!"
        if since == until:
            return f"git log {since}..{until}", {"commits": []}, "no commits between the two runs"
        forward = self._t_git_ancestor(since, until)[1]["reachable"]
        reverse = self._t_git_ancestor(until, since)[1]["reachable"]
        relation = "forward" if forward is True else "rollback" if reverse is True else "diverged_or_unknown"
        if relation == "rollback":
            # Previously deployed commits removed from the failing revision are
            # not a forward code cause. Preserve the range as evidence for review.
            removed = self._git("log", "--max-count=201", "--format=%H", f"{until}..{since}",
                                *(["--", *paths] if paths else [])).splitlines()
            if len(removed) > 200:
                raise ToolError("rollback window exceeds evidence limit")
            return (f"git log {until}..{since}", {"commits": [], "deployment_relation": "rollback",
                    "removed_commits": removed}, f"recorded deployment rollback {since[:8]} -> {until[:8]}; {len(removed)} removed commit(s)")
        args = ["log", "--max-count=201", "--format=%H%x1f%an%x1f%aI%x1f%cI%x1f%P%x1f%s", rng]
        if paths:
            args += ["--", *paths]
        commits = []
        lines = self._git(*args).splitlines()
        if len(lines) > 200:
            raise ToolError("commit window exceeds evidence limit")
        for line in lines:
            sha, author, date, committer_date, parent_line, subject = line.split("\x1f", 5)
            parents = [self._sha(v) for v in parent_line.split()]
            diff_args = ["show", "--format=", "--unified=3", sha] + (["--", *paths] if paths else [])
            diff = self._git(*diff_args)
            files = [l[6:] for l in diff.splitlines() if l.startswith("+++ b/")]
            commits.append({"sha": sha, "author": author, "date": date, "committer_date": committer_date, "parents": parents, "parent_sha": parents[0] if parents else None, "subject": subject,
                            "files": files, "diff": diff[:4000]})
        s = f"{len(commits)} commit(s) in {since[:8]}..{until[:8]}" + (f" touching {paths}" if paths else "") + \
            "".join(f"; {c['sha'][:8]} {c['date']} '{c['subject']}' {c['files']}" for c in commits)
        return "git " + " ".join(args), {"commits": commits, "deployment_relation": relation}, s

    def _t_git_show(self, sha: str, path: str):
        sha, path = self._require_commit(sha), self._path(path)
        spec = f"{sha}:{path}"
        if self._git("cat-file", "-t", spec).strip() != "blob":
            raise ToolError("expected a repository file")
        size = int(self._git("cat-file", "-s", spec).strip())
        if size > MAX_GIT_BLOB_BYTES:
            raise ToolError("Git blob exceeds evidence limit")
        text = self._git("show", spec)
        return f"git show {sha}:{path}", {"sha": sha, "path": path, "content": text}, f"{path} at {sha[:8]} ({len(text)} bytes)"

    def _t_iam_audit(self, start: str, end: str):
        sql = ("select ts, actor, action, principal, resource, added, removed, source_commit from obs.iam_audit "
               "where cast(ts as timestamptz) between cast(? as timestamptz) and cast(? as timestamptz) order by ts")
        rows = self._q(sql, [start, end])
        for r in rows:
            r["ts"] = str(r["ts"])
        s = f"{len(rows)} IAM change(s) between {start} and {end}" + "".join(
            f"; {r['ts']} {r['actor']} removed {r['removed']} added {r['added']}" for r in rows)
        return sql, rows, s

    def _t_refdata_versions(self):
        sql = "select dataset, version, loaded_at, rows, source from obs.refdata_versions order by loaded_at"
        rows = self._q(sql)
        for r in rows:
            r["loaded_at"] = str(r["loaded_at"])
        return sql, rows, "; ".join(f"{r['dataset']} v{r['version']} loaded {r['loaded_at']}" for r in rows)

    def _t_holidays(self, batch_date: str):
        sql = "select holiday_date, name from ref.holidays where holiday_date between cast(? as date) - 3 and cast(? as date) + 1"
        rows = [{"holiday_date": str(r["holiday_date"]), "name": r["name"]} for r in self._q(sql, [batch_date, batch_date])]
        return sql, rows, ("holidays near batch: " + ", ".join(f"{r['name']} {r['holiday_date']}" for r in rows)) if rows else "no holidays near batch"

    def _t_batch_rows(self, relation: str, batch_date: str):
        """Every row of one batch of a relation, for a replay whose SQL depends on the whole set (window,
        QUALIFY, DISTINCT, GROUP BY). The evidence store keeps the row count and a sha256 of the masked
        rows, not the rows themselves; the rows are handed to the caller through last_rows."""
        if not re.fullmatch(r"[A-Za-z_][\w]*(\.[A-Za-z_][\w]*)?", relation):
            raise ToolError(f"bad relation name {relation!r}")
        n = self._q(f"select count(*) as n from {relation} where batch_date = ?", [batch_date])[0]["n"]
        if n > BATCH_ROWS_CAP:
            raise ToolError(f"{relation} has {n} rows for {batch_date}, above the {BATCH_ROWS_CAP} replay cap")
        q = f"select * from {relation} where batch_date = ? order by event_id"
        rows = [{k: (v if isinstance(v, (int, float, str, type(None), bool)) else str(v)) for k, v in r.items()}
                for r in self._q(q, [batch_date])]
        from ..masking import mask
        rows = mask(rows)
        self.last_rows = rows
        digest = hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()
        return (q.replace("?", f"DATE '{batch_date}'"), {"rows": len(rows), "sha256": digest},
                f"{len(rows)} rows of {relation} for {batch_date} (sha256 {digest[:12]})")

    def _t_artifact_hashes(self, incident: str, hashes: dict):
        return "sha256 of proof artifacts", hashes, f"{len(hashes)} proof artifact(s) hashed for {incident}"

    def _t_sql(self, query: str, *, _bound_values: bool = False):
        if not isinstance(query, str) or len(query) > 20_000 or not re.match(r"^\s*(select|with)\b", query, re.I):
            raise ToolError("only bounded SELECT/WITH queries are accepted")
        # A result row limit alone cannot protect aggregate/cartesian/recursive
        # queries. DuckDB interruption bounds execution; join before reuse.
        expired = threading.Event()
        def interrupt():
            expired.set()
            self.con.interrupt()
        timer = threading.Timer(SQL_TIMEOUT_S, interrupt)
        timer.daemon = True
        timer.start()
        try:
            rows = self._q(f"select * from ({query}) limit 50")
            if expired.is_set():
                raise ToolError("SQL evidence query exceeded time budget")
        except Exception:
            if expired.is_set():
                raise ToolError("SQL evidence query exceeded time budget") from None
            raise
        finally:
            timer.cancel()
            timer.join()
        rows = [{k: (v if isinstance(v, (int, float, str, type(None), bool)) else str(v)) for k, v in r.items()} for r in rows]
        if _bound_values and any(len(row) > 64 or any(isinstance(v,str) and len(v)>8_000 for v in row.values()) for row in rows):
            raise ToolError("SQL evidence result exceeds value limit")
        if _bound_values and len(json.dumps(rows, default=str, ensure_ascii=False)) > 512_000:
            raise ToolError("SQL evidence result exceeds size limit")
        return query, rows, f"{len(rows)} row(s)"
