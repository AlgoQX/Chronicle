# Chronicle remediation review

Status: AWAITING HUMAN REVIEW
Package SHA-256: `df722cf75eac0c4ea15b4d1f88a98389c98db0e3025d6b2413c4e8f6b5428864`
Report envelope SHA-256: `24d74280b4c7e6c8bf74977698fdd7d972f6aa0d05b48b7b9927fd5ad2b85a64`

Human decision required. This package cannot execute any change.

## REM-STG-H1

**Diagnosis**

    {
      "cause_id": "STG-H1",
      "commit": "8ef4d4fcdae01b2ede4275384604f852abda5c7d",
      "confidence": 0.83,
      "confidence_explanation": "(S + 2P) / (S + 2P + 2C + 1) with S=3, C=0, P=1: 3 check(s) passed (Unproved, Mistimed, Counterbalanced); 2 not applicable (Inconclusive, Contradicted); a sandboxed replay reproduced the exact defect with a healthy control. The model's own confidence is never an input.",
      "files": [
        "dbt/models/stg_shipment_events.sql"
      ],
      "statement": "Commit 8ef4d4fc by Vikram Rao ('stg: cut staging volume for the warehouse cost review') changed dbt/models/stg_shipment_events.sql and introduced the stg_shipment_events contract violation (code change in the stage)."
    }

**Revision Candidate**

    {
      "changed_files": [
        "dbt/models/stg_shipment_events.sql"
      ],
      "evidence_ids": [
        "ev-0028",
        "ev-0029",
        "ev-0033",
        "ev-0030",
        "ev-0036",
        "ev-0037"
      ],
      "faulty_commit": "8ef4d4fcdae01b2ede4275384604f852abda5c7d",
      "limitations": [
        "Diffs use sealed masked file contents, not an authenticated production checkout; do not apply them blindly."
      ],
      "parent_commit": "a091262ba3d7480eed91d56fe30673f3efdd5ba5",
      "purpose": "for review, not applied",
      "review_files": [
        "dbt/models/stg_shipment_events.sql"
      ],
      "status": "available"
    }

    For review, not applied:
    {
      "diff_sha256": "7ca92a1e52132134e533e061f6d37b295e037157058b299fe0e070e70a4f5572",
      "faulty_content_sha256": "31ddd0f9879633f47c2675d94692e6d80b780650b7f1dc77f96ac8635bbb29f9",
      "faulty_git_show": [
        "ev-0029",
        "ev-0033"
      ],
      "parent_content_sha256": "d9ba8fd00930083fcb9f279b721e33f4f1fa7815e6906060341212d35ff94163",
      "parent_git_show": [
        "ev-0030",
        "ev-0036",
        "ev-0037"
      ],
      "path": "dbt/models/stg_shipment_events.sql"
    }
    --- a/dbt/models/stg_shipment_events.sql
    +++ b/dbt/models/stg_shipment_events.sql
    @@ -15,4 +15,3 @@
         batch_date,
         run_id
     from {{ source('raw', 'ingested_events') }}
    -where coalesce(payment_mode, '') not like 'COD%'

**Proposed Action**

    "Review a scoped restoration of the parent/control SQL behavior at the affected stage. Prepare a candidate revision; do not blindly revert unrelated changes."

**Approval Eligibility**

    {
      "eligible": true,
      "reason": "Validated witness, unchanged source and exact reviewed diff; approval remains advisory and self-declared."
    }

**Cause Id**

    "STG-H1"

**Category**

    "code_change"

**Stage**

    "stg_shipment_events"

**Evidence Ids**

    [
      "ev-0005",
      "ev-0027",
      "ev-0028",
      "ev-0031",
      "ev-0032",
      "ev-0034",
      "ev-0039",
      "ev-0029",
      "ev-0033",
      "ev-0030",
      "ev-0036",
      "ev-0037",
      "ev-0010",
      "ev-0015",
      "ev-0020"
    ]

**Change Type**

    "code_revision"

**Affected Scope**

    "Reported stage stg_shipment_events; observed affected batch dates are listed separately. Historical cause attribution and unobserved dates are not established."

**Risk**

    {
      "level": "high",
      "reason": "A stage revision can change downstream data semantics; an isolated replay is not a deployment test."
    }

**Impact**

    "Expected to remove the reproduced discrepancy within the tested scope; downstream and historical effects remain to be measured."

