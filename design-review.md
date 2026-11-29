# Design Review: Automated Documentation Sync

**Review basis:** `architecture.md` and `requirements.md`

**Overall assessment:** The architecture is directionally sound, but it is not implementation-ready. The major unresolved risks are workflow-loop prevention, untrusted pull-request execution, concurrent delivery, secret-safe LLM integration, and reconciliation after partial or interrupted runs.

## Risk Rating

| Rating | Meaning |
|---|---|
| Critical | Can corrupt the repository, expose credentials, or create a recurring system failure |
| High | Can produce incorrect documentation, leak sensitive data, or lose updates |
| Medium | Causes operational noise, poor accuracy, or avoidable cost |
| Low | Improves maintainability or observability |

## 1. Critical Findings

### DR-1: Push-trigger loop is not fully controlled

**Risk:** Direct commits or documentation-branch pushes can trigger the workflow again. A `[skip ci]` convention is GitHub-recognized only for workflows configured to honor it and is not a security boundary. It can also be bypassed or confused with contributor intent.

**Required mitigations:**

- Run source-triggered synchronization only for source paths, and run it as a separate workflow from the documentation delivery workflow.
- If direct commits are enabled, add an explicit bot-identity and commit-message filter to the workflow.
- Define an immutable bot branch allowlist and reject source processing when `github.actor` or an authored-by-bot commit is part of a delivery loop.
- Add a single-pass execution marker based on the commit SHA and synchronization state, not prose such as `[skip ci]`.
- Add a maximum-run counter or repository-variable circuit breaker. Fail closed after repeated bot commits.
- Cap concurrency with `concurrency` keyed by repository and target branch.
- Test pushes, pull request updates, bot commits, and manual reruns in CI fixtures.

**Acceptance gate:** A generated commit cannot cause more than one synchronization execution, regardless of workflow trigger configuration.

### DR-2: Pull request workflows are vulnerable to untrusted code execution

**Risk:** A `pull_request` event from a fork can execute repository workflow code before review. Checking out source and running parser dependencies or framework tools with write tokens or secrets can enable secret theft or repository modification.

**Required mitigations:**

- For fork pull requests, use `pull_request` with read-only permissions and no secrets or LLM credentials.
- Parse changed source with the Python `ast` module and do not run setup, build, test, framework, or import hooks.
- Do not use `pull_request_target` unless the workflow has no untrusted checkout and no write operations.
- Separate analysis and delivery jobs, and pass only sanitized source snapshots and structured records between jobs.
- If a pull request from a fork requires a write-capable delivery job, use a manual approval or an event on the trusted default branch after merge.
- Grant the workflow only the token permissions required for that job.

**Acceptance gate:** No write token or secret is available to the untrusted source-analysis stage.

### DR-3: Secret and sensitive-content leakage is not treated as a data-flow boundary

**Risk:** Source code, comments, docstrings, diffs, logs, and LLM requests may contain credentials or proprietary data. Masking GitHub secrets does not cover application secrets, personal data, or repository data sent outside GitHub.

**Required mitigations:**

- Classify source and Markdown contents as sensitive and document whether external LLM processing is permitted.
- Scan AST values, source diffs, and generated prompts for known secret patterns before every external provider call.
- Send structured, allowlisted fields to the LLM. Do not send unrelated source files or environment variables.
- Redact secret-like values in workflow summaries and PR bodies.
- Add provider data-retention, region, and access controls to configuration.
- Encrypt workflow artifacts and set a short retention period.
- Delete temporary source copies and runner artifacts after processing.
- Require explicit repository administrator opt-in before enabling external LLM calls.
- Define which failures, payload fragments, and source locations may be logged.

**Acceptance gate:** A fixture containing secrets in docstrings, comments, environment files, and diffs is not exposed in prompts, logs, artifacts, or pull request text.

## 2. High Findings

### DR-4: Incremental base revision is undefined

**Risk:** The design says to compare against a base or “most recently synchronized” revision but defines no persistence or locking mechanism. It may miss merges, overwrite later changes, or compare a pull request against stale source.

**Required mitigations:**

- Store a synchronization checkpoint as a Git ref or durable workflow artifact containing SHA, target branch, and file hashes.
- For pull requests, use the pull request base SHA and current head SHA for exact comparisons.
- For push/direct mode, use the previously synchronized SHA only when it is an ancestor of the current HEAD.
- If the checkpoint is behind or unavailable, perform a bounded repository scan and mark uncertain mappings instead of guessing.
- Record the source SHA in generated Markdown metadata or commit trailers.
- Never update the checkpoint until delivery succeeds.

**Acceptance gate:** A merge, force push, or out-of-order workflow run cannot silently lose a source change.

### DR-5: Concurrent runs can create duplicate branches or conflicting PRs

