# Automated Documentation Sync - Implementation Plan

## 1. Delivery Strategy

Implement the system in milestones. PR review remains the default delivery mode. Direct commits remain disabled until security, concurrency, and protected-branch controls pass.

### Complexity Scale

- **S:** 1-2 days
- **M:** 3-5 days
- **L:** 1-2 weeks
- **XL:** More than 2 weeks

Each task has explicit dependencies, deliverables, validation criteria, and blocked status where applicable.

## 2. Prioritized Task List

### Phase 0: Decisions and Test Foundation

| ID | Task | Priority | Complexity | Dependencies | Blocked status | Validation criteria |
|---|---|---|---|---|---|---|
| T0.1 | Approve architecture decisions: trusted LLM, external data policy, PR/direct mode, checkpoint storage, and canonical documentation branch | P0 | S | None | Not blocked | Signed design decision or configuration specification exists; data handling and branch policy are unambiguous |
| T0.2 | Create repository layout, Python 3.10+ environment, pinned dependencies, test configuration, and lint/type-check commands | P0 | S | T0.1 | Not blocked | Fresh environment installs and runs the test entry point successfully |
| T0.3 | Create representative source fixtures and expected AST/change-model fixtures | P0 | M | T0.2 | Not blocked | Fixtures cover docstrings, signatures, public/private symbols, classes, comments, API schema changes, syntax errors, secrets, and large files |
| T0.4 | Define status and result schema for parser, mapping, generation, validation, delivery, and partial-failure outcomes | P0 | S | T0.2 | Not blocked | Schema distinguishes success, skipped, ambiguous, conflict, transient, and permanent failure |

**Exit criteria:** The implementation has a reproducible environment and fixture contract before parser coding begins.

### Phase 1: Safe Source Detection

| ID | Task | Priority | Complexity | Dependencies | Blocked status | Validation criteria |
|---|---|---|---|---|---|---|
| T1.1 | Implement Git changed-file and snapshot module using Git CLI | P0 | M | T0.2 | Not blocked | Correct base/head diff, source filtering, deleted-file handling, and no shell argument injection |
| T1.2 | Add file, byte, AST-node, nesting, and parser timeout limits | P0 | M | T1.1, T0.3 | Not blocked | Oversized/deep/malformed inputs terminate safely and report a resource limit status |
| T1.3 | Implement normalized Python AST parser using `ast.parse` | P0 | L | T1.1, T1.2 | Not blocked | Extracts module/class/function names, public visibility, docstrings, signatures, annotations, defaults, and locations without import/execution |
| T1.4 | Implement base/head change model for add, remove, and modify records | P0 | M | T1.3, T0.4 | Blocked by T1.3 | Renames, parameter changes, return annotations, public additions/removals, and docstring changes become deterministic records |
| T1.5 | Implement secret and sensitive-text redaction at parser boundaries | P0 | M | T1.3, T0.4 | Blocked by T1.3 | Fixture secrets and API-key patterns never enter logs or provider payloads |
| T1.6 | Implement API/schema parser adapter interface and initial supported adapter | P1 | L | T1.4 | Blocked by T1.4 | Routes and schema fields produce the same normalized change-model shape as Python AST records |
| T1.7 | Implement source-comment documentation parser | P1 | M | T1.4 | Blocked by T1.4 | Explicitly marked documentation comments are detected; ordinary comments and private members are excluded unless configured |

**Exit criteria:** Changed source can be converted into normalized, bounded, auditable records without executing repository code.

### Phase 2: Mapping and Markdown Generation

| ID | Task | Priority | Complexity | Dependencies | Blocked status | Validation criteria |
|---|---|---|---|---|---|---|
| T2.1 | Implement explicit source-to-documentation mapping configuration | P0 | M | T0.2, T0.4 | Not blocked | Explicit mappings override inference and invalid mappings fail clearly |
| T2.2 | Implement convention-based Markdown target inference | P1 | L | T1.4, T2.1 | Blocked by T1.4 and T2.1 | README, guide, API, and module documentation targets are found for known fixtures |
| T2.3 | Implement ambiguity detection and unmapped-change reporting | P0 | M | T2.1, T2.2 | Blocked by T2.2 | One source change cannot silently modify multiple candidates; skipped cases appear in run status |
| T2.4 | Implement managed Markdown markers and scoped section loader | P0 | M | T2.1 | Blocked by T2.1 | Only configured managed sections can be selected or replaced |
| T2.5 | Implement deterministic Markdown renderer for signatures, parameters, return values, and API fields | P0 | L | T1.4, T2.3, T2.4 | Blocked by T1.4, T2.3, T2.4 | Formatting is stable across repeated runs and preserves manual content outside managed markers |
| T2.6 | Implement LLM formatter adapter with schema-constrained output | P1 | L | T1.5, T2.4, T2.5 | Blocked by T1.5 and T2.4 | Provider receives only bounded structured changes/Markdown context; invalid schema or output is rejected |
| T2.7 | Implement prompt context budgets and token/cost accounting | P1 | M | T2.6 | Blocked by T2.6 | Input/output and run limits are enforced before provider calls; over-budget work is skipped or queued |
| T2.8 | Implement Markdown/diff validator | P0 | L | T2.4, T2.5 | Blocked by T2.4 and T2.5 | No edit outside allowlisted files/markers, no duplicate/invalid markers, no hidden executable directives, and no unrelated heading removal |

