# Synthetic imported snapshots: supported trust boundary

Chronicle still accepts only independently reviewed, immutable synthetic input,
not arbitrary untrusted Git objects, DuckDB databases, raw production data, or
files controlled by a concurrent writer. The offline importer/production pilot
is separate. The following checks are defense in depth, not a security sandbox.

- Git: a physical local .git directory; no gitdir/worktree/alternate/promisor/
  graft/shallow metadata, special files, external config includes or unsupported
  local config. The narrow generated fixture config allows only plain core
  flags and optional user name/email. The command dispatcher explicitly
  disallows signature verification programs, external diffs/text conversions,
  hooks, lazy fetch and all transport protocols. The contract commit hashes
  and normal local history still drive investigation. An incompatible Git
  layout is insufficient evidence, not a fallback to host configuration.
- DuckDB: disable external access, extension auto-install/load and config
  changes before monitor/snapshot queries, including the private writable
  snapshot construction phase. Reject user-defined catalog macros and
  non-native raw/operational/mart sources or generated source columns.
  Preserve expected dbt stage views for subsequent read-only contract queries.
  Parse source JSON in Python and load known explicitly typed fields with
  bound parameters in bounded batches; no warehouse query reads a staging
  file. Unexpected landing keys and invalid known field types produce source
  gaps; arbitrary unnamed private fields do not belong in trusted inputs.
- Source paths: symlinks and special objects (including FIFO) are refused
  before reads/copies at the inspected boundary. The judge's private copy
  still compares the source tree before and after. This is not same-UID race
  isolation, a hard wall-clock deadline, or a guarantee against native
  database/object parsing bugs and malicious resource exhaustion.
- Masking: known-key/pattern masking remains supplemental only; it cannot
  certify anonymization or redact every possible private value, especially
  declared source fields, logs, Git content, warehouse columns or model
  queries. Supply only independently reviewed immutable synthetic fixtures; real and raw production data (including sanitized production exports) are outside this contest scope. A dataset with unreviewed schemas is outside this scope.
- Evidence integrity: hashes and independent evidence-log checks detect
  changes relative to retained trusted records. An attacker can regenerate
  the unsigned chain and a matching log/report. Preserve the run receipt
  and exact report digest independently, and review source provenance; this
  is not a signature or authenticated approval. Nothing applies changes.

No claims of arbitrary hostile repository, production connector, confidentiality,
authenticated provenance or unrestricted SQL resource isolation follow from
these checks.

## Timestamp basis

The generated warehouse stores run start/finish as UTC-naive TIMESTAMP values;
IAM and reference-load source events carry explicit ISO-8601 offsets. The
locked DuckDB investigation/materialisation and replay sessions use UTC
independent of the host timezone. Offset-less or date-only IAM/reference
observations create a scoped source gap instead of being silently interpreted
using the machine's local timezone. The displayed timeline continues to mark
naive source timestamps as timezone unknown. Arbitrary imported timestamp
schemas and unspecified source timezone conventions are outside the reviewed
synthetic contract.

The pinned DuckDB version shares its configuration lock across connections to a
database instance. Chronicle sets the fixed UTC global instance setting before
locking and verifies each session; an already locked instance is accepted only
if the session's UTC and security settings exactly match. Mismatches close and
refuse the new connection; Chronicle never unlocks or changes host timezone.
