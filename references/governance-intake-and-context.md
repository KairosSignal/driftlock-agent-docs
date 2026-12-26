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

## Deterministic checks

Use a trusted Python environment on Linux with Git and util-linux prlimit.
Run `python3 -I scripts/run_checks.py ROOT CONFIG` to preview the selection.
Supply `--evidence PRIVATE_DIR` to execute against a clean committed root.
Keep evidence in a controller-owned directory outside all worktrees.
Exit codes are 0 for satisfied required checks, 1 for unmet required
checks and 2 for invalid inputs. A plan with no applicable tools has no
test coverage. The caller must inspect the selection and remaining gates.

Example configuration for this repository, using the selected environment's
PATH. The environment ID must identify the actual interpreter, packages,
fixture versions and runner image. Change it whenever any of them changes.

```json
{
  "project": "example", "task": "LAB-TASK-00001", "risk": 3,
  "environment": "lab-linux-py312-lock-42",
  "layers": {
    "global": {"parallel": 2, "timeout": 120, "max_mb": 2048, "cpu": 90, "file_mb": 16},
    "project": {"tools": {
      "pytest": {"mode": "required", "args": ["tests/test_order_versions.py"]},
      "hypothesis": {"mode": "required", "min_risk": 2, "args": ["tests/properties.py"]},
      "mypy": {"mode": "advisory", "args": ["--follow-imports=silent", "driftlock_next/orders.py"]},
      "mutmut": {"mode": "off", "after": ["pytest"], "workers": 1},
      "tlc": {"mode": "off", "jar": "/opt/tools/tla2tools.jar", "max_mb": 8192,
              "args": ["-config", "tests/model/Coordination.cfg", "tests/model/Coordination.tla"]}
    }},
    "task": {"tools": {"hypothesis": {"intensity": 70}}}
  }
}
```

Only configure tools for the project stack. Later layers override the same
key. Global numeric defaults apply to all tools unless explicitly overridden.
Tool options include `min_risk` and `max_risk` inclusive from 0 to 4,
`executable`, `args`, `after` (successful prerequisites), `resources` (exclusive
names), and an optional project-defined common failure `cause`. A missing
required tool fails the run. Advisory failures remain visible. Off tools
do not run. Set the repository's `checks` field in a focus request to the
same layers object to see the risk selection alongside impact and evidence.

Each tool gets an independent Git clone, HOME, temporary directory, and
`DRIFTLOCK_ISOLATED_ROOT`. The runner clears inherited service credentials
and database URLs. Use disposable database fixtures owned by that
directory and a separate network namespace. The CLI executes trusted
project code and config. A clone alone cannot contain hostile code or
protect a database reachable from the host. Use an external sandbox,
including a process group or cgroup limit for tools with descendants.
The timeout applies to the command, CPU seconds, address space and output
file limits apply per process. Use a common trusted `locks` directory across
runs sharing named resources. A busy external resource blocks its check.

Hypothesis runs through pytest with the selected `profile` and reports
statistics. Each counted property needs a named statistics section,
passing examples, zero failures and a stop reason. In mixed runs the
Hypothesis result counts only these properties. Missing or unrecognized
statistics make the result incomplete. Reuse verifies the original log
and requires the recorded count to match.

Project tests can read `DRIFTLOCK_INTENSITY`. Mutmut uses the
project's configuration and optional mutant filters in args. For this
repository use `["driftlock_next.orders.x_accepts__mutmut_*"]` and set
`config` to the following setup.cfg content in the disposable clone.

```ini
[mutmut]
source_paths=driftlock_next/
only_mutate=driftlock_next/orders.py
pytest_add_cli_args_test_selection=tests/test_order_versions.py
```

The focused mutation score concerns the selected function. TLC checks a
finite model with two jobs, one reviewer, two revisions and two starts per
job. It checks exclusive review, version agreement and monotone usage.
It makes no claim about transport, operating system behavior or liveness.
Exercise those separately with the controller. Review surviving mutations
and inconclusive results using the raw tool log.

Logs and manifests are per check. Keep the evidence root private and
authenticate it when transferring results. A run always checks the exact
commit by default. To allow cross-commit reuse set a tool's `inputs` to a
complete, independently reviewed list of tracked files including tests,
rules and dependencies. Missing, skipped, damaged, stale or uncertain
evidence cannot pass by reuse. The runner also checks the dependency graph
against the original evidence commit and covers shared runner settings.
Use explicit `fixtures`, `database` and `target` IDs when these vary. Keep
the full-tree default for unknown inputs. Only test and build evidence
can be reused this way.

## Owner instructions during execution

The current controller authenticates the owner and keeps the original
order immutable. Use `orders.append` under its control lock with the expected
head digest and a UTC timestamp. Verify the chain with `orders.verify`.
An instruction retains the job identity, budget, restrictions and reviewer.
Default delivery occurs at a safe boundary. Immediate delivery first
requires proof that the interrupted attempt has stopped. Keep its files
and receipts. A submitted instruction becomes pending on dispatch,
received on explicit acknowledgement and incorporated or rejected on the
executor's response. Match the revision, invocation and thread. A different
revision invalidates the old review, even when the candidate SHA is
unchanged. The controller remains responsible for the authority check,
transport and durable records. Hash comparison alone cannot authenticate
the actor.

At receipt and handoff, use `orders.executor_receipt(digest, token, text)`
with the current revision digest, the token from its protected dispatch
record and the corroborated native response. The first line must be
`INCORPORATED <token>` or `REJECTED <token>`. The token combines the
digest and a fresh 32-character lowercase hexadecimal attempt identifier
with a period. Missing or conflicting markers leave the receipt unverified.
A retry of the same revision has a different attempt identifier.

When an existing executor returns Markdown, use `orders.delivery_fields`
with the required field names after verifying the native response and any
dispatch marker. Compare every returned value with the frozen candidate
and required stage and state. Use one complete list of `key: value` lines
or one pipe table with a row per field or a single result under named
columns. Keep JSON verification separate. Mixed, duplicate or incomplete
fields raise `ValueError` and must stay unverified. Only `None` permits
the existing prose check. Detection is conservative, so use a complete
structured result when mentioning reserved field names.

For a legacy prose response, compare `orders.prose_commits(text)` with
the singleton set containing the frozen lowercase Git SHA-1. Each full
40-digit hexadecimal ID counts regardless of letter case. Repeating the
same ID in another case still identifies one commit. Missing or conflicting
IDs leave the handoff unverified. Keep the original response intact for
audit and use the exact field checks for structured deliveries.
