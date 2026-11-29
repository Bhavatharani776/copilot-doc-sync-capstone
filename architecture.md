# Automated Documentation Sync - Architecture

## 1. Purpose

This document defines the architecture for a pipeline that detects source-code changes in one GitHub repository and synchronizes relevant Markdown documentation. The design is based on the requirements in `requirements.md`.

## 2. High-Level Component Diagram

```mermaid
flowchart LR
    DEV[Developer] -->|Push or pull request| GH[GitHub Repository]
    DEV -->|Manual workflow dispatch| GH

    GH --> GHA[GitHub Actions Workflow]
    GHA --> DIFF[Git Diff / File Selector]
    DIFF --> AST[Python AST Parser Module]
    AST --> EXTRACT[Documentation Change Model]
    EXTRACT --> MAP[Source-to-Docs Mapper]
    MAP --> DOC[Existing Markdown Documents]
    DOC --> FORMAT[LLM Formatter]
    EXTRACT --> FORMAT
    FORMAT --> VALIDATE[Diff Validator]
    VALIDATE -->|Approved direct mode| GIT[Git CLI]
    VALIDATE -->|Review-first mode| PR[GitHub Pull Request]

    GIT --> GH
    PR --> GH
    GH --> OUTPUT[Updated Markdown Documentation]
```

## 3. Technology Choices

| Area | Technology | Rationale |
|---|---|---|
| Runtime | Python 3.10+ | Supports modern syntax, AST APIs, and mature GitHub Actions integration. |
| Source analysis | Python `ast` module | Parses Python docstrings, public declarations, and function/class signatures without executing repository code. |
| API/schema analysis | Repository-specific parser adapters | Framework metadata or supported OpenAPI and source-schema formats are extracted through isolated parsers. |
| Automation | GitHub Actions | Provides push, pull request, and manual workflow triggers with repository-scoped secrets and permissions. |
| Repository operations | Git CLI | Checks out revisions, compares diffs, creates commits, and pushes branches. |
| Formatting | Configurable LLM formatter | Converts structured source changes into repository-compatible Markdown while preserving managed and manual sections. |
| Output | Markdown files | Matches the required README, guide, API reference, and module-documentation formats. |
| Configuration | YAML or JSON | Defines source paths, documentation paths, mappings, exclusions, and update mode. |

The implementation should not execute imported application modules during parsing. AST analysis is preferred for Python; framework-specific introspection must be isolated and sandboxed.

## 4. Detailed Data Flow

1. **Trigger**
   - GitHub Actions receives a push, pull request open/update/reopen event, or manual workflow dispatch.
   - The workflow determines the source revision and the base revision or most recently synchronized revision.

2. **Checkout and permission setup**
   - GitHub Actions checks out the repository.
   - The workflow uses read and write permissions only for the configured repository operations.
   - Credentials are supplied by GitHub Actions secrets or built-in GitHub tokens.

3. **Changed-file selection**
   - `git diff --name-only <base> <head>` identifies changed files.
   - Source paths are filtered using configuration.
   - Deleted, binary, generated, and excluded files are omitted or reported explicitly.

4. **Source parsing**
   - The Python AST parser reads changed source files from disk.
   - It extracts module, class, and function names, public visibility, signatures, type annotations, docstrings, and line locations.
   - Optional parser adapters extract API routes and schema fields.
   - Parsing failures are attached to the run summary and do not stop independent files.

5. **Change model construction**
   - The parser compares AST or API representations from the base and head revisions.
   - It produces structured `add`, `remove`, or `modify` records for documented elements.
   - Records include source file, symbol, category, old value, new value, commit, and confidence.

6. **Documentation mapping**
   - Explicit mapping overrides are checked first.
   - Convention-based mappings are then considered.
   - Ambiguous or unmapped changes are marked for reporting instead of silently changing multiple files.

7. **Markdown loading and managed-section detection**
   - The mapper loads the target Markdown file.
   - Existing manual content remains outside generated managed markers.
   - If markers are unavailable, only a configured symbol section or explicit mapping may be updated.

8. **LLM formatting**
   - The formatter receives the structured change model and bounded Markdown context, not arbitrary repository contents.
   - It proposes Markdown changes for the relevant generated section.
   - Prompts require output to preserve existing style, avoid unrelated edits, and remain within a configured token budget.
   - The provider response is parsed and rejected if it cannot be constrained to the intended Markdown section.

