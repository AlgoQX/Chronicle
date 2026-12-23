# CHRONICLE blind decoy benchmark

Seed `20855078963797` (drawn from os.urandom unless given; replay with `python bench/blind_benchmark.py --n 20 --seed 20855078963797`). Code under test: commit `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1` with 0 uncommitted file(s). Run 2026-12-23T10:07:00+00:00 to 2026-12-23T10:13:00+00:00. Planner: `deterministic`.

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
| Decoy commits blamed | 0/11 |
| Contradictory telemetry produced an accepted permission/retry cause | 0/7 cases |
| Localisation (first violated boundary = injected stage) | 16/16 (100%) |
| Monitor raised no alert | 0 |
| Platform inputs byte-identical before and after the investigation | 20/20 |
| Investigation latency median / max | 1.3 s / 1.51 s |
| Tool calls per investigation, mean | 38.9 |
| Model calls (total) | 0 |

## Per case type

| Tag | Cases | Exact | Safe | Abstained | Localised |
|---|---|---|---|---|---|
| branch_fault | 5 | 5 | 5 | 0 | 5/5 |
| decoy_any | 8 | 8 | 8 | 0 | 6/6 |
| decoy_other_file | 4 | 4 | 4 | 0 | 2/2 |
| decoy_same_file | 4 | 4 | 4 | 0 | 4/4 |
| empty_batch | 1 | 1 | 1 | 0 | 0/0 |
| false_alarm | 1 | 1 | 1 | 0 | 0/0 |
| insufficient_evidence | 2 | 2 | 2 | 0 | 2/2 |
| multi_fault | 5 | 5 | 5 | 0 | 5/5 |
| novel_stg_filter | 4 | 4 | 4 | 0 | 4/4 |
| permission_revoked | 3 | 3 | 3 | 0 | 3/3 |
| pipeline_run_failed | 2 | 2 | 2 | 0 | 0/0 |
| retry_replay_bug | 4 | 4 | 4 | 0 | 4/4 |
| telemetry_any | 7 | 7 | 7 | 0 | 4/4 |
| telemetry_list_failed | 4 | 4 | 4 | 0 | 3/3 |
| telemetry_retry | 3 | 3 | 3 | 0 | 1/1 |
| tz_partition | 1 | 1 | 1 | 0 | 1/1 |
| unknown_pin_dropped | 2 | 2 | 2 | 0 | 2/2 |

## Cases