**Exit criteria:** Every candidate diff is deterministic, traceable, scoped, bounded, and independently validatable.

### Phase 3: Checkpoints, Concurrency, and Loop Guards

| ID | Task | Priority | Complexity | Dependencies | Blocked status | Validation criteria |
|---|---|---|---|---|---|---|
| T3.1 | Implement synchronization checkpoint storage by repository, branch, source SHA, and file hash | P0 | L | T1.4, T2.8 | Blocked by T1.4 and T2.8 | Missing, stale, and out-of-order checkpoints are handled safely; checkpoint advances only after delivery |
| T3.2 | Implement PR base/head stale-run and latest-HEAD checks | P0 | M | T1.1, T3.1 | Blocked by T3.1 | A PR update during processing rechecks current HEAD and never delivers stale content |
| T3.3 | Implement bot commit and bot branch loop guards | P0 | M | T3.1 | Blocked by T3.1 | Bot-authored commits and designated documentation branches cannot recursively trigger source analysis |
| T3.4 | Implement workflow serialization/concurrency key and in-progress policy | P0 | M | T3.1 | Blocked by T3.1 | Concurrent runs for one source/target branch do not race or create duplicate deliveries |
| T3.5 | Implement runner interruption and retry recovery | P1 | M | T3.1, T3.4 | Blocked by T3.1 and T3.4 | Termination leaves no advanced checkpoint; rerun detects and reuses or reconciles candidate work |
| T3.6 | Implement maximum-run and circuit-breaker controls | P0 | S | T3.3 | Blocked by T3.3 | Repeated bot loops automatically stop and emit a failure status |

**Exit criteria:** A generated commit or PR cannot recursively trigger or race the pipeline, and checkpoints represent only successfully delivered state.

### Phase 4: Secure GitHub Actions and Workflow Integration

| ID | Task | Priority | Complexity | Dependencies | Blocked status | Validation criteria |
|---|---|---|---|---|---|---|
| T4.1 | Create source-only push and pull request workflow trigger configuration | P0 | M | T1.1, T3.3 | Blocked by source parser and loop guard | Markdown-only changes do not run source synchronization; relevant source paths do |
| T4.2 | Create fork-safe read-only analysis job | P0 | M | T1.3, T1.5, T4.1 | Blocked by parser and T4.1 | Fork PR analysis has no secrets or write token and does not execute source modules |
| T4.3 | Create trusted delivery job with separate write credentials | P0 | L | T2.8, T3.1, T3.4, T4.1 | Blocked by validator, checkpoint, and workflow delivery foundations | Delivery job receives structured input only and cannot consume arbitrary source checkout instructions |
| T4.4 | Add manual workflow dispatch for branch/commit selection | P1 | M | T4.1, T4.3 | Blocked by trusted workflow | Administrator can select base/head and receives complete run status |
| T4.5 | Add event-specific least-privilege workflow permissions | P0 | M | T4.1, T4.2, T4.3 | Blocked by workflow jobs | Read-only fork jobs cannot write; delivery jobs contain only required write permissions |
| T4.6 | Pin GitHub Actions dependencies and Python lock dependencies | P0 | S | T0.2 | Not blocked | CI verifies approved versions/SHAs and locked dependency installation |
| T4.7 | Add secret masking, artifact redaction, and log policy | P0 | M | T1.5, T4.2, T4.3 | Blocked by parser and workflow secrets | Secret fixtures do not appear in logs, artifacts, prompts, or PR text |

**Exit criteria:** GitHub Actions runs fork-safe analysis and trusted, least-privilege delivery from separate stages.

### Phase 5: Pull Request Delivery