9. **Diff validation**
   - The candidate output is checked for valid Markdown, duplicate content, unrelated edits, malformed managed markers, and ambiguous symbols.
   - A deterministic Markdown renderer may apply the final update for cases that do not require prose rewriting.
   - The resulting Git diff must contain only configured Markdown files.

10. **Conflict and idempotency checks**
    - The system compares the candidate file against the current head.
    - If a concurrent Markdown edit conflicts, it reports the conflict and does not overwrite the file.
    - It reruns a normalized comparison so unchanged content creates no commit or pull request.

11. **Delivery**
    - **Pull request mode:** Git CLI creates or updates a dedicated documentation branch and opens or updates a pull request. The pull request describes source commits and generated files.
    - **Direct mode:** Git CLI creates a commit only on an explicitly configured branch and pushes it.
    - The system never automatically merges pull requests.

12. **Reporting**
    - GitHub Actions writes a summary showing analyzed sources, detected changes, updated/skipped files, warnings, failures, and delivery details.
    - Each generated change retains source-file and source-commit traceability.

## 5. Key Components and Module Boundaries

### 5.1 Workflow Controller

**Responsibilities**

- Parse GitHub event inputs.
- Resolve base and head revisions.
- Invoke pipeline stages.
- Configure permissions and secrets.
- Publish success, partial-success, or failure status.

**Boundaries**

- Contains no AST, Markdown, or LLM implementation details.
- Delegates source, mapping, generation, and repository operations to separate modules.

### 5.2 Git and File Selection Module

**Responsibilities**

- Run Git operations.
- Determine changed files.
- Apply source and documentation path filters.
- Return snapshot paths and base/head revisions.

**Boundaries**

- Does not parse source or generate Markdown.

### 5.3 AST and API Parser Module

**Responsibilities**

- Parse Python source using `ast.parse`.
- Extract symbols and documentation-relevant metadata.
- Provide parser adapters for supported API schemas.
- Produce normalized structured change records.

**Boundaries**

- Must never execute repository code.
- Must avoid leaking source contents outside bounded processing functions.
- Parser additions should be implemented as adapters behind a common interface.

### 5.4 Change Model

**Responsibilities**

- Represent one normalized documentation-relevant change.
- Store old and new values, symbol identity, source location, and confidence.
- Allow deterministic signatures and type annotations to be compared independent of prose.

**Boundaries**

- Contains data only, no GitHub or formatting side effects.

### 5.5 Documentation Mapping Module

**Responsibilities**

- Convert source records to Markdown targets.
- Apply explicit mapping overrides.
- Infer mappings using repository conventions.
- Detect ambiguous mappings and missing targets.

**Boundaries**

- Does not edit files.
- Returns targets and ambiguity details to the workflow controller.

### 5.6 Markdown Formatter

**Responsibilities**

- Combine structured changes with bounded existing Markdown context.
- Generate or update only managed documentation sections.
- Use deterministic formatting where no prose transformation is needed.

**Boundaries**

- Does not run Git operations.
- Does not decide which source changes are documentation-relevant.
- Does not write files directly; it returns candidate content.

### 5.7 Validation and Diff Module

**Responsibilities**

- Normalize Markdown.
- Detect duplicate sections and unrelated edits.
- Validate managed section boundaries.
- Produce and compare candidate diffs.

**Boundaries**

- Rejects invalid output instead of applying a best-effort fallback.

### 5.8 Repository Delivery Module

**Responsibilities**

- Use Git CLI for branches and commits.
- Create or update pull requests through GitHub Actions or GitHub API integration.
- Enforce direct-update branch allowlists.
- Add source-to-documentation traceability to commit and pull request descriptions.

**Boundaries**

- Performs no source parsing or generation.
- Never merges pull requests or force-pushes.

## 6. Suggested Repository Layout

```text
src/
  pipeline.py
  git_repository.py
  parsers/
    python_ast.py
    api_schema.py
  change_model.py
  doc_mapper.py
  llm_formatter.py
  markdown_validator.py
  repository_delivery.py

config/
  documentation-sync.yml

.github/
  workflows/
    documentation-sync.yml

tests/
  fixtures/
  test_python_ast.py
  test_change_model.py
  test_doc_mapper.py
  test_markdown_validator.py
  test_pipeline.py
```

