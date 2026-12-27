# Driftlock Changelog

## 0.7.0-rc.1

- Add opt-in cross-project document pins, local managed-index updates with an expected revision, and scoped retrieval of authorized, host-supplied chat excerpts.
- Report upstream changes separately from local freshness. Preserve schema 2 locks and require a separate review to accept a changed pin.
- Acquire the Windows lock before touching any locked byte. Resolve Git attributes in batches. Respect binary overrides of inherited line endings.
- On Windows, report unavailable symbolic-link fixtures as skipped only for WinError 1314. Other fixture failures still fail the suite.

## 0.6.0-rc.7

- Compare full Git commit IDs in legacy prose deliveries regardless of
  hex letter case so conflicting candidates cannot be overlooked.

## 0.6.0-rc.6

- Parse complete Markdown delivery fields before considering a legacy
  prose handoff. Keep mixed, duplicate and incomplete results unverified.

## 0.6.0-rc.5

- Validate executor acknowledgements against the dispatched revision and
  attempt on both initial receipt and later handoff.

## 0.6.0-rc.4

- Count completed Hypothesis properties with passing examples. Validate
  the original statistics and count again before reusing a check.

## 0.6.0-rc.3

- Plan optional pytest, Hypothesis, mypy, mutmut and TLC checks in the
  focused view. Run them explicitly with a bounded parallelism setting,
  private checkouts, result grouping and verified per-suite reuse.
- Validate chained owner instructions and compare the dispatched revision
  and the executor receipt before accepting review evidence.

- Keep document staging and file lock acquisition outside the optional
  commit guard. Guarded POSIX writes reject a busy or replaced lock and
  recheck the target before entering the guard for the atomic rename.
- Flag unresolved dynamic loaders passed as values or exposed for import
  by another module, including callbacks and re-exports.

## 0.6.0-rc.2

- Include enclosing Python package initializers when finding consumers of
  direct and relative imports. Mark calls through dynamic import aliases
  for investigation and regression testing.

## 0.6.0-rc.1

- Compare explicit task and checkout bindings, policy layers, context,
  changed consumers and test evidence in one read-only focus view.
- Resolve registered task prefixes across governance commands. Include
  optional review-session tooling and unexpected runtime extensions in
  installation checks. Share document status results and support bounded
  POSIX resource locks.


## 0.5.0 — evidence-linked portfolio governance (2026-11-25)

- Derive typed links between intake, plans, tasks, rework, problems and reports.
- Project suggestion status from scoped, committed acceptance evidence; preserve ambiguous and unfinished work instead of silently closing it.
- Capture canonical engineering lessons with deduplicated evidence and targeted task-entry recall.
- Support explicitly approved lesson promotion and bounded deterministic checks.
- Preserve existing review and deployment gates. No additional runtime dependencies, external model calls, database or background service.
- Historical records may require explicit ownership and link reconciliation. Semantic extraction and promotion still require operator judgment.


## 0.4.3 — R3 gate-closure candidate (2026-10-08)

Independent R3 audited Skill 9f7ae14 / Company a551ac6: FAIL.
Addressed three documented HIGH: multiline failure report acceptance,
missing real rework predecessor in current context, and Git fsmonitor /
optional-index-write execution via legacy and new readers.
Also tightened doctor result state and exit-code consistency; added new
isolated regression tests. Not yet independently accepted, installed,
published, integrated or deployed.


## 0.4.2 — independent R2 focused repair candidate (2026-10-08)

R2 audited frozen Skill 531c779 / Company Control a551ac6 and returned FAIL.
This uninstalled candidate repairs the documented R2 HIGH/PARTIAL paths:
conflicting review verdicts, company alias cross-project PLAN write, incomplete
new-TASK lifecycle checks, quoted branch TASK IDs, owner-specific Git policy,
doctor schema/return codes, false read-only script references and PLAN graph
serialization. POSIX authoritative writers now use pinned directory file
descriptors; all writes remain guarded by CAS and explicit approval.
Add real temporary filesystem and concurrent negative tests. Windows and
hostile same-UID filesystem racing are not claimed fully validated.

## 0.4.1 — independent review R1 repair candidate (2026-10-08)

R1 reviewed a7671f4 (Driftlock) and e78a770 (Company Control): FAIL.
This local R1 repair addresses ten HIGH and three MEDIUM findings with
adversarial tests. Independent R2 is required before any release action.

- Exact, committed structured review acceptance tied to TASK and candidate.
- Fail-closed project identity, Git, TASK, rework and lifecycle validation.
- No arbitrary project code execution inside read-only doctor.
- Preserve Problem Register task/Gate associations.
- Read all worktrees and local branch TASK IDs before local allocation.
- Safe symlink parents and portable filesystem locks.
- Validate PLAN successor graph before authorized writing.
- Full install runtime manifest comparison and legacy identifier tolerance.
- Company Control alias fix and five newly managed Driftlock document nodes.

## 0.4.0 — integrated governance candidate (2026-10-08)

- The current AI handles interpretation; no secondary model API or model
  configuration.
- Added read-only grounded conversation triage without task switching.
- Git upstream policies now fail closed when not explicitly configured.
- Closing a problem checks a real linked review report rather than accepting
  a made-up evidence-path string; semantic truth still requires human judgment.
- Local task reservations now share a Git-common-dir ledger across worktrees.


- Existing markdown Problem Register adapter: read/candidates/capture/authorized
  transition/reconcile existing TASKs without duplicated problem storage.
- Governed PLAN validation including dependency graph cycles, supersedes,
  read-only backlink trace and approved status transitions.
- Locally serialized task prefix ID reservations; never new task authorization.
- Read-only Git branch risk inventory with local unique-commit checks.
- Explicit source-versus-installed Skill version comparison.
- Realistic Company Control integration is developed in its own worktree; the
  live worktree and installed v0.2.2 Skill remain unchanged.
- Regression suite expanded for new state and safety boundaries.

## 0.3.0 — initial local candidate (2026-10-08)

- Original five documentation freshness commands preserved.
- Added opt-in project registry and per-project active TASK pointers.
- Added project/context/task/plan/Git/doctor inspections.
- Added non-interrupting conversation intent proposal.
- Added authorized intake recording with idempotent IDs, SHA-256 compare-and-swap,
  and guarded writes into only a configured authoritative intake.
- Added local-only Git policy alongside strict remote validation.
- Added multi-project and failure-mode regression tests.
- No installed Skill replacement or GitHub publication is implied.
