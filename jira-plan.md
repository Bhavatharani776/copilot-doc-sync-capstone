# Documentation Sync - Gap Analysis and Jira Plan

Baseline: commit `45e32e0` plus uncommitted edits to `scripts/sync_docs.py` and `tests/test_sync_docs.py`. 8 tests pass.

## 1. Current State

Built: a single script, `scripts/sync_docs.py`, that does the following.
- Extracts public module-level functions, classes and their public methods, with docstrings and signatures, using `ast`.
- Enforces size, node-count and depth limits.
- Scrubs secrets from the output.
- Writes a JSON report, which a read-only workflow uploads as an artifact.

Not built: change detection (base vs head), mapping, Markdown generation, validation, checkpoints, delivery (PR or direct), config, reporting.

Roughly 5 of ~45 `impl-plan.md` tasks are done: T0.2 partly, T1.2 partly, T1.3 partly, T1.5 partly, and a minimal T8.1.

## 2. Documentation Drift Gaps

| ID | Gap | Evidence | Severity |
|---|---|---|---|
| G-1 | The only managed doc is a placeholder. 6 documented public symbols have no generated docs. | `docs/api/sample.md` says "Generated documentation will appear here." The parser finds `add`, `divide`, `Calculator.multiply`, `HealthResponse`, `get_health_status` and `Calculator`. | High |
| G-2 | `architecture.md` section 6 layout does not match the repo. The doc shows a modular `src/` pipeline (`pipeline.py`, `parsers/`, `doc_mapper.py` and others). The repo has one monolithic `scripts/sync_docs.py`, and `src/` holds sample code under analysis. If tool modules land in `src/`, the tool will document itself. | `architecture.md` lines 220-249 vs the file tree | High |
| G-3 | `architecture.md` section 4.3 says changed files come from `git diff <base> <head>`. The workflow declares `base` and `head` inputs but never reads them, and always scans all of `src`. The `pull_request` trigger has no path filter, although T4.1 requires Markdown-only changes not to run. | `.github/workflows/documentation-sync.yml` | High |
| G-4 | The architecture (section 8.1, DR-2) and impl-plan T4.2/T4.3 call for separate analysis and delivery jobs. Only one read-only job exists. | Workflow file | Medium |
| G-5 | Actions are pinned to tags (`@v4`, `@v5`), not SHAs. There is no dependency lock or declared dev dependencies (pytest, ruff). CI runs neither tests nor lint. `[tool.ruff]` is configured but never invoked. | T4.6, DR section 8.8, `pyproject.toml` | Medium |
| G-6 | The upload step has no `if: always()`. When the script exits 1 (any file error), the report artifact is skipped, so failures are the cases that lose their report. | Workflow, "Upload redacted report" | Medium |
| G-7 | `config/documentation-sync.yml` is specified (architecture section 7, FR-9) but does not exist. Marker name `doc-sync:managed-*` appears only in `sample.md`; the semantics are undefined (design-review decision 5). | repo tree | High |
| G-8 | The requirements are not traceable to code. FR-1 and FR-8 are partly met. FR-2 to FR-7 and FR-9 to FR-12 are unmet. No requirement-to-test or requirement-to-task matrix is maintained. | `requirements.md` vs code | Medium |
| G-9 | T0.1 decisions are unrecorded. The 10 "decisions before implementation" in `design-review.md` section 6 (LLM provider, checkpoint storage, branch naming, config trust boundary and others) have no decision record. | `design-review.md` section 6 | High (blocks M3-M5) |
| G-10 | There is no README, runbook or usage doc for the tool (T8.7). `impl-plan.md` has no status column, so progress is untracked. | repo tree | Low |

## 3. Code-Level Defects Found

| ID | Defect | Evidence |
|---|---|---|
| D-1 | The scrubber corrupts legitimate docstrings. Standard `Args:` entries are redacted. Because docs are generated from scrubbed text, this damages output and hurts the NFR-1 accuracy target. | `token: the parsing token...` becomes `token: [REDACTED] parsing token...`. `password: str, ...` becomes `password: [REDACTED], ...`. `secret_key: Key used for signing` becomes `secret_key: [REDACTED] used for signing`. Cause: `scripts/sync_docs.py:22-28`, where the bare `TOKEN`, `PASSWORD`, `SECRET_KEY` alternatives followed by `:` act as assignments. |
| D-2 | Class fields are not extracted. `HealthResponse.status` and `.message` (annotated attributes) are dropped, which blocks US-5 (schema sync). | `extract_class` handles methods only |
| D-3 | Symbol discovery is shallow: only `tree.body`. It misses symbols under `if`/`try` blocks, nested classes, decorators, `__all__`, `__init__` and dunder methods (the `_` prefix check excludes them), and constants. | `public_symbol`, `parse_python_source` |
| D-4 | Signatures are emitted as a single string. US-2 needs structured params, defaults and return type to diff reordered or renamed parameters. | `format_signature` |
| D-5 | Resource limits are checked after `ast.parse` has already run, so a deeply nested file can hit `RecursionError` or `MemoryError` first. The per-file timeout from T1.2 is absent. | `parse_python_source` |
| D-6 | A stale pytest cache references `tests/test_sync.py` and a failing JWT `Bearer` case. That case is not in the current suite, so a regression test is missing. | `.pytest_cache/v/cache/lastfailed` |
| D-7 | Uncommitted work: the scrubber and test changes are not committed. | `git status` |

