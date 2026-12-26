# Optional review-session pointer

Independent reviews can reuse a **persistent reviewer Codex conversation**. The task's authoritative Markdown frontmatter may carry two optional fields:

```yaml
review_session_provider: codex
review_session_id: 12345678-1234-4123-8123-123456789abc
```

Neither field controls PASS/FAIL, reviewer identity, model choice, production permissions, task ownership, or releases. A conversation/session ID is a **reference**, not an acceptance attestation or evidence of independent review. Never confuse ChatGPT web conversation IDs with Codex CLI session IDs. A reviewer must independently verify that `codex exec resume <ID>` actually resumes the intended context; if it cannot, open a new reviewer session and update the pointer.

The pointer is **mutable**. A human or coordinator can replace it without altering other task contents, or remove it. Every modification requires `--approve` and a SHA-256 compare-and-swap so changes to the task are not silently overwritten. Git history is the record of previous IDs; no stale duplicate field is maintained.

```bash
python3 scripts/review_session.py show PROJECT_ROOT --task tasks/TASK-185.md
python3 scripts/review_session.py set PROJECT_ROOT --task tasks/TASK-185.md \
  --provider codex --session-id YOUR_PERSISTENT_SESSION_UUID \
  --expected-sha256 SHA256_FROM_SHOW --approve
python3 scripts/review_session.py clear PROJECT_ROOT --task tasks/TASK-185.md \
  --expected-sha256 SHA256_FROM_SHOW --approve
```

The CLI does not start AI requests, contact ChatGPT, resume sessions, deploy, amend Git commits, push to GitHub, or change any other file. Do not paste bearer tokens, signed URLs, API keys, or query strings as the session ID. The exact session reference should come from the *actual persistent session created by the reviewer*, not a guessed ID.

This extension is intentionally independent of the original Driftlock read-only commands, and should be invoked only for explicit session pointer maintenance.