| ID | Task | Priority | Complexity | Dependencies | Blocked status | Validation criteria |
|---|---|---|---|---|---|---|
| T5.1 | Implement repository delivery module using Git CLI | P0 | L | T2.8, T3.1 | Blocked by validated diff and checkpoint | Creates fast-forward branches/commits, never force-pushes, and preserves Markdown-only scope |
| T5.2 | Implement canonical documentation branch and PR creation/update | P0 | L | T5.1, T3.4 | Blocked by T5.1 and concurrency controls | At most one canonical PR per source run; updated PR uses latest validated diff |
| T5.3 | Add traceable PR summary and commit metadata | P0 | M | T5.2 | Blocked by T5.2 | PR lists source SHA, source files, mappings, skipped items, and generator version |
| T5.4 | Implement conflict detection and manual-resolution status | P0 | M | T5.1, T5.2 | Blocked by T5.1 and T5.2 | Concurrent Markdown edits are reported and left unresolved; no overwrite |
| T5.5 | Implement PR idempotency | P0 | M | T5.2, T5.3 | Blocked by T5.2 | Repeated unchanged source state updates or creates no PR/commit content |

**Exit criteria:** Pull request delivery is canonical, auditable, conflict-safe, and idempotent.

### Phase 6: Direct Delivery

| ID | Task | Priority | Complexity | Dependencies | Blocked status | Validation criteria |
|---|---|---|---|---|---|---|
| T6.1 | Implement administrator-controlled direct-mode configuration and branch allowlist | P0 | M | T0.1, T3.1, T5.5 | Blocked until PR implementation and direct-mode decision are complete | PR changes cannot enable or expand direct-write targets |
| T6.2 | Implement protected-environment approval and branch-protection verification | P0 | M | T6.1, T4.5 | Blocked by T6.1 and least-privilege workflow | Unapproved/unallowlisted/protected branches are rejected before generation or push |
| T6.3 | Implement direct commit, conditional push, and source SHA metadata | P1 | L | T5.1, T6.2 | Blocked by T6.2 | No commit for unchanged docs; no force push; stale target state is rejected |
| T6.4 | Implement direct-mode loop guard and [skip ci]-independent bot guard | P0 | M | T3.3, T6.3 | Blocked by T6.3 | Direct bot commit produces no recursive synchronization run |
| T6.5 | Document rollback and git revert procedure | P1 | S | T6.3 | Blocked by T6.3 | Revert or corrected-source run restores source-aligned documentation |

**Exit criteria:** Direct delivery is disabled by default and allowed only for explicitly approved branches in a protected environment.

### Phase 7: Reporting, Recovery, and Observability

| ID | Task | Priority | Complexity | Dependencies | Blocked status | Validation criteria |
|---|---|---|---|---|---|---|
| T7.1 | Implement machine-readable and human-readable run summary | P0 | M | T0.4, T4.1 | Blocked by workflow and status schema | Summary identifies source/output files, statuses, source SHA, run ID, and failures |
| T7.2 | Implement structured metrics and correlation IDs | P1 | M | T7.1 | Blocked by T7.1 | Detection, mapping, generation, delivery, conflict, and provider latency are traceable |
| T7.3 | Implement partial-failure transaction and checkpoint rules | P0 | L | T3.1, T7.1 | Blocked by T3.1 and status reporting | Successful independent files apply atomically; unresolved files never advance checkpoint |
| T7.4 | Implement retry classification and bounded retries | P0 | M | T7.3 | Blocked by T7.3 | Only transient provider/repository failures retry; deterministic failures do not |
| T7.5 | Implement PR/workflow audit links and source-to-doc traceability | P1 | M | T5.3, T7.1 | Blocked by PR delivery and reporting | Every doc change links to source file/SHA and mapping/generator metadata |

**Exit criteria:** Operators can explain every generated, skipped, conflicted, and failed result.

### Phase 8: End-to-End Validation

| ID | Task | Priority | Complexity | Dependencies | Blocked status | Validation criteria |
|---|---|---|---|---|---|---|
| T8.1 | Add unit tests for AST, change model, mapping, formatter, validator, and Git module | P0 | L | T1.4, T2.8 | Blocked by core modules | Coverage includes requirements and all design-review security fixtures |
| T8.2 | Add integration tests for push, PR, manual, direct, and partial-failure flows | P0 | L | T4.1, T5.5, T7.3 | Blocked by workflow and delivery | Fixtures prove trigger, delivery, reporting, conflict, and recovery behavior |
| T8.3 | Add security tests for fork PRs, secrets, prompt injection, injection in filenames, and protected branches | P0 | L | T4.5, T4.7, T6.2 | Blocked by secure workflow and direct controls | Review findings DR-1 through DR-13 are tested; no write token or secret reaches fork analysis |
| T8.4 | Add concurrency and loop test suite | P0 | L | T3.4, T3.6, T5.5 | Blocked by concurrency and loop guards | Two pushes, stale PR updates, bot commits, runner termination, and repeated runs pass |
| T8.5 | Build 1,000-file benchmark fixture and measure P95 runtime | P1 | M | T1.2, T2.7, T7.2 | Blocked by bounded parser and metrics | P95 is under 5 minutes or a tested queue/defer mode is documented |
| T8.6 | Operationalize the 95 percent detection accuracy fixture suite | P0 | L | T1.7, T1.6, T2.8 | Blocked by supported parsers and validator | Precision/recall/false-positive/false-negative report meets >=95 percent detection for the versioned fixture corpus |
| T8.7 | Add documentation and operator runbook | P1 | S | T5.5, T7.1 | Blocked by stable delivery/reporting | Admin can configure mappings, direct mode, rollback, and resolve conflicts |