## 4. Jira Structure

Conventions:
- Estimates use S/M/L/XL from `impl-plan.md` (S = 1-2 days, M = 3-5 days, L = 1-2 weeks).
- Priority: P0 = Highest, P1 = High.
- Labels are the epic key plus `doc-sync`.
- "Links" are Jira "is blocked by" links.
- Existing `impl-plan.md` task IDs are in brackets for traceability.

### EPIC DS-1: Close Documentation Drift and Establish Baseline (do first)

| Story | Pri | Est | Acceptance criteria |
|---|---|---|---|
| DS-1.1 Commit pending work and add CI test/lint steps (G-5, D-7) | P0 | S | Pending changes are committed. CI runs `pytest` and `ruff check`. Dev dependencies are pinned in `pyproject.toml`. |
| DS-1.2 Fix the scrubber false positives and add regression tests (D-1, D-6) | P0 | M | `Args:` entries for token/password/secret_key are preserved. Real assignments, Bearer/JWT, PEM and `ghp_`/`sk-` tokens are still redacted. A fixture covers both classes. |
| DS-1.3 Record architecture decisions T0.1 (G-9) | P0 | S | A decision record answers the 10 items in `design-review.md` section 6, including marker semantics and config trust boundary. |
| DS-1.4 Reconcile architecture layout with the repo (G-2) | P0 | S | The tool moves out of `scripts/` and `src/` is excluded from analysis, or the architecture is amended. The sample source and tool code are separated (for example `examples/` vs `src/doc_sync/`). |
| DS-1.5 Add README and a requirement-to-task traceability matrix; add a status column to the plan (G-8, G-10) | P1 | S | Every FR/NFR maps to a Jira key and a test. |
| DS-1.6 Fix workflow gaps: consume `base`/`head`, add PR path filter, `if: always()` on upload (G-3, G-6) | P0 | M | A Markdown-only PR does not run. A failed parse still uploads the report. Dispatch inputs change the analysed range. |

### EPIC DS-2: Safe Detection (Phase 0-1)

| Story | Pri | Est | Links | Notes |
|---|---|---|---|---|
| DS-2.1 Result/status schema [T0.4] | P0 | S | DS-1.3 | success, skipped, ambiguous, conflict, transient and permanent failure |
| DS-2.2 Test fixtures and expected-record corpus [T0.3] | P0 | M | DS-1.2 | Versioned. Also becomes the accuracy corpus for DS-8.4. |
| DS-2.3 Git changed-file/snapshot module [T1.1] | P0 | M | DS-1.4 | Argument arrays only, handles deleted files |
| DS-2.4 Harden parser limits: pre-parse byte/line cap, timeout, recursion guard (D-5) [T1.2] | P0 | M | DS-2.3 | |
| DS-2.5 Parser v2: structured params/returns, class fields, nested/conditional symbols, `__all__`, dunder policy (D-2, D-3, D-4) [T1.3] | P0 | L | DS-2.4 | Output stays AST-only |
| DS-2.6 Base/head change model: add, remove, modify records [T1.4] | P0 | M | DS-2.5, DS-2.1 | Covers rename, reorder, return-type change, docstring change |
| DS-2.7 API/schema adapter interface [T1.6] | P1 | L | DS-2.6 | Does not block the core pipeline |
| DS-2.8 Marked doc-comment parser [T1.7] | P1 | M | DS-2.6 | |

### EPIC DS-3: Mapping and Markdown Generation (Phase 2)

| Story | Pri | Est | Links |
|---|---|---|---|
| DS-3.1 Config file + loader + mapping overrides [T2.1] | P0 | M | DS-1.3 |
| DS-3.2 Managed marker parser/section loader [T2.4] | P0 | M | DS-3.1 |
| DS-3.3 Convention-based target inference [T2.2] | P1 | L | DS-2.6, DS-3.1 |
| DS-3.4 Ambiguity/unmapped reporting [T2.3] | P0 | M | DS-3.3 |
| DS-3.5 Deterministic Markdown renderer, populates `docs/api/sample.md` and closes G-1 [T2.5] | P0 | L | DS-2.6, DS-3.2, DS-3.4 |
| DS-3.6 Markdown/diff validator [T2.8] | P0 | L | DS-3.5 |
| DS-3.7 LLM formatter with schema-constrained output [T2.6] | P1 | L | DS-3.2, DS-3.5, DS-1.2 |
| DS-3.8 Token/cost budgets [T2.7] | P1 | M | DS-3.7 |

### EPIC DS-4: Checkpoints, Concurrency, Loop Guards (Phase 3)

All are P0 except DS-4.5, which is P1. Estimates and ordering follow `impl-plan.md` Phase 3.