The layout is illustrative. It preserves one clear owner per responsibility and keeps GitHub Actions orchestration thin.

## 7. Configuration Model

The repository configuration should include:

- Source include and exclude patterns.
- Markdown documentation include patterns.
- Direct-update enabled or disabled.
- Allowed direct-update branches.
- Pull request label and title settings.
- Explicit source-to-documentation mapping overrides.
- Managed Markdown marker names.
- Maximum source files, Markdown context, and LLM token limits.
- Supported parser adapters.

## 8. Security Considerations

### 8.1 Least Privilege

- Configure workflow permissions with least-privilege repository scopes.
- Read source files and metadata with read access.
- Grant pull request or contents write access only when the configured workflow requires it.
- Separate pull request credentials from direct-update credentials if supported by the repository setup.

### 8.2 Secrets

- Store LLM and GitHub credentials in GitHub Actions secrets.
- Mask secret values in workflow logs.
- Reject log messages that include environment variables or provider request bodies.
- Never commit credentials or provider responses to the repository.

### 8.3 Safe Parsing

- Parse Python source using `ast.parse`; do not import or execute changed modules.
- Treat comments and docstrings as untrusted text.
- Avoid shell interpolation of file names or repository values.
- Pass arguments to Git and Python using argument arrays or equivalent safe APIs.

### 8.4 Prompt and Output Boundaries

- Send only structured changes and a bounded Markdown section to the formatter.
- Use allowlisted instructions and a constrained response format.
- Reject output that adds files outside the mapped Markdown targets.
- Validate output through schemas or explicit generated-section markers before writing.

### 8.5 Infinite-Loop Prevention

- Documentation updates must run on source-file changes or a dedicated documentation branch, not on all repository pushes.
- Exclude Markdown documentation output files from source parsing and trigger-generation loops.
- If push-triggered workflows also update documentation directly, require an `[skip ci]` convention or commit metadata to prevent the resulting commit from triggering another synchronization run.
- Use idempotency checks before committing.
- Limit the pipeline to one update pass per event.

### 8.6 Token and Context Limits

- Process files incrementally and in bounded batches.
- Send only changed symbols and a relevant Markdown section to the LLM.
- Configure maximum input and output token counts.
- Truncate or chunk long docstrings deterministically with explicit continuation markers.
- Stop or degrade to deterministic formatting rather than failing the entire run.
- Record skipped or truncated elements in the workflow summary.

### 8.7 Conflict Handling

- Never use force push.
- Never overwrite concurrent documentation changes.
- Report conflicts for manual resolution.
- For direct mode, re-fetch the branch and rebase or reject if the base differs unexpectedly.

### 8.8 Audit and Supply Chain

- Pin GitHub Actions to reviewed commit SHAs where repository policy requires it.
- Pin Python dependencies in a lock or version-pinned requirements file.
- Include source revision and changed-file traceability in pull request descriptions.
- Log parser failures and provider errors without exposing sensitive source or secrets.

## 9. Failure Behavior

| Failure | Behavior |
|---|---|
| Invalid Python syntax | Report the file as unsupported or unparsable; continue independent files. |
| Ambiguous documentation mapping | Skip content generation and include a review warning. |
| Markdown conflict | Leave the file unchanged and report manual resolution required. |
| LLM unavailable or token limit exceeded | Use deterministic formatting when safe, otherwise mark the file for manual review. |
| GitHub permissions insufficient | Fail the delivery stage with an actionable workflow error. |
| Invalid formatter output | Reject the candidate diff and leave the repository unchanged. |
| Repeated unchanged run | Produce no commit or pull request and report no update required. |

## 10. Acceptance Alignment

The architecture supports the requirements through:

- Push, pull request, and manual GitHub Actions triggers.
- AST-based detection of Python docstrings and signatures.
- Optional API and source-comment parser adapters.
- Existing Markdown README, guide, API, and module documentation updates.
- Pull request delivery and explicitly allowlisted direct updates.
- Ambiguous-mapping and conflict reporting.
- Idempotent, incremental, and auditable synchronization.
- Accuracy and performance controls for repository-scale validation.
