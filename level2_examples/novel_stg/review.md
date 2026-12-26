# Chronicle remediation review

Status: AWAITING HUMAN REVIEW
Package SHA-256: `c864124215d5838a73a63bbaee2c8af1f40674a9f2e1bc8afe07064bd4dd9462`
Report envelope SHA-256: `ad70c93988cc73cac92147c96834c3174a2c0953d4cfa86450853cae75bfac18`

Human decision required. This package cannot execute any change.

## REM-STG-H1

**Cause Id**

    "STG-H1"

**Category**

    "code_change"

**Stage**

    "stg_shipment_events"

**Evidence Ids**

    [
      "ev-0004",
      "ev-0026",
      "ev-0027",
      "ev-0001",
      "ev-0031",
      "ev-0036",
      "ev-0009",
      "ev-0014",
      "ev-0019"
    ]

**Proposed Action**

    "Review a scoped restoration of the parent/control SQL behavior at the affected stage. Prepare a candidate revision; do not blindly revert unrelated changes."

**Change Type**

    "code_revision"

**Affected Scope**

    "Reported stage stg_shipment_events; confirmed incident batch only until broader blast radius is assessed."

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

**Diagnosis**

    {
      "cause_id": "STG-H1",
      "commit": "8ef4d4fcdae01b2ede4275384604f852abda5c7d",
      "confidence": 0.86,
      "confidence_explanation": "(S + 2P) / (S + 2P + 2C + 1) with S=4, C=0, P=1: 4 check(s) passed (Unproved, Mistimed, Inconclusive, Counterbalanced); 1 not applicable (Contradicted); a sandboxed replay reproduced the exact defect with a healthy control. The model's own confidence is never an input.",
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
        "ev-0027"
      ],
      "faulty_commit": "8ef4d4fcdae01b2ede4275384604f852abda5c7d",
      "limitations": [
        "Diffs use sealed masked file contents, not an authenticated production checkout; do not apply them blindly.",
        "A cited commit, sole recorded parent or scoped file is missing; no exact candidate diff can be reconstructed."
      ],
      "parent_commit": null,
      "purpose": "for review, not applied",
      "review_files": [
        "dbt/models/stg_shipment_events.sql"
      ],
      "status": "unavailable"
    }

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
          "ev-0009"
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
          "ev-0014"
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
          "ev-0019"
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
          "ev-0004"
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
        "ev-0001",
        "ev-0004",
        "ev-0009",
        "ev-0014",
        "ev-0019",
        "ev-0026",
        "ev-0027",
        "ev-0028",
        "ev-0029",
        "ev-0030",
        "ev-0031",
        "ev-0033",
        "ev-0034",
        "ev-0035",
        "ev-0036"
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

**Approval Eligibility**

    {
      "eligible": false,
      "reason": "An exact reviewed faulty-to-parent diff from sealed Git evidence is required; rebuild from a new report if evidence is missing."
    }

## Limitations

- Offline hashes prove consistency, not source authenticity or human identity.
- This package never executes changes.