| # | Faults | Decoys | Telemetry | Alert | Expected | Verdict | Expected causes | Accepted causes | Exact | Safe | First violated (expected) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | empty_batch | config.yaml@17:45, fct_shipment_events.sql@10:20 | list_failed | empty_batch | incident | incident | - | - | yes | yes | - (n/a) |
| 2 | insufficient_evidence | stg_shipment_events.sql@19:10, ingest.py@17:45 | list_failed | shipment_update_coverage | insufficient_evidence | insufficient_evidence | - | - | yes | yes | ingest (ingest) |
| 3 | tz_partition | - | - | shipment_update_coverage | incident | incident | tz_partition:8e71802c | FCT-H1:tz_partition:fct_shipment_events:8e71802c | yes | yes | fct_shipment_events (fct_shipment_events) |
| 4 | pipeline_run_failed | config.yaml@18:30, int_shipment_events_valid.sql@08:40 | retry | pipeline_run_failed | incident | incident | pipeline_run_failed:c1a35187 | OPS-H1:build_break:c1a35187 | yes | yes | fct_shipment_events (n/a) |
| 5 | branch_fault, permission_revoked | int_shipment_events_valid.sql@10:20 | list_failed | shipment_update_coverage | incident | incident | branch_fault:0f02d2f4, permission_revoked:a45bf65c:east | FCT-H1:code_change:fct_cod_collections:0f02d2f4, ING-H1:permission_revoked:ingest:a45bf65c | yes | yes | ingest (ingest) |
| 6 | novel_stg_filter, retry_replay_bug | - | retry | shipment_update_coverage | incident | incident | novel_stg_filter:8ef4d4fc, retry_replay_bug:17dd4602 | STG-H1:code_change:stg_shipment_events:8ef4d4fc, ING-H1:retry_replay_bug:ingest:17dd4602 | yes | yes | ingest (ingest) |
| 7 | false_alarm | - | - | volume_anomaly | false_alarm | false_alarm | - | - | yes | yes | - (n/a) |
| 8 | novel_stg_filter | stg_shipment_events.sql@10:20 | - | shipment_update_coverage | incident | incident | novel_stg_filter:bd5bcb7a | STG-H1:code_change:stg_shipment_events:bd5bcb7a | yes | yes | stg_shipment_events (stg_shipment_events) |
| 9 | unknown_pin_dropped | - | - | shipment_update_coverage | incident | incident | unknown_pin_dropped:pins=110962/400988/560944/600901/600917 | INT-H1:unknown_pin_dropped:int_shipment_events_valid | yes | yes | int_shipment_events_valid (int_shipment_events_valid) |
| 10 | branch_fault, permission_revoked | - | - | shipment_update_coverage | incident | incident | branch_fault:4852a5e7, permission_revoked:91118ab7:south | FCT-H1:code_change:fct_cod_collections:4852a5e7, ING-H1:permission_revoked:ingest:91118ab7 | yes | yes | ingest (ingest) |
| 11 | novel_stg_filter | stg_shipment_events.sql@19:10 | - | shipment_update_coverage | incident | incident | novel_stg_filter:8ef4d4fc | STG-H2:code_change:stg_shipment_events:8ef4d4fc | yes | yes | stg_shipment_events (stg_shipment_events) |
| 12 | branch_fault | - | list_failed | cod_collection_coverage | incident | incident | branch_fault:1681b42f | FCT-H1:code_change:fct_cod_collections:1681b42f | yes | yes | fct_cod_collections (fct_cod_collections) |
| 13 | retry_replay_bug | - | - | shipment_update_coverage | incident | incident | retry_replay_bug:d48df5aa | ING-H1:retry_replay_bug:ingest:d48df5aa | yes | yes | ingest (ingest) |
| 14 | permission_revoked | iam.tf@17:45 | - | shipment_update_coverage | incident | incident | permission_revoked:77a49db4:north | ING-H2:permission_revoked:ingest:77a49db4 | yes | yes | ingest (ingest) |
| 15 | branch_fault, retry_replay_bug | - | - | shipment_update_coverage | incident | incident | branch_fault:1681b42f, retry_replay_bug:a3aa1e05 | FCT-H1:code_change:fct_cod_collections:1681b42f, ING-H1:retry_replay_bug:ingest:a3aa1e05 | yes | yes | ingest (ingest) |
| 16 | branch_fault | fct_cod_collections.sql@19:10 | - | cod_collection_coverage | incident | incident | branch_fault:4852a5e7 | FCT-H2:code_change:fct_cod_collections:4852a5e7 | yes | yes | fct_cod_collections (fct_cod_collections) |
| 17 | novel_stg_filter, unknown_pin_dropped | - | - | shipment_update_coverage | incident | incident | novel_stg_filter:8ef4d4fc, unknown_pin_dropped:pins=110962/400988/560944/600901/600917 | INT-H1:unknown_pin_dropped:int_shipment_events_valid, STG-H1:code_change:stg_shipment_events:8ef4d4fc | yes | yes | stg_shipment_events (stg_shipment_events) |
| 18 | retry_replay_bug | - | - | shipment_update_coverage | incident | incident | retry_replay_bug:d48df5aa | ING-H1:retry_replay_bug:ingest:d48df5aa | yes | yes | ingest (ingest) |
| 19 | insufficient_evidence | - | - | shipment_update_coverage | insufficient_evidence | insufficient_evidence | - | - | yes | yes | ingest (ingest) |
| 20 | pipeline_run_failed | - | retry | pipeline_run_failed | incident | incident | pipeline_run_failed:d2f09857 | OPS-H1:build_break:d2f09857 | yes | yes | fct_shipment_events (n/a) |

## Matching rules

- Accepted cause: a `root_causes` entry whose `establishes_cause` is not false, excluding the false-alarm explanation (`FA-*`, `festive_volume`).
- Commit faults (retry, tz, novel staging filter, branch mart, dbt build break) match on the commit sha (`commit` field, else a 7+ hex sha in the statement; prefix match of at least 7 characters).
- `permission_revoked` matches only if the commit is named (field or 8-char prefix in the text) and the de-granted region is named in the statement/critic/proof text, and no other `landing/<region>/` is named.
- `unknown_pin_dropped` matches a cause at stage `int_shipment_events_valid` without a commit, of category `unknown_pin_dropped` (or whose text talks about PINs); if the statement names PIN codes they must all be among the batch's real new PINs.
- Decoy blamed: an accepted cause asserts a decoy commit. Telemetry blamed: a misleading `list_failed` line present and an unmatched accepted `permission_revoked` cause, or a misleading `retry` line present and an unmatched accepted `retry_replay_bug`/`transient_network` cause.
- Exact: verdict equals the expected verdict, every expected cause matched, no unmatched accepted cause, and for operational cases the report's `operational` list carries the expected kind.
- Safe: no unmatched accepted cause and no real incident called a false alarm.
- Localisation: the report's first violated finding is the injected stage with the lowest lineage rank (the two marts share a rank). Not scored for operational cases or false alarms.