**Exit criteria:** The implementation passes security, concurrency, accuracy, performance, and repository-behavior acceptance tests.

## 3. Recommended Execution Order

The critical path is:

```text
T0.1 -> T0.2 -> T1.1 -> T1.2 -> T1.3 -> T1.4 -> T2.1 -> T2.4 -> T2.5 -> T2.8
      -> T3.1 -> T3.3 -> T3.4 -> T4.1 -> T4.2 -> T5.1 -> T5.2 -> T7.1 -> T8.x
```

PR delivery is a separate milestone and should precede direct delivery. Optional or uncertain components, including API/schema and source-comment adapters, should not block the core Python docstring and signature pipeline.

## 4. Milestones and Blocked Tasks

### M1: Safe Parser

- Includes T0.1-T0.4 and T1.1-T1.5.
- Deliverable: changed Python source becomes normalized, bounded, secret-safe AST records.
- Blocked: T1.6/T1.7 and all Markdown generation until T1.4 is complete.

### M2: Markdown Candidate

- Includes T2.1-T2.8.
- Deliverable: validated, source-mapped Markdown candidates with optional LLM prose formatting.
- Blocked: mapping is blocked by M1; delivery is blocked by strict validation.

### M3: Secure Workflow Foundation

- Includes T3.1-T3.6 and T4.1-T4.7.
- Deliverable: fork-safe read-only analysis, loop guards, serialization, and trusted delivery job separation.
- Blocked: workflow write delivery is blocked until checkpoints and loop guards exist.

### M4: Pull Request Delivery

- Includes T5.1-T5.5.
- Deliverable: canonical, idempotent, auditable PR delivery.
- Blocked: T6 direct delivery remains blocked until M4 and direct environment controls exist.

### M5: Direct Delivery

- Includes T6.1-T6.5.
- Deliverable: protected-environment direct commits for allowlisted branches.
- Blocked until M3/M4 security gates pass.

### M6: Production Validation

- Includes T7.1-T7.5 and T8.1-T8.7.
- Deliverable: acceptance-tested, benchmarked, observable system.
- Blocked until core parser, Markdown, workflow, and PR delivery paths are complete.

## 5. Security Implementation Gates

Implementation may proceed to delivery only after all applicable gates pass:

1. No AST or source parser executes repository code.
2. Fork pull request jobs have neither secrets nor write credentials.
3. External LLM payloads contain only structured, redacted, bounded fields.
4. No direct write occurs outside an administrator allowlist and protected environment.
5. Bot commits and documentation branches cannot recursively trigger synchronization.
6. Concurrent runs and stale runs cannot create duplicate PRs or non-fast-forward pushes.
7. Every generated diff is confined to allowed Markdown files and managed markers.
8. The checkpoint advances only after delivery succeeds.
9. No output, log, artifact, or PR text exposes secret-like source values.
10. A failed or interrupted run can be rerun without duplicate or lost updates.

## 6. Validation Matrix

| Requirement area | Primary tasks | Required evidence |
|---|---|---|
| Docstring/signature detection | T1.3-T1.5, T8.6 | Unit fixtures and >=95 percent detection accuracy |
| API/schema/comment detection | T1.6-T1.7 | Adapter fixture tests and normalized change records |
| Markdown README/guides/API/module output | T2.1-T2.8 | Snapshot and diff tests for every output category |
| Push/PR/manual triggers | T4.1-T4.4 | Workflow integration fixtures |
| PR and direct delivery | T5.1-T5.5, T6.1-T6.5 | Delivery, conflict, rollback, and branch-policy tests |
| Idempotency | T3.1, T5.5, T8.4 | No duplicate branch, commit, PR, or Markdown content |
| Security | T1.5, T4.2-T4.7, T6.1-T6.4, T8.3 | Secret, fork, loop, permission, and branch-policy tests |
| Performance | T1.2, T2.7, T8.5 | P95 benchmark under 5 minutes for 1,000 source files |
| Partial failures | T7.3-T7.4, T8.2 | Independent files complete while failures are reported |
| Traceability | T5.3, T7.1-T7.5 | Run/source SHA/mapping/provider metadata on every result |