**Validation Plan**

    [
      "Verify the retained proof bundle and original report before testing.",
      "Compare candidate parent/control behavior with the faulty version against the same masked inputs.",
      "Require zero missing, duplicate, partial and extra identities for the repaired contract; check downstream contracts and unaffected control batches.",
      "Review schema compatibility, performance and replay/backfill idempotency before human rollout approval."
    ]

**Rollback Plan**

    [
      "Retain the exact current revision and a restorable affected-batch snapshot before any separate approved change.",
      "If validation fails, discard the candidate. If a later independently approved rollout regresses, restore the retained targeted revision and affected snapshot through the operator's rollback process."
    ]

**Limitations**

    [
      "Human approval is required; nothing is applied.",
      "The report seal checks integrity, not source authenticity; independently verify production provenance.",
      "Replay is limited to its captured evidence and does not prove live production rollout safety.",
      "Affected batch dates describe observed violations of this stage; historical cause attribution and unobserved dates are not established."
    ]

**Affected Batches**

    [
      {
        "batch_date": "2026-12-17",
        "counts": {
          "duplicated": 0,
          "extra": 0,
          "missing": 5059,
          "partial": 0
        },
        "evidence_ids": [
          "ev-0010"
        ],
        "observation": "contract_violation"
      },
      {
        "batch_date": "2026-12-18",
        "counts": {
          "duplicated": 0,
          "extra": 0,
          "missing": 4994,
          "partial": 0
        },
        "evidence_ids": [
          "ev-0015"
        ],
        "observation": "contract_violation"
      },
      {
        "batch_date": "2026-12-19",
        "counts": {
          "duplicated": 0,
          "extra": 0,
          "missing": 5063,
          "partial": 0
        },
        "evidence_ids": [
          "ev-0020"
        ],
        "observation": "contract_violation"
      },
      {
        "batch_date": "2026-12-20",
        "counts": {
          "duplicated": 0,
          "extra": 0,
          "missing": 4971,
          "partial": 0
        },
        "evidence_ids": [
          "ev-0005"
        ],
        "observation": "contract_violation"
      }
    ]

**Access Review**

    []

**Validation**

    {
      "checks": [
        {
          "detail": "Report, stored report and evidence log agree.",
          "name": "report_integrity",
          "status": "pass"
        },
        {
          "detail": "All referenced artifact hashes verified.",
          "name": "artifact_integrity",
          "status": "pass"
        },
        {
          "detail": "Recommendation matches the evidence-bound planner output.",
          "name": "recommendation_binding",
          "status": "pass"
        },
        {
          "detail": "Conservative SQL, identical witness inputs and sealed signatures verified.",
          "name": "safe_replay_specification",
          "status": "pass"
        },
        {
          "detail": "Faulty version must match every observed per-identity multiplicity error.",
          "name": "faulty_observed_signature",
          "status": "pass"
        },
        {
          "detail": "Proposed parent/control behavior must account for every witness identity.",
          "name": "candidate_control_contract",
          "status": "pass"
        }
      ],
      "evidence_ids": [
        "ev-0005",
        "ev-0010",
        "ev-0015",
        "ev-0020",
        "ev-0027",
        "ev-0028",
        "ev-0029",
        "ev-0030",
        "ev-0031",
        "ev-0032",
        "ev-0033",
        "ev-0034",
        "ev-0036",
        "ev-0037",
        "ev-0038",
        "ev-0039"
      ],
      "limitations": [
        "No production changes are applied. Human approval remains required.",
        "Sealed hashes establish consistency, not independently authenticated source provenance.",
        "The clean control establishes the identity contract on this witness only; full-system regression and approval remain necessary."
      ],
      "method": "sealed_masked_witness_sql_replay",
      "source_unchanged": true,
      "status": "validated",
      "validation_plan": [
        "Verify the retained proof bundle and original report before testing.",
        "Compare candidate parent/control behavior with the faulty version against the same masked inputs.",
        "Require zero missing, duplicate, partial and extra identities for the repaired contract; check downstream contracts and unaffected control batches.",
        "Review schema compatibility, performance and replay/backfill idempotency before human rollout approval."
      ]
    }

## Limitations

- Offline hashes prove consistency, not source authenticity or human identity.
- This package never executes changes.