| Story | Est | Links |
|---|---|---|
| DS-4.1 Checkpoint storage [T3.1] | L | DS-2.6, DS-3.6 |
| DS-4.2 Stale-run / latest-HEAD check [T3.2] | M | DS-4.1 |
| DS-4.3 Bot commit and branch loop guards [T3.3] | M | DS-4.1 |
| DS-4.4 Workflow concurrency key [T3.4] | M | DS-4.1 |
| DS-4.5 Interruption/retry recovery [T3.5] | M | DS-4.4 |
| DS-4.6 Circuit breaker [T3.6] | S | DS-4.3 |

### EPIC DS-5: Secure Workflow (Phase 4)

| Story | Pri | Est | Links |
|---|---|---|---|
| DS-5.1 Source-only triggers [T4.1] | P0 | M | DS-2.3, DS-4.3 |
| DS-5.2 Fork-safe read-only analysis job [T4.2] | P0 | M | DS-5.1 |
| DS-5.3 Trusted delivery job, separate credentials [T4.3] | P0 | L | DS-3.6, DS-4.1 |
| DS-5.4 Manual dispatch for base/head [T4.4] | P1 | M | DS-5.3 |
| DS-5.5 Per-job least-privilege permissions [T4.5] | P0 | M | DS-5.3 |
| DS-5.6 Pin Actions to SHAs and lock Python deps (G-5) [T4.6] | P0 | S | none |
| DS-5.7 Secret masking, artifact redaction, log policy [T4.7] | P0 | M | DS-5.2 |

### EPIC DS-6: PR Delivery (MVP boundary) (Phase 5)

| Story | Pri | Est | Links |
|---|---|---|---|
| DS-6.1 Git delivery module [T5.1] | P0 | L | DS-3.6, DS-4.1 |
| DS-6.2 Canonical docs branch and PR create/update [T5.2] | P0 | L | DS-6.1, DS-4.4 |
| DS-6.3 Traceable PR summary and commit trailers [T5.3] | P0 | M | DS-6.2 |
| DS-6.4 Conflict detection [T5.4] | P0 | M | DS-6.2 |
| DS-6.5 PR idempotency [T5.5] | P0 | M | DS-6.3 |

### EPIC DS-7: Direct Delivery (post-MVP, gated) (Phase 6)

| Story | Pri | Est | Links |
|---|---|---|---|
| DS-7.1 Admin-controlled direct config and allowlist [T6.1] | P0 | M | DS-6.5 |
| DS-7.2 Protected-environment and branch-protection check [T6.2] | P0 | M | DS-7.1 |
| DS-7.3 Direct commit with conditional push [T6.3] | P1 | L | DS-7.2 |
| DS-7.4 Direct-mode loop guard [T6.4] | P0 | M | DS-7.3 |
| DS-7.5 Rollback runbook [T6.5] | P1 | S | DS-7.3 |

### EPIC DS-8: Reporting and Validation (Phases 7-8)

| Story | Pri | Est | Links |
|---|---|---|---|
| DS-8.1 Run summary, machine and human readable [T7.1] | P0 | M | DS-2.1 |
| DS-8.2 Partial-failure transaction and checkpoint rules [T7.3] | P0 | L | DS-4.1, DS-8.1 |
| DS-8.3 Retry classification [T7.4] | P0 | M | DS-8.2 |
| DS-8.4 Accuracy suite, 95% target [T8.6] | P0 | L | DS-2.2, DS-3.6 |
| DS-8.5 Integration, security, concurrency test suites [T8.2-T8.4] | P0 | L | DS-6.5, DS-5.5 |
| DS-8.6 1,000-file benchmark, P95 < 5 min [T8.5] | P1 | M | DS-2.4, DS-3.8 |
| DS-8.7 Metrics and correlation IDs [T7.2] | P1 | M | DS-8.1 |
| DS-8.8 Operator runbook [T8.7] | P1 | S | DS-6.5 |

## 5. Suggested Sprints

| Sprint | Scope | Outcome |
|---|---|---|
| 1 | DS-1.* | Baseline fixed, defects D-1/D-6 closed, decisions recorded, CI honest |
| 2 | DS-2.1-2.6, DS-5.6 | Detection produces change records |
| 3 | DS-3.1-3.6 | `sample.md` populated deterministically (G-1 closed) |
| 4 | DS-4.*, DS-5.1-5.5, DS-5.7 | Loop-safe, fork-safe workflow |
| 5 | DS-6.*, DS-8.1 | PR delivery MVP |
| 6 | DS-8.2-8.5 | Validated MVP |
| Later | DS-2.7/2.8, DS-3.7/3.8, DS-7.*, DS-8.6-8.8 | Optional and gated work |

## 6. Risks and Open Questions

- DS-1.3 blocks the config, checkpoint and delivery epics. The LLM provider and data policy must be decided early. LLM formatting is optional because the deterministic renderer covers signatures and fields.
- The 95% accuracy target (NFR-1) cannot be measured until DS-2.2 and DS-8.4 exist. The corpus should be built alongside the parser, not afterwards.
- Direct mode (DS-7) should stay out of the MVP, as `impl-plan.md` already recommends.
