# AI usage declaration — Chronicle


## Scope and development disclosure

Chronicle is Team Maattraan’s Level 1/2 engineering project for the Shaastra FedEx Hackathon 2027. The team selected the problem, defined the identity-based accounting approach, established the technical scope and acceptance criteria, directed implementation, reviewed results, and made the release and submission decisions. AI tools supported implementation, documentation, test execution and review under the team’s direction; their use is disclosed here for transparency. The project’s ownership and engineering accountability remain with Team Maattraan.

- **Claude (Anthropic):** planning, implementation, documentation and iteration under team direction. Original Git commit trailers identify Claude Opus 5.5 on certain commits; this does not establish that every development interaction used that model.
- **ChatGPT (OpenAI), including the separate Dot AI reviewer:** independent review, research and evaluation suggestions, acceptance testing on synthetic fixtures, and preparation of presentation materials. The reviewer's exact underlying model identifier is not exposed in the review context.
- **Other model/API use:** measured runtime experiments are separately listed below; they are not development-assistant token usage.

### Recorded Claude development-session usage (one coding session)

The Claude development agent reported the following exact counters from its own exposed session metadata for the Level 1 development task, measured from session creation at 2026-12-22 16:08 UTC through read time 2026-12-23 09:48 UTC. The team’s reviewer received the measured counters in the historical coordination PR #1, comment ID 7987839868 (repository ID 1507471676). These are self-reported by that agent from its session record, not an independently downloaded provider billing export.

| Counter | Recorded tokens |
|---|---:|
| Uncached input | 27,532 |
| Output | 853,359 |
| Cache read | 402,562,407 |
| Cache write | 3,588,452 |
| Input-side sum including cache counters | 406,178,391 |
| Arithmetic sum across all four counters | 407,031,750 |

The arithmetic sums are for disclosure only; they are not a billable-token total. Cache reads, cache writes, uncached input and output are distinct accounting categories. The session record also reported a USD 122.85 cost figure; it is not a verified bill/amount paid. The record identifies one development coding session, not the project coordinator chat, separate AI reviewer sessions, or runtime inference experiments below. Whether subagent activity is included is unspecified. The session was still open, so the counters correspond to the stated read time, not a final lifetime total. Original commit trailers identify Claude Opus 5.5 on certain commits; the exact per-call model breakdown is not exposed in the returned metadata.

### Unavailable development usage

Exact development token totals for the separate ChatGPT/OpenAI Dot reviewer and other sessions beyond the records below are not exposed in the retained project records. This is unavailable, not zero. No estimates or fabricated totals are substituted. If a provider offers a project/session-scoped original usage or billing export, retain that export as evidence. Account-wide usage from a provider’s Settings > Usage is not Chronicle-specific; label it as account-wide rather than attributing unrelated tokens to this project.

## Runtime architecture and external services

Chronicle defaults to a deterministic investigation pipeline, using LangGraph for orchestration, DuckDB for local snapshot and reconciliation operations, dbt for the synthetic shipment pipeline, and a FastAPI demonstration interface. No LLM is called when the model endpoint is not configured. The deterministic algorithm decides the incident verdict, localisation, evidence-supported candidates and heuristic confidence score. The baseline does not incur runtime model tokens.

A separately configured OpenAI-compatible inference endpoint allows an optional bounded model loop to request an allowlisted read-only probe, propose an evidence-linked hypothesis, identify missing evidence, stop or abstain, and optionally assist the narrative. The model cannot assign a verdict or confidence score. Model-proposed causes in the final implementation require a reproduced causal replay; a proposed explanation without such proof remains a lead. No model output can authorise an automated production change.

Historical evaluation requests reached a self-hosted inference endpoint via GitHub Actions. The workflow uses GitHub Actions secrets/variables for endpoint and model configuration and a secret for the API credential. Credentials, raw endpoint addresses and raw prompts are omitted from this declaration. The supported configuration includes:

```text
CHRONICLE_LLM_BASE_URL   OpenAI-compatible inference endpoint
CHRONICLE_LLM_MODEL      Exact served model identifier
CHRONICLE_LLM_API_KEY    Optional inference credential (secret)
```

These are Chronicle’s current environment variables; historical workflow records use the configuration at their recorded commit. Refer to `investigator/llm.py` for supported configuration and defaults. Prompt construction, schemas, tool allowlist and bounds are defined in `investigator/llm.py`, `investigator/graph.py`, `investigator/engine.py`, and `investigator/tools/`; the probe-choice experiment is in `bench/probe_choice.py`. Before model prompts, the system masks supported Aadhaar, PAN, GSTIN, phone, email and credential patterns. Runtime evidence is retrieved by allowlisted local tools, not invented by the model. Masking is a documented defensive control, not a formal privacy/compliance certification.

