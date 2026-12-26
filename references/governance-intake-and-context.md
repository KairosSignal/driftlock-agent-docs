# Driftlock Next — Conversation Intake, Context and Authority

## Core rule

An unexpected topic in the conversation is not permission to change the active task.
The host AI proposes classification, but only a real authorized tool call can make
a durable record. The Skill cannot passively observe other conversations.

Keep two separate contexts:

- Execution context: authorized project/task, branch, SHA, Review and release gates.
- Conversation context: the current question, observation, new idea or investigation.

Discussion does not change execution context. Recording does not create a TASK.

## Routing guidance for the AI

| Intent | Default response | Task switch |
|---|---|---|
| Question | Answer with relevant evidence | No |
| Observation / feedback | Explain uncertainty and optionally suggest intake | No |
| Idea | Compare against existing plans, optionally record | No |
| Research | Investigate within authorized read-only scope | No |
| Planning | Draft/update design under existing authority | No |
| Execute | Verify explicit scope and permissions | Not automatically |
| Switch | Locate the requested TASK and validate live Git | Only if explicit |

The intake proposal CLI does NOT hallucinate intent from keywords. Without an
explicit classification it returns needs_clarification. The caller AI must
distinguish user observation, AI interpretation, verified evidence and user
decision. If uncertain, ask before making durable changes.

## Existing authority takes precedence

Company Control TASK metadata owns lifecycle and permissions; Git owns current
branch and commit; runtime owns deployment facts; the current approved PLAN owns
design authority; an existing Problem Register owns unresolved feedback.
Driftlock governs freshness and consistency, not a second truth database.

The project registry maps logical project IDs to existing files. It can include
an active_task pointer per project without changing a global handoff file.
Read-only doctor does **not** execute a project's tools/handoff.py guard.
The operator must run that legacy authoritative handoff status command
separately, after verifying the script and task execution context. A new
diagnostic cannot overrule its verdict. If the guard has not been run, a
doctor report alone is not a release authorization.

## Durable idea / problem / research capture

When recording is requested, first look for duplicates and identify the existing
authoritative intake. Never convert a casual question into a work item.

Use intake propose for read-only classification. For approved persistence, use
intake record with an explicit project, mapped kind, original text, stable ID,
source and SHA-256 expected file version, plus approve.

The record is quoted as captured_unverified. Same ID and content replay safely;
same ID with different content conflicts. A concurrent file change fails rather
than overwriting other input. An unconfigured kind refuses the write. The command
returns a real path and resulting hash or returns an error.

The managed document will become stale until its semantic change is reviewed.
Never run verify simply to make warnings disappear.

## Git policy

local_only: no remote upstream needed; branch, clean state and candidate still
checked.

remote_tracked: upstream required and divergence examined.

remote_publish_required: remote publication required by the project's release gate.

Missing explicit policy on legacy handoffs does not excuse missing upstream;
doctor reports that the old handoff check was **not executed**. Run it
separately when a project relies on that authority.

The CLI never pushes, merges, deploys, changes active pointers, starts paid calls
or deletes branches.

## Named task comparison in 0.6

The trusted launcher supplies one UTF-8 JSON object on stdin (up to 1 MiB).
Use the project ID, full task ID including rework, task path relative to the
registered root, SHA-256 of the work order, positive generation, phase and
permitted actions. The first repository is the primary TASK checkout. Use
canonical absolute paths and full object IDs. A development example follows.

```json
{
  "project": "lab7", "task": "LAB7-TASK-00001", "task_path": "tasks/new.md",
  "order": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
  "generation": 1, "phase": "develop", "actions": ["develop", "test"],
  "repositories": [{
    "path": "/work/app", "common_dir": "/work/main/.git", "branch": "dev",
    "base_commit": "1111111111111111111111111111111111111111",
    "candidate_commit": null, "risk": 2,
    "contracts": {"ownership": ["writer.py", "reader.py", "tests/test_reader.py"]}
  }],
  "settings": {"global": {}, "project": {"review":"required"}, "task": {}},
  "limits": {"parallel": 1}, "deny": ["deploy"]
}
```

The host authenticates the order, compares every matrix row, checks the
independent project guard, and rechecks the live boundary before acting.
Treat a missing focus view as unsupported. Global diagnosis retains its own
exit code. Resolve errors affecting the current task, predecessors, resources
and required rules. Preserve unrelated findings for their owners. Use an optional `requires`
map from action to prerequisite IDs when a dependency also gates an earlier
action. Inspect `dependency_chains` before resolving any affected action.
The optional `grants` list compares single-use decisions with the current
order and candidate. It never consumes a decision or records a review.
The initial reading count excludes later status checks. Inspect active
status children and expand all unresolved gates even over the display limit.

The impact graph combines both sides of the diff, local changes, static Python
imports and caller hints with declared contract groups. Inspect dynamic and
cross-language boundaries explicitly. The graph is incomplete by design.
Pass project-selected file lists as optional repository `required` and
`scope` inputs. Read all mandatory rules even when the suggested budget is
exceeded. Advisory similarity never establishes equivalence.

For optional `suites`, each entry contains current `inputs`, an authenticated
`result` and a checkout-relative `original`. Use the input keys in
`driftlock_next.impact.INPUTS` with explicit values for inapplicable fields.
Include a digest of all transitive inputs. Missing scope evidence, skips,
incomplete results and uncertain dependencies require verification. Live
permissions, observations and reviews always need separate checks.

For writers, the optional POSIX resources helper expects a common, protected
local directory and canonical resource components. Keep the transaction
marker across process death. Never infer success or ownership from a lock
file left on disk.
