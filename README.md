# Driftlock

**Keep AI coding agents aligned with the right project, task, documentation and evidence.**

[![Tests](https://github.com/KairosSignal/driftlock-agent-docs/actions/workflows/test.yml/badge.svg)](https://github.com/KairosSignal/driftlock-agent-docs/actions/workflows/test.yml)

Driftlock is an open-source agent skill and dependency-free Python CLI for
documentation freshness, context engineering and evidence-based engineering
governance. It works with Codex, Claude Code, other shell-capable agents,
humans and CI, using the Markdown and Git records you already maintain.

**Current development release: 0.7.0-rc.1 (pre-release).**
See the [changelog](CHANGELOG.md) and [releases](https://github.com/KairosSignal/driftlock-agent-docs/releases).

## Why Driftlock?

Long-running AI-assisted projects accumulate outdated instructions, overlapping
plans, stale handoffs and large archives. Multiple agents may read different
versions of the same document, repeat finished work or act on the wrong task.

Driftlock makes document freshness and declared relationships deterministic,
keeps the default context small, and checks task and evidence consistency
without replacing your existing project tracker, review process or authority.

## What it does

| Capability | How Driftlock helps |
| --- | --- |
| Documentation freshness | SHA-256 checks on managed Markdown and watched code paths; Git-aware verification and dependency propagation. |
| Context engineering | One L0 entry, progressive L1/L2 routing, startup budgets and archive isolation. |
| Task and project governance | Named task identity, rework lineage, checkout and candidate binding, explicit Git policy and review evidence. |
| Flexible workflow checks | Compare global, project and task settings, declared prerequisites and permitted actions through a focused diagnostic. |
| Change impact and testing | Inspect changed consumers, declared contracts and static Python import relationships; plan optional deterministic test suites. |
| Problem and idea intake | Keep unresolved feedback, research, ideas and plans separate from authorized implementation. |
| Portfolio and engineering memory | Derive project/backlog views, dependency graphs, evidence-linked lessons, targeted recall and approved rule promotion. |
| Automation | Structured JSON for agents and CI; core commands use only Python's standard library. |

## See it in 14 seconds

![Driftlock animated terminal demo](assets/driftlock-demo.svg)

This demo shows the original documentation-freshness workflow: a code change
makes the affected authentication contract `STALE` and propagates
`REVIEW_REQUIRED` to its declared summaries. The unrelated billing contract
stays `CURRENT`.

## Local collaboration in 0.7.0-rc.1

- [Contract pins](references/contracts.md) compare named files between explicitly registered repositories. A new protocol version or changed copy prompts the consumer to review the dependency.
- [Index editing](references/doc-edit.md) compares the original file hash before replacing an index. Concurrent writers using this workflow must merge conflicting changes.
- [Authorized recall](references/recall.md) searches bounded extracts supplied by the host for one approved Codex project. No history service, model call or transcript store is needed.

For small changes, use a short work note with the goal, change, evidence and remaining limitations when the project allows it. Keep the existing owner and ticket if one already exists.

## Highlights from 0.6.0-rc.7

- Named-task focus diagnostics compare a trusted launch request with the
  project, checkout, settings, changed consumers and evidence; the whole-project
  diagnosis stays separate.
- Optional deterministic check planning and Linux execution support pytest,
  Hypothesis, mypy, mutmut and TLC with bounded parallelism and evidence reuse
  when the declared inputs and results match.
- Stronger task-order, executor-receipt and review-handoff consistency checks,
  including comparison of full commit IDs in legacy handoffs.
- Explicit resource coordination and improved Python dependency analysis.
- Retains the documentation, intake, portfolio and lesson workflows from
  previous versions.

See [governance, focus diagnostics and checks](references/governance-intake-and-context.md)
and [portfolio governance](references/portfolio-governance-preview.md).

### Scope and limitations

Driftlock is a governance toolkit, not an autonomous deployment controller or
a token billing service. It does not infer permission from passing diagnostics,
prove the truth or independence of a review, or guarantee that separate
concurrent tasks are isolated. Optional check runners need an authorized,
trusted environment and separately installed test tools. Static impact analysis
is incomplete for dynamic imports and cross-language boundaries. Native Windows
write-security and end-to-end multi-task execution isolation require separate
validation. The core adds no database, daemon or model API dependency.

The pre-release is available for evaluation; the host's existing task approval,
execution and release procedures remain authoritative.

## Documentation

- [Agent skill and operating guidance](SKILL.md)
- [Documentation architecture](references/four-layer-architecture.md) and [index schema](references/index-schema-v2.md)
- [Project identity and planning](references/governance-planning-and-identity.md)
- [Task lifecycle and status](references/task-lifecycle-and-status.md) and [problem intake](references/problem-register-and-feedback.md)
- [Portfolio governance and evidence-linked lessons](references/portfolio-governance-preview.md)
- [Migration playbook](references/migration-playbook.md)
- [Changelog and historical releases](CHANGELOG.md)

## Agent Compatibility

Driftlock is not tied to one model or coding agent:

- Any agent with shell access can run the Python CLI.
- Agents that support `SKILL.md` packages can load the repository as a skill.
- Agents without a skill system can use `SKILL.md` as project instructions and
  call `scripts/driftlock.py` directly.
- Humans and CI can use the same CLI without an agent.

`agents/openai.yaml` provides optional OpenAI/Codex interface metadata. The core
skill and CLI do not import or depend on OpenAI libraries.

## Install

Clone the repository into the skill or instruction directory used by your
agent:

```bash
git clone https://github.com/KairosSignal/driftlock-agent-docs.git
```

Then either register the cloned directory as the `driftlock` skill or run the
CLI from it. Consult your agent's documentation for its skill discovery
directory.

### Codex

Ask Codex to install the public skill:

```text
Install the Driftlock skill from https://github.com/KairosSignal/driftlock-agent-docs
```

Or clone it into the Codex skills directory:

```bash
git clone https://github.com/KairosSignal/driftlock-agent-docs.git \
  ~/.codex/skills/driftlock
```

Restart Codex after installation so the skill is discovered.

## Use With An Agent

For any agent, ask it to read `SKILL.md` and use the bundled CLI:

```text
Read the Driftlock SKILL.md, audit this repository's documentation, and report
the minimum updates needed. Do not read archives unless required.
```

### Codex

Invoke the skill explicitly:

```text
Use $driftlock to audit this repository's documentation and report the minimum
updates needed. Do not read archives unless required.
```

The skill also triggers for documentation audits, reorganization, freshness
validation, archive isolation, project-map creation, and task/report sprawl.

## CLI

Requirements:

- Python 3.9 or newer
- Git 2.25 or newer for commit-aware verification
- Linux, macOS, or Windows

Git is optional only in explicit hash-only mode. Without Git, `verify` requires
`--allow-hash-only` and reports reduced assurance.

Run the CLI directly from the skill directory:

```bash
python3 scripts/driftlock.py discover /path/to/project
python3 scripts/driftlock.py check /path/to/project
python3 scripts/driftlock.py impact /path/to/project --since HEAD~1
python3 scripts/driftlock.py verify /path/to/project \
  --doc project-entry --status-effect initial
python3 scripts/driftlock.py archive-plan /path/to/project
```

Add `--format json` for automation.

`discover`, `check`, `impact`, and `archive-plan` are read-only. In the core
freshness workflow, `verify` writes only `.driftlock.lock.json` atomically.
Governance commands include additional explicitly approved writes; consult the
corresponding reference before using them. The default doctor is read-only.

Explore the governance command groups with `--help`:

```bash
python3 scripts/driftlock.py doctor --help
python3 scripts/driftlock.py portfolio --help
python3 scripts/driftlock.py task --help
python3 scripts/driftlock.py context --help
```

CLI JSON reports and generated lock files include `tool_version`. The current
development release is `0.7.0-rc.1`.

## File Format

The core documentation index and lock format retain schema version 2:

- `.driftlock.lock.json` stores verified document state.
- `driftlock-index` is the Markdown metadata fence.
- `scripts/driftlock.py` is the main CLI entry point.

The target repository is always selected at runtime with `project_root`; none of these identifiers are a target-project name.

## Runnable Demo

Run the bundled example from any checkout:

```bash
python3 examples/run_demo.py
```

The demo creates a temporary Git repository, verifies four documents to
`CURRENT`, changes authentication code, and checks that only the authentication
contract and its summary chain enter the update queue. It also demonstrates the
CI contract: exit code `1` is ordinary stale state, while only `2` and `3`
block.

## Minimal Index

Every managed Markdown file contains one fenced `driftlock-index` block with
strict JSON. A minimal L0 entry looks like this:

````markdown
```driftlock-index
{
  "schema_version": 2,
  "id": "project-entry",
  "authority_key": "project.entry",
  "level": 0,
  "role": "project_entry",
  "lifecycle_status": "active",
  "startup": [
    "docs/current/status.md",
    "docs/current/task-board.md"
  ],
  "startup_budget": {
    "max_files": 5,
    "max_characters": 12000
  },
  "archive_roots": [
    "docs/archive"
  ]
}
```
````

Use `discover` first when a repository has no valid L0 entry. It reports
candidates without inventing authority or moving files.

## Recommended Workflow

1. Run `discover` to understand the existing documentation.
2. Establish one L0 entry and narrow L1 branches.
3. Identify the authoritative task system and, when needed, the authoritative
   unresolved-problem/feedback intake. Do not make the task board serve both roles.
4. Add indexes and explicit dependency edges.
5. Review each document and run `verify`.
6. Commit `.driftlock.lock.json` with the reviewed documents.
7. Run `check` in agent workflows or CI.

Driftlock never automatically rewrites semantic content, assigns authority,
moves documents, or deletes archives. Those remain explicit human or agent
decisions. For governed tasks, use the configured project's task and review
procedures alongside the read-only diagnostics.

## Exit Codes

| Code | Meaning |
|---:|---|
| `0` | Current and structurally valid |
| `1` | Ordinary stale, review-required, or unverified state |
| `2` | Structural error or refused verification |
| `3` | Argument, Git, permission, JSON, or filesystem failure |

For the core documentation diagnostic, CI wrappers can treat `0` and `1` as
non-blocking and block on `2` or `3`. Governance commands have their own
contracts; a global doctor exit code is not a focused-task verdict.

## Test

```bash
python3 -m unittest discover -s tests -p 'test_*.py'
```

## License

[MIT](LICENSE).
