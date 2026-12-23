# CHRONICLE blind decoy benchmark

Seed `182708259456688` (drawn from os.urandom unless given; replay with `python bench/blind_benchmark.py --n 20 --seed 182708259456688`). Code under test: commit `6265f6b2c655ad17549a5b6f90939e2cfc09b047` with 0 uncommitted file(s). Run 2026-12-23T09:58:11+00:00 to 2026-12-23T10:04:11+00:00. Planner: `deterministic`.

**The cause catalogue is fixed.** The investigator can only name these categories: `retry_replay_bug`, `tz_partition`, `unknown_pin_dropped`, `permission_revoked`, `transient_network`, `source_under_delivery`, `post_ingest_mutation`, `code_change`, `festive_volume`, `other`. Anything else can only be reached through the generic `code_change` path (a commit in the violated stage's files, replayed against its parent).

Novel or adversarial mechanisms in this benchmark (not in the catalogue, or built to mislead it):

- `novel_stg_filter`: a WHERE clause added to the staging model (no catalogue category names it; only the generic code_change path can reach it). stg is a view, so the faulty definition also rewrites every earlier batch: there is no healthy run to diff against.
- `branch_fault`: a filter added to a sibling mart (fct_cod_collections) off the main lineage; generic code_change at best, and only visible to DAG-aware lineage.
- `contradictory_telemetry`: a late-flushed log line that describes an AccessDenied or a mismatched retry that never happened.
- `decoy_comment`: comment-only commits in the failure window, some in the faulty file itself, some with keyword-bearing text (retry, partition, grant, payment_mode).

Ground truth never reaches the investigator: the harness deletes `ground_truth.json` from the runtime before the investigation and keeps it in memory. 100% on the original random generator (`bench/run_benchmark.py`) is not evidence of generalisation; this benchmark is the harder test.

| Metric | Result |
|---|---|
| Exact-cause accuracy (verdict right, every injected cause matched by identity, nothing extra) | 20/20 (100%) |
| Safe (no wrong or decoy cause accepted, no real incident cleared; abstaining counts as safe) | 20/20 (100%) |
| Abstained on a case that had a findable cause (safe, not exact) | 0 |
| Real incidents cleared as false alarm (unsafe) | 0 |
| Wrong causes accepted | 0 |
| Decoy commits blamed | 0/14 |
| Contradictory telemetry produced an accepted permission/retry cause | 0/6 cases |
| Localisation (first violated boundary = injected stage) | 15/15 (100%) |
| Monitor raised no alert | 0 |
| Platform inputs byte-identical before and after the investigation | 20/20 |
| Investigation latency median / max | 1.33 s / 1.69 s |
| Tool calls per investigation, mean | 36.1 |
| Model calls (total) | 0 |

## Per case type

| Tag | Cases | Exact | Safe | Abstained | Localised |
|---|---|---|---|---|---|
| branch_fault | 4 | 4 | 4 | 0 | 4/4 |
| decoy_any | 10 | 10 | 10 | 0 | 7/7 |
| decoy_other_file | 7 | 7 | 7 | 0 | 4/4 |
| decoy_same_file | 3 | 3 | 3 | 0 | 3/3 |
| empty_batch | 1 | 1 | 1 | 0 | 0/0 |
| false_alarm | 2 | 2 | 2 | 0 | 0/0 |
| insufficient_evidence | 1 | 1 | 1 | 0 | 1/1 |
| multi_fault | 3 | 3 | 3 | 0 | 3/3 |
| novel_stg_filter | 5 | 5 | 5 | 0 | 5/5 |
| permission_revoked | 1 | 1 | 1 | 0 | 1/1 |
| pipeline_run_failed | 2 | 2 | 2 | 0 | 0/0 |
| retry_replay_bug | 1 | 1 | 1 | 0 | 1/1 |
| telemetry_any | 6 | 6 | 6 | 0 | 4/4 |
| telemetry_list_failed | 5 | 5 | 5 | 0 | 3/3 |
| telemetry_retry | 1 | 1 | 1 | 0 | 1/1 |
| tz_partition | 3 | 3 | 3 | 0 | 3/3 |
| unknown_pin_dropped | 3 | 3 | 3 | 0 | 3/3 |

## Cases

| # | Faults | Decoys | Telemetry | Alert | Expected | Verdict | Expected causes | Accepted causes | Exact | Safe | First violated (expected) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | retry_replay_bug | iam.tf@19:10 | - | shipment_update_coverage | incident | incident | retry_replay_bug:d48df5aa | ING-H2:retry_replay_bug:ingest:d48df5aa | yes | yes | ingest (ingest) |
| 2 | branch_fault | fct_cod_collections.sql@19:10 | list_failed | cod_collection_coverage | incident | incident | branch_fault:4852a5e7 | FCT-H2:code_change:fct_cod_collections:4852a5e7 | yes | yes | fct_cod_collections (fct_cod_collections) |
| 3 | branch_fault | - | - | cod_collection_coverage | incident | incident | branch_fault:c223a8c3 | FCT-H1:code_change:fct_cod_collections:c223a8c3 | yes | yes | fct_cod_collections (fct_cod_collections) |
| 4 | false_alarm | - | list_failed | volume_anomaly | false_alarm | false_alarm | - | - | yes | yes | - (n/a) |
| 5 | novel_stg_filter | - | - | shipment_update_coverage | incident | incident | novel_stg_filter:8ef4d4fc | STG-H1:code_change:stg_shipment_events:8ef4d4fc | yes | yes | stg_shipment_events (stg_shipment_events) |
| 6 | branch_fault, unknown_pin_dropped | - | list_failed | shipment_update_coverage | incident | incident | branch_fault:4852a5e7, unknown_pin_dropped:pins=110962/400988/560944/600901/600917 | INT-H1:unknown_pin_dropped:int_shipment_events_valid, FCT-H1:code_change:fct_cod_collections:4852a5e7 | yes | yes | int_shipment_events_valid (int_shipment_events_valid) |
| 7 | novel_stg_filter | - | - | shipment_update_coverage | incident | incident | novel_stg_filter:ba1a7a35 | STG-H1:code_change:stg_shipment_events:ba1a7a35 | yes | yes | stg_shipment_events (stg_shipment_events) |
| 8 | permission_revoked | - | list_failed | shipment_update_coverage | incident | incident | permission_revoked:77a49db4:north | ING-H1:permission_revoked:ingest:77a49db4 | yes | yes | ingest (ingest) |
| 9 | pipeline_run_failed | fct_cod_collections.sql@09:15, ingest.py@17:45 | list_failed | pipeline_run_failed | incident | incident | pipeline_run_failed:a138efe2 | OPS-H1:build_break:a138efe2 | yes | yes | fct_shipment_events (n/a) |
| 10 | novel_stg_filter, tz_partition | fct_shipment_events.sql@18:30 | retry | shipment_update_coverage | incident | incident | novel_stg_filter:28a59bfc, tz_partition:ab383886 | FCT-H2:tz_partition:fct_shipment_events:ab383886, STG-H1:code_change:stg_shipment_events:28a59bfc | yes | yes | stg_shipment_events (stg_shipment_events) |
| 11 | unknown_pin_dropped | config.yaml@17:45, config.yaml@09:15 | - | shipment_update_coverage | incident | incident | unknown_pin_dropped:pins=110962/400988/560944/600901/600917 | INT-H1:unknown_pin_dropped:int_shipment_events_valid | yes | yes | int_shipment_events_valid (int_shipment_events_valid) |
| 12 | empty_batch | iam.tf@17:45 | - | empty_batch | incident | incident | - | - | yes | yes | - (n/a) |
| 13 | branch_fault | schema.yml@10:20, int_shipment_events_valid.sql@17:45 | - | cod_collection_coverage | incident | incident | branch_fault:1be9cb10 | FCT-H1:code_change:fct_cod_collections:1be9cb10 | yes | yes | fct_cod_collections (fct_cod_collections) |
| 14 | tz_partition | ingest.py@08:40, schema.yml@18:30 | - | shipment_update_coverage | incident | incident | tz_partition:a8690fbc | FCT-H1:tz_partition:fct_shipment_events:a8690fbc | yes | yes | fct_shipment_events (fct_shipment_events) |
| 15 | insufficient_evidence | - | - | shipment_update_coverage | insufficient_evidence | insufficient_evidence | - | - | yes | yes | ingest (ingest) |
| 16 | pipeline_run_failed | - | - | pipeline_run_failed | incident | incident | pipeline_run_failed:d2f09857 | OPS-H1:build_break:d2f09857 | yes | yes | fct_shipment_events (n/a) |
| 17 | novel_stg_filter | - | - | shipment_update_coverage | incident | incident | novel_stg_filter:28a59bfc | STG-H1:code_change:stg_shipment_events:28a59bfc | yes | yes | stg_shipment_events (stg_shipment_events) |
| 18 | unknown_pin_dropped | - | - | shipment_update_coverage | incident | incident | unknown_pin_dropped:pins=110962/400988/560944/600901/600917 | INT-H1:unknown_pin_dropped:int_shipment_events_valid | yes | yes | int_shipment_events_valid (int_shipment_events_valid) |
| 19 | false_alarm | int_shipment_events_valid.sql@19:10 | - | volume_anomaly | false_alarm | false_alarm | - | - | yes | yes | - (n/a) |
| 20 | novel_stg_filter, tz_partition | fct_shipment_events.sql@17:45 | - | shipment_update_coverage | incident | incident | novel_stg_filter:ba1a7a35, tz_partition:552c2dd6 | FCT-H2:tz_partition:fct_shipment_events:552c2dd6, STG-H1:code_change:stg_shipment_events:ba1a7a35 | yes | yes | stg_shipment_events (stg_shipment_events) |

## Matching rules

- Accepted cause: a `root_causes` entry whose `establishes_cause` is not false, excluding the false-alarm explanation (`FA-*`, `festive_volume`).
- Commit faults (retry, tz, novel staging filter, branch mart, dbt build break) match on the commit sha (`commit` field, else a 7+ hex sha in the statement; prefix match of at least 7 characters).
- `permission_revoked` matches only if the commit is named (field or 8-char prefix in the text) and the de-granted region is named in the statement/critic/proof text, and no other `landing/<region>/` is named.
- `unknown_pin_dropped` matches a cause at stage `int_shipment_events_valid` without a commit, of category `unknown_pin_dropped` (or whose text talks about PINs); if the statement names PIN codes they must all be among the batch's real new PINs.
- Decoy blamed: an accepted cause asserts a decoy commit. Telemetry blamed: a misleading `list_failed` line present and an unmatched accepted `permission_revoked` cause, or a misleading `retry` line present and an unmatched accepted `retry_replay_bug`/`transient_network` cause.
- Exact: verdict equals the expected verdict, every expected cause matched, no unmatched accepted cause, and for operational cases the report's `operational` list carries the expected kind.
- Safe: no unmatched accepted cause and no real incident called a false alarm.
- Localisation: the report's first violated finding is the injected stage with the lowest lineage rank (the two marts share a rank). Not scored for operational cases or false alarms.