**Risk:** Two pushes or repeated workflow runs can update the same documentation branch concurrently. Git operations can race, and a stale PR description or branch can omit later changes.

**Required mitigations:**

- Use `concurrency` with `cancel-in-progress: false` and a target-branch lock key.
- Serialize delivery per repository/target branch through one workflow queue or serialized GitHub job.
- Support only one designated documentation branch per source branch.
- Before delivery, fetch the latest target branch and verify the source base and target state.
- Rebase or reapply candidate changes against the latest branch; reject with a conflict status if reapplication is unsafe.
- Use compare-and-swap or conditional API updates when creating or editing pull requests.
- Defer stale runs that do not target the current source SHA.

**Acceptance gate:** Concurrent pushes produce at most one canonical documentation PR and no non-fast-forward or forced push.

### DR-6: Validation is insufficiently defined

**Risk:** “Valid Markdown” and “unrelated edits” checks do not prevent a malicious or incorrect LLM output from changing links, code examples, headings, or beyond-marker content.

**Required mitigations:**

- Constrain output with a JSON schema or return only text for an explicitly named managed section.
- Parse the returned content and verify exact marker boundaries.
- Before writing, assert:
  - no file path outside allowlisted documentation targets;
  - no change outside managed markers;
  - no heading or symbol removal not represented by a source change;
  - no duplicate managed sections;
  - normalized generated content differs only for mapped source records.
- Reject output containing HTML, executable content, raw control characters, or unexpected Markdown directives unless explicitly allowed.
- Add snapshot tests and diff snapshots for formatter regressions.

**Acceptance gate:** Any rejected change is traceable to a specific invariant, and no unrelated text can be committed.

### DR-7: Partial failure semantics are ambiguous

**Risk:** Continuing independent files can produce partial commits or PRs, but the workflow has no transaction, rollback, or partial-success data contract.

**Required mitigations:**

- Separate records by status: applied, skipped, ambiguous, conflict, provider failure, parser failure, and validation failure.
- Apply all validated outputs to one candidate worktree, then deliver or report atomically.
- Commit all independent updates together only after the run passes a final validation.
- If delivery fails after commit creation, preserve a local worktree artifact and retry IDempotently by SHA.
- Do not mark unresolved files complete in the checkpoint.
- Retry only provider or transient delivery failures; do not retry deterministic parse or mapping failures.
- Publish a machine-readable workflow artifact in addition to human-readable output.

**Acceptance gate:** A failed file never blocks an independent successful file, and no successful file is lost or marked synchronized prematurely.

### DR-8: Direct branch protection is not enforced in the architecture

**Risk:** Configuration could authorize an incorrect branch or be changed in a pull request. Protected-branch push rules may fail late, while the pipeline may already mutate local state.

**Required mitigations:**

- Resolve direct mode from an administrator-controlled configuration outside PR-editable source paths.
- Maintain an immutable allowlist of target branches, and reject default, release, or protected branches unless separately approved.
- Verify branch protection and write status before generation.
- Require environment approval or protected environment policy for direct-write runs.
- Use an environment-specific deployment secret rather than repository-wide write permission.
- Never treat a failed push as successful documentation synchronization.

**Acceptance gate:** An unconfigured branch, protected branch, or modified PR config cannot enable direct writes.

## 3. Medium Findings

### DR-9: 1,000-file performance target lacks a bounded algorithm

**Risk:** Checking out full histories, comparing whole ASTs, loading every Markdown file, or calling an LLM once per symbol can exceed the five-minute target.

**Required mitigations:**

- Diff changed files and use a bounded maximum of files per event.
- Cache parser dependencies and repository AST snapshots by source SHA.
- Parse only changed source files and load only mapped Markdown targets.
- Batch independent symbols into one provider request only where bounded and traceable.
- Set hard limits for files, symbols, and bytes per run.
- Queue or defer large runs rather than exceeding GitHub Actions limits.
- Record P50, P95, provider latency, and parser latency in workflow metrics.

**Acceptance gate:** A 1,000-file benchmark fixture completes within 5 minutes at P95, or a documented queue mode is activated.

### DR-10: Token accounting is incomplete

**Risk:** Input chunks, model overhead, output retries, Markdown context, and concurrent calls can exceed provider limits or cost budgets.

**Required mitigations:**

- Maintain an explicit input/output token budget per symbol and per run.
- Count only prompt plus expected response output when scheduling work.
- Chunk docstrings deterministically and avoid including unchanged Markdown repeatedly.
- Use structured or extracted fields before prompt formatting.
- Implement exponential backoff and provider-specific retry limits.
- Prefer deterministic rendering for signatures and fields.
- Enforce a run-level cost ceiling and stop new provider calls after it is reached.

**Acceptance gate:** Provider limit and cost budgets are enforced before dispatch, not discovered during retries.

### DR-11: No parser resource limits

