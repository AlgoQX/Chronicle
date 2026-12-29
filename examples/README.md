# Chronicle exact frozen examples

Four named seed-1 synthetic examples on exact 9dffe5980fca248dc69a648d85eb43c2050c7e5d: 145 local tools, 149 evidence records, 6 referenced hashed artifacts. Report/sidecar/proof and advisory JSON/Markdown packages verified, unchanged input inventories, zero model calls/tokens, no decisions or execution.

| Named case | Verdict | Observed identity discrepancy | Captured witness validation |
|---|---|---|---|
| [hero](hero/REPORT.md) | incident | ingest: 300 missing, 300 duplicated, 0 partial, 0 extra | needs_review / not eligible |
| [novel_stg](novel_stg/REPORT.md) | incident | stg_shipment_events: 4971 missing, 0 duplicated, 0 partial, 0 extra | validated / eligible |
| [no_trail_decoy](no_trail_decoy/REPORT.md) | insufficient_evidence | ingest: 366 missing, 0 duplicated, 0 partial, 0 extra | No actionable recommendation |
| [diwali](diwali/REPORT.md) | false_alarm | No reported identity violation | No actionable recommendation |

Legacy test fixtures remain unchanged. Unreferenced discrepancy SQL is not covered by artifact hash list. These named examples are not a blind score.
