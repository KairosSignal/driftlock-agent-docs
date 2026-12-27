# Editing a shared Markdown index

Use `doc snapshot` to read one existing index with its raw-byte SHA-256. Start the proposed file from the returned `text`, preserve unrelated entries, and review the full replacement before using `--approve`. Run commands from the trusted skill directory. This example uses a POSIX shell.

```sh
python3 scripts/driftlock.py doc snapshot "$ROOT" --path docs/INDEX.md --format json
python3 scripts/driftlock.py doc apply "$ROOT" --path docs/INDEX.md --expected-sha "$SHA" --approve --format json < reviewed.md
```

The replacement is the full UTF-8 document on standard input. On Windows, feed bytes via Python's `subprocess.run([...], input=Path("reviewed.md").read_bytes())` to avoid PowerShell pipeline recoding. A change to line endings changes the digest. Preserve the existing BOM convention.

On `VERSION_CONFLICT`, snapshot again, merge both authors' edits and review again. Never retry old content with only a new digest. A successful apply returns `changed`, `sha256`, `bytes`, and `path`. For a read-only comparison, supply `--expected-sha` on `doc snapshot`. Snapshots include the complete file, so keep the output local.

## Scope

- Supply a trusted project root and a relative slash-separated path. Files must be regular, single-link UTF-8 Markdown up to 4 MiB. Allowed names are `INDEX.md`, `*_index.md`, `*-index.md`, `*索引.md` and `PROJECT_MAP.md`. A `README.md` edit requires an existing active L0 project entry. `AGENTS.md` supports read-only snapshots. No file creation, instruction edits or lock verification.
- Editing preserves an existing parsed DriftLock index block and existing inline link destinations. New inline links must target existing files or directories within the project, fragments, or HTTP(S) URLs. No network access or anchor checking. These checks cover inline links recognized by DriftLock. Review images, reference links, rendered structure and meaning independently.
- Only cooperative writers on the same local filesystem share the persistent sibling `.<name>.driftlock-write.lock`. Leave the lock file in place and exclude it from version control. A temporary sibling and atomic rename protect readers from partial content. External editors, detached clones and changes to a different file do not share the transaction. Use a trusted directory with appropriate filesystem permissions. Windows lacks POSIX directory pinning.
- For governed documents, run `check` after editing. Follow normal review and verification rules separately.