## Level 2 development and runtime disclosure

The team directed extension of the read-only investigator into a sealed advisory recommendation,
validation and human-decision workflow. ChatGPT/Dot and Claude/Duet assisted with implementation,
independent review, test design, synthetic reproduction and preparation of submission materials.
Exact counters exist for some Claude Level 2 sessions and are listed below with their time ranges. They come from each session’s own usage record. They are not a bill, and cache figures are not billed tokens. Counters for ChatGPT/Dot, for other Claude sessions, and for tool calls are not available. Report those as unknown, not zero. The historical Claude Level 1 session above is separately scoped.

### Level 2 Claude session records (self-reported)

All time ranges are IST (UTC+05:30). Model names identify session settings, not every individual call. The counters represent the scope of each session only.

| Session scope | Recorded time range (IST) | Session model setting | Input | Output | Cache read | Cache write |
|---|---|---|---:|---:|---:|---:|
| Dedicated contest review | 2026-12-25 23:16 to 2026-12-28 00:23 | Claude Opus 5.6 | 30,281 | 274,694 | 66,688,311 | 3,585,353 |
| Mixed contest/pilot coordination | 2026-12-25 23:15 to 2026-12-26 04:22 | Claude Opus 5.6 | 8,710 | 7,945 | 5,773,142 | 293,254 |
| Mixed contest/pilot coordination | 2026-12-27 01:04 to 2026-12-27 07:50 | Claude Opus 5.6 | 28,718 | 29,223 | 17,791,751 | 754,801 |
| Mixed contest/pilot coordination | 2026-12-27 10:56 to 2026-12-27 16:22 | Claude Opus 5.6 | 38,496 | 51,796 | 33,272,448 | 1,075,548 |
| Mixed contest/pilot coordination | 2026-12-27 23:23 to 2026-12-28 01:23 | Claude Opus 5.6 | 5,587 | 5,502 | 2,294,924 | 401,889 |
| Separate pilot audit (not contest-only) | 2026-12-27 14:04 to 2026-12-27 16:22 | Claude Opus 5.6 | 13,057 | 142,035 | 29,963,875 | 1,107,347 |
| Hourly check (one run) | 2026-12-27 10:44 to end not recorded | Claude Opus 5.5 | 4 | 317 | 362,526 | 52,387 |

The dedicated contest-review session was review-only, not evidence of Claude implementation in that channel. Mixed coordination sessions include other pilot work; the separate pilot audit is not contest-only. The final mixed session was still open at 2026-12-28 01:23 IST and excludes later activity. Earlier hourly checks, per-call model breakdown, other development sessions, billed usage and cost, and development tool counts remain unknown. Do not combine scopes, cache categories or historical sessions into a project lifetime or billable total. The retained records are relayed self-reports from each session, not independently downloaded provider billing exports.

The default `make demo` explicitly disables the runtime model and retrieved-Python replay even if
model credentials were previously exported. Its generated `demo_summary.json` records seed, exact
report/package hashes, the reported planner, `stats.llm_calls`, `stats.llm_tokens`, local
`stats.tool_calls`, evidence count, and the before/after source input inventory digests. Model calls
and tokens must both be zero for a successful deterministic demo. Local tool counts come from each
actual sealed report, not hard-coded figures. Setup may download pinned Python packages; once setup
is complete, the synthetic default demo requires no inference service or external data source.
Runtime model-on mode is separate and must be tested and disclosed only with explicit authorised
configuration; no model contribution or new successful live inference is claimed here.

## Historical model versions and measured runtime usage

The measured runtime model experiments were run on 22–23 December 2026 (UTC), at the recorded revisions below. The exact served model identifiers observed in retained reports were:

| Model | Runtime identifier |
|---|---|
| Qwen4 | `unsloth/Qwen4-35B-A3B-GGUF` |
| Muse-Glimmer | `unsloth/Muse-Glimmer-1.5-30B-GGUF` |

The endpoint returned these model IDs. The precise model-weight digest, inference runtime build and quantisation for the historical runs were not independently recorded; do not infer them from the display name.

### Recorded evaluation totals

The following table sums each retained, unique model-enabled investigation report's `stats.llm_calls`, `stats.llm_tokens.prompt`, `stats.llm_tokens.completion`, and `stats.tool_calls`, grouped by workflow run and `stats.planner`. Total tokens are the arithmetic sum of recorded input and output fields. These figures are application-recorded, provider-reported usage, not a billing export. Requests include failed requests for which a usage response might not have been available. Evidence tool calls are local investigation tool invocations, not model-provider calls.

