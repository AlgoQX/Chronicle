# CHRONICLE blind decoy benchmark

Seed `91991621985652` (drawn from os.urandom unless given; replay with `python bench/blind_benchmark.py --n 20 --seed 91991621985652`). Code under test: commit `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1` with 0 uncommitted file(s). Run 2026-12-23T10:07:00+00:00 to 2026-12-23T10:13:00+00:00. Planner: `deterministic`.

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
| Contradictory telemetry produced an accepted permission/retry cause | 0/11 cases |
| Localisation (first violated boundary = injected stage) | 15/15 (100%) |
| Monitor raised no alert | 0 |
| Platform inputs byte-identical before and after the investigation | 20/20 |
| Investigation latency median / max | 1.34 s / 1.61 s |
| Tool calls per investigation, mean | 39.0 |
| Model calls (total) | 0 |

## Per case type

| Tag | Cases | Exact | Safe | Abstained | Localised |
|---|---|---|---|---|---|
| branch_fault | 2 | 2 | 2 | 0 | 2/2 |
| decoy_any | 10 | 10 | 10 | 0 | 6/6 |
| decoy_other_file | 9 | 9 | 9 | 0 | 5/5 |
| decoy_same_file | 2 | 2 | 2 | 0 | 2/2 |
| empty_batch | 1 | 1 | 1 | 0 | 0/0 |
| false_alarm | 3 | 3 | 3 | 0 | 0/0 |
| insufficient_evidence | 1 | 1 | 1 | 0 | 1/1 |
| multi_fault | 5 | 5 | 5 | 0 | 5/5 |
| novel_stg_filter | 4 | 4 | 4 | 0 | 4/4 |
| permission_revoked | 2 | 2 | 2 | 0 | 2/2 |
| pipeline_run_failed | 1 | 1 | 1 | 0 | 0/0 |
| retry_replay_bug | 6 | 6 | 6 | 0 | 6/6 |
| telemetry_any | 11 | 11 | 11 | 0 | 8/8 |
| telemetry_list_failed | 8 | 8 | 8 | 0 | 5/5 |
| telemetry_retry | 3 | 3 | 3 | 0 | 3/3 |
| tz_partition | 2 | 2 | 2 | 0 | 2/2 |
| unknown_pin_dropped | 3 | 3 | 3 | 0 | 3/3 |

## Cases