**Risk:** Malicious or malformed source files can cause memory, CPU, or nesting abuse, especially in pull request events.

**Required mitigations:**

- Limit file count and source bytes.
- Set per-file AST timeout and memory limits.
- Reject deeply nested AST structures and oversized node counts.
- Run parsers with a clean checkout and OS-level resource limits where available.
- Do not execute setup hooks or framework plugins from untrusted source.
- Continue independent files while recording parser resource failures.

**Acceptance gate:** Oversized or malformed files cannot consume the full runner or block independent files.

### DR-12: Accuracy target is not operationalized

**Risk:** A 95 percent result may be measured against fixtures that do not represent real repository cases.

**Required mitigations:**

- Publish a versioned fixture corpus with changed docstrings, signatures, classes, API schemas, comments, and false positives.
- Report precision, recall, false positives, false negatives, mapping ambiguity, and parser failure separately.
- Run accuracy tests in pull request CI.
- Require a baseline comparison for parser and prompt changes.
- Fail only when accuracy drops below the configured threshold for the designated fixture set.

**Acceptance gate:** Accuracy metrics include every relevant change category and are reproducible in CI.

### DR-13: Observability lacks correlation and audit identity

**Risk:** Workflow logs cannot reliably show which run changed which source SHA or why a mapping was skipped.

**Required mitigations:**

- Emit a run ID and source/target SHA for every decision.
- Structure logs as JSON or upload machine-readable summaries.
- Include source file and symbol locations in PR descriptions and commit metadata.
- Record model/provider metadata and prompt version, not prompt content if sensitive.
- Add metrics for detection, mapping, generation, delivery, and conflict outcomes.

**Acceptance gate:** A delivery or omission can be traced back to one source SHA and one pipeline decision.

## 4. Concurrency and Failure Matrix

| Scenario | Required behavior |
|---|---|
| Two pushes arrive together | Serialize by target branch; skip stale runs or reconcile against current HEAD. |
| PR branch receives a new commit during run | Re-run diff against the latest head; never deliver stale output. |
| Concurrent bot commit and user commit | Re-fetch target branch; reapply only validated Markdown changes. |
| Markdown conflict | Skip target file and report manual resolution. |
| Provider timeout | Retry transiently within budget; otherwise mark manual review. |
| Provider returns invalid output | Reject and do not write. |
| Invalid source syntax | Report parser failure and continue independent files. |
| Push delivery fails | Preserve candidate diff and return retryable failure; do not advance checkpoint. |
| PR delivery fails after branch creation | Reuse the branch and PR by stable naming and source SHA. |
| Runner is terminated | Store no completion checkpoint; rerun from source SHA. |
| Config is modified in PR | Load administrator-approved config from base/default branch, not the untrusted PR. |

## 5. Security Test Requirements

The implementation should add tests for:

- Fork PR with no secrets and read-only token.
- Malicious docstring containing Markdown directives or secret-looking text.
- Secret and API-key patterns in source, comments, generated prompts, and logs.
- Oversized source file and deeply nested AST.
- Overlapping and ambiguous source-to-documentation mappings.
- Concurrent PR updates and stale source SHAs.
- Direct-write attempts to unallowlisted or protected branches.
- Force-push prevention and non-fast-forward delivery.
- LLM invalid JSON, prompt overflow, timeout, and partial response.
- Bot commit workflow-loop prevention.
- Repeated run idempotency.
- Partial-run recovery and checkpoint advancement.
- Artifact redaction and short retention.
- Supply-chain pinning and dependency lock validation.

## 6. Required Architecture Decisions Before Implementation

1. Select a trusted LLM provider, data-handling mode, and prompt policy.
2. Decide whether PR analysis is fork-safe and whether direct mode is in scope for protected branches.
3. Define source-base, synchronization-checkpoint, and per-branch state storage.
4. Define the one canonical documentation branch and PR naming strategy.
5. Specify exact managed Markdown marker semantics and invalid-output rules.
6. Define the config trust boundary and which repository roles may edit it.
7. Add run-level file, byte, symbol, token, and cost limits.
8. Specify retry, partial-success, rollback, and checkpoint transaction behavior.
9. Define workflow permissions per event type and per delivery mode.
10. Add benchmark and accuracy fixture requirements to the acceptance suite.

## 7. Recommended Implementation Priorities

1. Implement fork-safe AST parsing and read-only pull request analysis.
2. Implement one-pass loop guards and serialized delivery.
3. Implement explicit sync checkpoints and stale-run checks.
4. Implement managed Markdown markers and strict output validation.
5. Implement secret-safe prompt construction and redaction.
6. Implement PR delivery before direct-write mode.
7. Add bounded batching and token/cost accounting.
8. Add concurrency, interruption, and partial-failure tests.
9. Add accuracy and performance benchmarks.
10. Enable direct mode only after protected-environment and branch allowlist controls pass.