Typical complete runs retained 30 model-enabled reports (10 model-on ablation investigations plus 20 blind cases), with 10 additional model-off ablation reports. The early run retained seven model-enabled demonstrations. The separate token log in the artifact is a subset in several runs; it is **not** added to the report totals again.

| GitHub Actions run | Model | Model-enabled reports | Model requests | Input tokens | Output tokens | Recorded total | Evidence tool calls |
|---|---|---:|---:|---:|---:|---:|---:|
| [51121966917](https://api.github.com/repositories/1507471676/actions/runs/51121966917) | Qwen4 | 7 | 18 | 25,992 | 11,904 | 37,896 | 186 |
| [51141702903](https://api.github.com/repositories/1507471676/actions/runs/51141702903) | Qwen4 | 30 | 120 | 276,805 | 56,379 | 333,184 | 1,032 |
| [51152554815](https://api.github.com/repositories/1507471676/actions/runs/51152554815) | Qwen4 | 30 | 124 | 413,290 | 58,651 | 471,941 | 1,074 |
| [51160082721](https://api.github.com/repositories/1507471676/actions/runs/51160082721) | Qwen4 | 30 | 178 | 658,010 | 386,988 | 1,044,998 | 1,125 |
| [51187430381](https://api.github.com/repositories/1507471676/actions/runs/51187430381) | Qwen4 | 30 | 63 | 155,369 | 22,482 | 177,851 | 1,081 |
| [51192119903](https://api.github.com/repositories/1507471676/actions/runs/51192119903) | Qwen4 | 30 | 56 | 133,782 | 20,369 | 154,151 | 1,071 |
| [51265852378](https://api.github.com/repositories/1507471676/actions/runs/51265852378) | Qwen4 (degraded endpoint) | 30 | 125 | 4,817 | 852 | 5,669 | 1,103 |
| **Qwen4 recorded subtotal** | | **187** | **684** | **1,668,065** | **557,625** | **2,225,690** | **6,672** |
| [51277465696](https://api.github.com/repositories/1507471676/actions/runs/51277465696) | Muse-Glimmer | 30 | 86 | 224,080 | 36,622 | 260,702 | 1,170 |

The separate 70 deterministic ablation reports retained across the above experiments recorded **zero model calls and zero model tokens**, with 2,475 local evidence tool calls. This is only the model-off ablation subset and does not include every deterministic test or benchmark run. Models are reported separately; do not conflate their usage or performance.

### Run configuration and interpretation

| Run | Recorded revision | Blind seed | Exact / safe (20 blind cases) | Notes |
|---|---|---|---|---|
| 51121966917 | `f693e2195571d29196479245d8e1d753271d9771` | Early demos | Not a blind run | Original planning / hypotheses / narrative calls |
| 51141702903 | `31131b1939d0adbc6ef7b2448f1c23ddcf3ee11d` | 60280390583355 | 20/20 / 20/20 | Historical model-enabled evaluation |
| 51152554815 | `ec15cf75421fef884e69b219cd64e38921f3c8fd` | 12075896065657 | 19/20 / 20/20 | Historical pre-fix evaluation |
| 51160082721 | `765e114559e73fa3ab9fd10e3055e5abcfdb7109` | 93616409571708 | 19/20 / 20/20 | After parsing fixes, still pre-retry-line fix; 23 adaptive retries in retained ablation log |
| 51187430381 | `bccfd02fb62055dff688e21b89979e9a0c5dc346` | 273504873536714 | 20/20 / 20/20 | Thinking disabled; 0 novel probes in ablation |
| 51192119903 | `e6207e594697ec04025d21b54d085cd46a961f55` | 218654075746906 | 20/20 / 20/20 | Thinking disabled; separate Qwen probe-choice experiment |
| 51265852378 | `3c23d9ecca5fa3abfa0ccca01de341fe213eafa6` | 147335726951903 | 20/20 / 20/20 | Degraded endpoint; 36/38 ablation API errors; all 72 probe-choice answers invalid. No model performance credit. |
| 51277465696 | `663c90896ffba5e04630352018333d8e58fb167a` | 182708259456688 | 19/20 / 19/20 | Historical Muse evaluation before the final gate; one incorrectly proposed cause |

The probe-choice comparison concerns a separate controlled experiment that deliberately withholds discriminating observations, not end-to-end diagnostic accuracy:

- Qwen4: seed 192054701023641, 11/12 cases identified versus greedy splitting 8/12.
- Muse-Glimmer: seeds 30222033650661, 50348440721377, 9488158434087; 26/36 versus greedy 29/36. There were 22 invalid/length-limited model replies.
- The historical Muse blind mistake prompted a stricter reproduced-replay gate for model-proposed causes. That gate was tested using mock/synthetic model responses; no new successful live Muse rerun is claimed.

These are synthetic-generator experiments, not new-platform or production accuracy guarantees. Model-on ablations did not establish an improvement in final diagnoses; the deterministic engine makes the diagnoses.

The historical deterministic Level 1 evaluation (archived runtime revision `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1`) recorded 80/80 exact and safe synthetic scenarios, 80/80 unchanged inputs and 62/62 applicable localisations. No model was configured and retrieved Python remained disabled. The old development archive revision is not a checkout target in the public repository, and these numbers are not contemporary Level 2 results. These are separate from the model experiments; see `bench/server_validation/README.md` for the historical verification report.

### Unavailable / incomplete runtime usage

Seven historical failed workflow runs had retained artifacts with **no model token/report JSON**: 51296665997, 51272835691, 51265011581, 51186412800, 51185190980, 51183901786 and 51139608172. Their usage is unknown, not assumed zero.

The above recorded subtotals also exclude separately instrumented standalone probe-choice calls and endpoint smoke requests where their per-request token logs were not retained in the downloaded evaluation archive, and missing provider usage on failed requests. For the degraded run 51265852378, the small recorded token count is explicitly incomplete. Consequently the table documents measured partial runtime usage, **not an exhaustive lifetime or billing total**.

## Reproducing and maintaining this declaration

Source records: the private evaluation archive (GitHub repository ID 1507471676), workflow run IDs above and their retained model-evaluation artifacts, verified via authenticated GitHub access. The run links use GitHub’s numeric repository API route and require access to the private development archive. Reports contain `stats.planner`, `stats.llm_calls`, `stats.llm_tokens`, `stats.tool_calls` and `stats.evidence_records`. The runtime model-call log records timestamp, purpose, model, latency, provider usage fields and an error indicator. The benchmark stores its seed, commit, configuration-related metadata and oracle results. The prompt templates are versioned in `investigator/llm.py` (system message and purpose-specific
requests) and `investigator/graph.py` (adaptive controller); keep the exact code commit, lockfile,
seed, model response format and configuration for a model-enabled reproduction. Do not share raw
runtime prompts containing source information or API credentials. The historical private archive
is cited for provenance, not as a publicly reproducible checkout.

For a future run, retain the complete model-call logs across every phase (ablation, probe choice, blind evaluation, endpoint smoke); group by exact model ID, code SHA and configuration. Preserve reported token values, count missing-usage calls separately, and report failures and deterministic runs. Keep account-wide developer usage separate from runtime inference. Attach provider usage exports only where accessible and appropriately scoped; never present estimates as actuals or commit secrets.


## Historical Chronicle evaluation after evidence-gate updates

The archived deterministic runtime snapshot `7c5e837b76b77b43fb4ecb03a26ae020d725e2f1` produced 80/80 exact and safe synthetic cases across four seeds, including a new fresh seed and the previously failing misleading-retry case. All source snapshots remained unchanged and 62/62 applicable localisations were correct. These runs used **zero model calls and zero runtime model tokens**; the pre-correction 59/60 result is retained, not discarded. See [recorded server validation](../bench/server_validation/README.md) for exact seeds, report hashes and timing.

## Level 2 runtime accounting change (candidate)

The historical counters above remain historical: older builds counted logical chat calls
and could omit compatibility HTTP fallbacks. The Level 2 transport now counts each HTTP
attempt reservation in `stats.llm_calls` (with actual local transport starts separately counted in `stats.llm_transport_calls`) and logs independent status, reported tokens, format, temperature,
max-token configuration, thinking mode and a hash of the exact masked request. It also
records logical calls and attempts with incomplete usage. A separate durable
pre-send attempt journal permits reconciliation of unresolved attempts after a process crash; these remain unknown. Missing usage is not zero
and the request hash is not the raw prompt; prompt templates remain versioned in
`investigator/llm.py`. A monotonic shared time budget bounds all compatibility attempts,
including the narrative, and the transport enforces an overall per-attempt deadline.
No live model calls were made for this offline hardening test.


## Level 2 integrated candidate review (27 December 2026)

Claude and ChatGPT assisted implementation, adversarial review, regression fixtures, integration and documentation under the team's direction. Counters that are not listed above are unavailable and are not estimated. The exact integrated implementation `e47fa96f8342314d6d2f4d6fd3a0312fb9f8b978` passed 66 focused tests using deterministic or mocked model transport. No live provider calls or tokens were incurred by those tests. Duet's separate uninterrupted 20-case blind run (seed 1798314455) on the earlier `d96987bfc57a1809193c14d2d18a43212361595d` used zero runtime model calls and 723 local evidence-tool calls. Its 20/20 unchanged source hashes and exact/safe scores belong to that earlier revision. Do not attribute those metrics to the integrated successor. No final model performance lift is established.

Fresh named integrated demo receipts (seed 1) recorded 46, 38 and 28 local evidence-tool calls for hero, novel_stg and dbt_failure respectively, with zero model calls, prompt tokens and completion tokens for each. All source inputs remained unchanged and no decision or execution occurred. These deterministic receipts are separate from development assistant usage.


## Frozen executable verification (distinct from development assistant usage)

Historical tested code `b7750f2ca95f60f560db7366ed10be728c41d03e`, tree `254b60629b2e6140e8748587afd9780b33676a14`. Named runtime generation `86643811f0fc6af2c28fa934b338070c7bb44746`, tree `c90126ecb489a5b4c0ee80fff4c2520846f11659`; direct successor changes only `tests/test_model_loop.py`, all other tracked bytes identical. Historical four named synthetic seed-1 examples generated on 8664381 (byte-identical runtime to test-only b7750f2) and verified in full (reports, sidecars and referenced artifacts, plus matching portable schema 2 packages): 149 evidence records, 6 referenced proof artifacts, 145 local evidence-tool calls; zero runtime model requests/tokens; all source inventory fingerprints unchanged; no decisions or execution. Four serial segmented groups covered all 649 exact pytest IDs: 632 passed, 17 explicit OS-sandbox environment skips, 7 subtests passed, zero failures/errors; all four exits 0. The earlier 8664381 monolithic run timed out and exposed a test-clock scheduling flaw; b7750f2 corrects only that test, not application logic. One previously unseen single-draw seed 21397408184509936 returned EXACT, safe: two matched causes (unknown PIN loss and UTC/IST partition), first stage int_shipment_events_valid, no wrong/missed cause or decoy/telemetry blame. 57 tools/58 evidence records, 18.63 s investigation (141 s complete judge workflow), zero provider calls/tokens, inputs unchanged. No external model provider was used in the deterministic verification. Test-local model responses are not paid provider inference. Team-directed AI-assisted code and document review continued; further counters beyond the sessions listed above are unavailable and not represented as zero. Historical request/token counts and incomplete-usage disclosures above are unchanged. No model improvement claim.

## Historical 4b3fa41 runtime receipt

Fresh 20-case deterministic blind draw on clean 4b3fa41: 789 local tool calls, 809 embedded evidence records, zero model requests, logical/transport calls, prompt/completion tokens. Separate seed4 deterministic judge: 30 tools, 31 records, zero model requests/tokens. These runtime receipts do not measure development assistant use. Development assistants continued under team direction; additional counters beyond the sessions listed above remain unavailable, not zero. No provider/model lift claim. See [sanitized fresh blind receipt](Chronicle-4b3fa41-blind-receipt.json).

## Exact final executable verification

Exact full regression: 703 collected IDs; 686 passed, 17 environment-dependent OS sandbox skips, 7 subtests passed, zero failures/errors, exit 0 in 2477.83 s. Skips do not establish retrieved-Python OS isolation.

Exact same-seed regression 66873386100349984 (not fresh unseen): 20/20 exact, 20/20 safe, 20/20 unchanged; 15/15 applicable localisation; 0 wrong, 0 monitor misses, 0 false clears; 0/16 decoys and 0/7 misleading telemetry blamed. 789 local tools, 809 embedded evidence, zero model, median 14.13 s/max 24.13 s investigator. Embedded report evidence and envelopes independently verified 20/20; aggregate external sidecars/proofs not retained. Total replay command 35m55s; separate seed4 full-judge EXACT/safe, needs_review, recovered build not executed.

Four named seed-1 synthetic examples on exact 9dffe5980fca248dc69a648d85eb43c2050c7e5d: 145 local tools, 149 evidence records, 6 referenced hashed artifacts. Report/sidecar/proof and advisory JSON/Markdown packages verified, unchanged input inventories, zero model calls/tokens, no decisions or execution.

External final sign-off is separate; do not infer production readiness or submission.

The subsequent local fresh synthetic draw (seed 62875136379041) used zero runtime model requests; the full-record 40-case subset reported by the separate AI review by Claude (an assistant that also helped on this project) also used zero model calls. See [fresh verification](Chronicle-Fresh-Blind-Verification.md) for separate scope and results. Neither establishes model lift or zero AI development assistance.