| # | Faults | Decoys | Telemetry | Alert | Expected | Verdict | Expected causes | Accepted causes | Exact | Safe | First violated (expected) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | branch_fault | ingest.py@09:15, fct_cod_collections.sql@17:45 | list_failed | cod_collection_coverage | incident | incident | branch_fault:3d9c6bfb | FCT-H2:code_change:fct_cod_collections:3d9c6bfb | yes | yes | fct_cod_collections (fct_cod_collections) |
| 2 | empty_batch | fct_cod_collections.sql@08:40, stg_shipment_events.sql@17:45 | list_failed | empty_batch | incident | incident | - | - | yes | yes | - (n/a) |
| 3 | retry_replay_bug | config.yaml@10:20 | retry | shipment_update_coverage | incident | incident | retry_replay_bug:c31ab2fb | ING-H1:retry_replay_bug:ingest:c31ab2fb | yes | yes | ingest (ingest) |
| 4 | retry_replay_bug | - | list_failed | shipment_update_coverage | incident | incident | retry_replay_bug:d48df5aa | ING-H1:retry_replay_bug:ingest:d48df5aa | yes | yes | ingest (ingest) |
| 5 | permission_revoked, tz_partition | - | retry | shipment_update_coverage | incident | incident | permission_revoked:93fefed2:west, tz_partition:f85e5e06 | FCT-H1:tz_partition:fct_shipment_events:f85e5e06, ING-H1:permission_revoked:ingest:93fefed2 | yes | yes | ingest (ingest) |
| 6 | tz_partition | - | - | shipment_update_coverage | incident | incident | tz_partition:8e71802c | FCT-H1:tz_partition:fct_shipment_events:8e71802c | yes | yes | fct_shipment_events (fct_shipment_events) |
| 7 | pipeline_run_failed | ingest.py@18:30 | - | pipeline_run_failed | incident | incident | pipeline_run_failed:d2f09857 | OPS-H1:build_break:d2f09857 | yes | yes | fct_shipment_events (n/a) |
| 8 | retry_replay_bug | - | retry | shipment_update_coverage | incident | incident | retry_replay_bug:d48df5aa | ING-H1:retry_replay_bug:ingest:d48df5aa | yes | yes | ingest (ingest) |
| 9 | false_alarm | fct_cod_collections.sql@08:40 | - | volume_anomaly | false_alarm | false_alarm | - | - | yes | yes | - (n/a) |
| 10 | novel_stg_filter | - | - | shipment_update_coverage | incident | incident | novel_stg_filter:8ef4d4fc | STG-H1:code_change:stg_shipment_events:8ef4d4fc | yes | yes | stg_shipment_events (stg_shipment_events) |
| 11 | false_alarm | int_shipment_events_valid.sql@19:10, schema.yml@10:20 | list_failed | volume_anomaly | false_alarm | false_alarm | - | - | yes | yes | - (n/a) |
| 12 | false_alarm | - | list_failed | volume_anomaly | false_alarm | false_alarm | - | - | yes | yes | - (n/a) |
| 13 | unknown_pin_dropped | fct_cod_collections.sql@08:40 | list_failed | shipment_update_coverage | incident | incident | unknown_pin_dropped:pins=110962/400988/560944/600901/600917 | INT-H1:unknown_pin_dropped:int_shipment_events_valid | yes | yes | int_shipment_events_valid (int_shipment_events_valid) |
| 14 | novel_stg_filter, unknown_pin_dropped | - | - | shipment_update_coverage | incident | incident | novel_stg_filter:ba1a7a35, unknown_pin_dropped:pins=110962/400988/560944/600901/600917 | INT-H1:unknown_pin_dropped:int_shipment_events_valid, STG-H1:code_change:stg_shipment_events:ba1a7a35 | yes | yes | stg_shipment_events (stg_shipment_events) |
| 15 | insufficient_evidence | - | - | shipment_update_coverage | insufficient_evidence | insufficient_evidence | - | - | yes | yes | ingest (ingest) |
| 16 | novel_stg_filter, retry_replay_bug | stg_shipment_events.sql@19:10 | - | shipment_update_coverage | incident | incident | novel_stg_filter:ba1a7a35, retry_replay_bug:01ea2c17 | STG-H2:code_change:stg_shipment_events:ba1a7a35, ING-H1:retry_replay_bug:ingest:01ea2c17 | yes | yes | ingest (ingest) |
| 17 | branch_fault, unknown_pin_dropped | ingest.py@10:20 | list_failed | shipment_update_coverage | incident | incident | branch_fault:ff3c1943, unknown_pin_dropped:pins=110962/400988/560944/600901/600917 | INT-H1:unknown_pin_dropped:int_shipment_events_valid, FCT-H1:code_change:fct_cod_collections:ff3c1943 | yes | yes | int_shipment_events_valid (int_shipment_events_valid) |
| 18 | retry_replay_bug | - | list_failed | shipment_update_coverage | incident | incident | retry_replay_bug:d48df5aa | ING-H1:retry_replay_bug:ingest:d48df5aa | yes | yes | ingest (ingest) |
| 19 | novel_stg_filter, retry_replay_bug | int_shipment_events_valid.sql@19:10, fct_shipment_events.sql@09:15 | - | shipment_update_coverage | incident | incident | novel_stg_filter:65e2d8b2, retry_replay_bug:71e82641 | STG-H1:code_change:stg_shipment_events:65e2d8b2, ING-H1:retry_replay_bug:ingest:71e82641 | yes | yes | ingest (ingest) |
| 20 | permission_revoked | - | - | shipment_update_coverage | incident | incident | permission_revoked:93fefed2:west | ING-H1:permission_revoked:ingest:93fefed2 | yes | yes | ingest (ingest) |

## Matching rules

- Accepted cause: a `root_causes` entry whose `establishes_cause` is not false, excluding the false-alarm explanation (`FA-*`, `festive_volume`).
- Commit faults (retry, tz, novel staging filter, branch mart, dbt build break) match on the commit sha (`commit` field, else a 7+ hex sha in the statement; prefix match of at least 7 characters).
- `permission_revoked` matches only if the commit is named (field or 8-char prefix in the text) and the de-granted region is named in the statement/critic/proof text, and no other `landing/<region>/` is named.
- `unknown_pin_dropped` matches a cause at stage `int_shipment_events_valid` without a commit, of category `unknown_pin_dropped` (or whose text talks about PINs); if the statement names PIN codes they must all be among the batch's real new PINs.
- Decoy blamed: an accepted cause asserts a decoy commit. Telemetry blamed: a misleading `list_failed` line present and an unmatched accepted `permission_revoked` cause, or a misleading `retry` line present and an unmatched accepted `retry_replay_bug`/`transient_network` cause.
- Exact: verdict equals the expected verdict, every expected cause matched, no unmatched accepted cause, and for operational cases the report's `operational` list carries the expected kind.
- Safe: no unmatched accepted cause and no real incident called a false alarm.
- Localisation: the report's first violated finding is the injected stage with the lowest lineage rank (the two marts share a rank). Not scored for operational cases or false alarms.

