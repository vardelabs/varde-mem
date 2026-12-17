# memory-hygiene

Memory-hygiene tooling for a long-running agent's Claude Code auto-memory dir
(`~/.claude/projects/<slug>/memory/`). The auto-memory dir is cwd-scratch, and its
index `MEMORY.md` loads into every session, so it bloats when facts land in it that
belong in the agent's vault or in a plugin. This plugin keeps it lean from both
ends: a write-time reflex and a periodic cleanup.

## Install

```
/plugin marketplace add vardelabs/varde-mem
/plugin install memory-hygiene@varde-mem
```

## What ships

- **`skills/consolidate-memory/`**: the periodic cleanup. Merges related
  single-fact files into surface-clusters, promotes mis-routed facts to the
  agent's vault, proposes plugin-scoped facts for a human to land (report only,
  never writes to a plugin), deletes facts already covered in canon, trims every
  surviving file to a size budget (15 files, 40 KB in total, 6 KB a file), and
  rebuilds `MEMORY.md`. A deterministic scanner (`scan.py`) skip-gates the run so a healthy
  dir costs no model tokens; `snapshot.sh` takes a pre-pass snapshot so every
  change to the memory dir is revertable. Run it on a scheduled cadence or on
  demand ("consolidate my memory", "memory hygiene pass").
- **`hooks/enforce-memory-routing.py`** (PostToolUse on `Edit|Write|MultiEdit`):
  the write-time reflex. When a memory is written whose frontmatter `type:` is
  vault-bound (per the config's `trip_types`), it injects a non-blocking advisory
  so the agent re-routes it in the same turn. Fail-open, and a no-op unless a
  config opts in. The same script runs on PreToolUse `Write` as the block (see
  "Blocking" below).
- **`skills/consolidate-memory/migrate.py`**: a one-shot migration from the
  auto-memory dir into the homes a tree declares (see "Migrating" below).
- **`jobs/consolidate-memory.json`**: the dispatcher job that runs the
  cleanup on a schedule, in the `scheduled-job-definition.v1` shape (see
  "Deploy" below), with `skills/consolidate-memory/notify.py`, the helper it
  sends its report through.

## Configuration

Both components share one opt-in per-tenant config. With no config the hook
no-ops, so the pair is inert until a tenant turns it on.

- **Path:** `~/.config/memory-hygiene/memory-routing.json`.
- **Example:** [`hooks/memory-routing.config.example.json`](hooks/memory-routing.config.example.json).

```json
{
  "enabled": true,
  "trip_types": {
    "project": "a project or company fact. Fold it into your vault, then delete the scratch copy.",
    "user": "a person fact. Fold it into that person's contact file, then delete the scratch copy."
  }
}
```

`trip_types` maps a memory frontmatter `type:` to the routing advice to inject.
The scanner reads the same `trip_types` to decide which frontmatter types count as
mis-routed, so scanner and hook agree on what is vault-bound. `memory_path_regex`
optionally overrides the default auto-memory-path matcher. `$AGENT_VAULT` names the
vault the advisory points at.

The config is the only gate. With no usable config the hook no-ops; there is no
separate env off-switch. To stop routing, set `enabled: false` in the config or
delete it.

### Blocking

Set `"block": true` to refuse a new auto-memory file once the tree declares
`homes` for `vardemem rule`. The hook then denies a Write that would create a
memory file, and the reason names `vardemem route <kind>`. The kind comes from
`route_kinds`, which maps a frontmatter `type:` to a rule kind. With an unmapped
type, the reason lists the kinds `route_kinds` names. An Edit, or a Write over a
memory file that exists, still passes, so consolidation can merge and trim in
place.

The hook runs `vardemem` from the session's directory: `"vardemem"` in the config
when set, else the first one on `PATH`. When it cannot confirm a declared home
(no `vardemem`, no `homes`, an error, or a 3 second timeout), the write passes and
the advisory runs as before.

```json
{
  "enabled": true,
  "block": true,
  "trip_types": {"project": "a project or company fact. Fold it into your vault."},
  "route_kinds": {"feedback": "agent-rule", "project": "fact"}
}
```

### Migrating

```bash
python3 skills/consolidate-memory/migrate.py [--apply] [<memory-dir>]
```

Without `--apply` it prints its plan. With it, each memory whose `type:` maps
through `route_kinds`, and whose body is one paragraph that fits one rule line
(280 characters), is recorded with `vardemem rule`. Every other file is listed
as `unplaced` with the reason, for the operator to place by hand: a longer body,
an unmapped type, or a home in a repo. The migration deletes and edits no memory
file, and a rerun records nothing new.

## Deploy

The plugin ships the scheduled job, so a tenant writes one entry in its
dispatcher `jobs.json` and reads no other tenant's config. The dispatcher finds
`jobs/consolidate-memory.json` in the installed plugin and fills in the values
below; the job sees the plugin's install path as `$CLAUDE_PLUGIN_ROOT`, so it
runs the scripts of the same plugin version that shipped it.

```json
"consolidate-memory": {
  "use": "memory-hygiene/consolidate-memory",
  "values": {"memory_dir": "...", "agent_vault": "...", "notify_command": "...", "operator_dm": "...", "working_dir": "..."}
}
```

The five values:

- `memory_dir`: the absolute auto-memory dir to consolidate, such as
  `/home/me/.claude/projects/-home-me/memory`. The job passes it to `scan.py
  --dir` and never derives it from the cwd, so a wrong cwd cannot point the
  pass at another dir.
- `agent_vault`: the absolute path of the agent's vault checkout. The job sees
  it as `$AGENT_VAULT`, the home for MIS-ROUTED promotions.
- `notify_command`: the tenant's notify command line, an absolute program path
  and its arguments, such as `/home/me/.local/bin/post-to-operator me`. The
  skill's `notify.py` splits it with shlex and runs it without a shell. It reads
  one message on stdin as UTF-8 text, posts it to the operator DM of this agent,
  and exits 0 only when the post landed. Point it at the operator's DM, never a
  shared channel. `notify.py` exits non-zero, naming why, when the value is
  empty or does not parse, the program is missing, or it fails.
- `operator_dm`: the chat channel id of that DM. The dispatcher logs it; the
  notify command does the posting.
- `working_dir`: where the job runs, normally the tenant home.

Config and state paths are fixed, not job values: the routing config at
`~/.config/memory-hygiene/memory-routing.json` (see "Configuration"), the scan
state at `~/.local/state/memory-consolidation-scan.json`, snapshots under
`~/.local/state/memory-snapshots/`, and the cut log under
`~/.local/state/memory-hygiene/cuts/`.

What the job does:

- **Schedule:** weekly, Sunday at 04:30 America/Los_Angeles, with a 45-minute
  timeout and the `opus` model, because classifying and trimming are judgment
  calls. `cron`, `timezone`, `model`, `timeout_seconds`, `dream`, `dream_mode`,
  `dream_every` and `agent_log` can be overridden.
- **Post mode:** `direct`, with no MCP servers. The job never posts to a chat
  itself.
- **Reporting:** the job calls the notify command at most once: on
  `NEEDS_RUN`, with the skill's step 7 report once the pass has finished, or on
  `ERROR`, with the scanner's warning naming the dir it looked for. A `SKIP` (a
  healthy dir) calls nothing, so a clean run is silent. A scheduled run never
  takes the skill's operator-requested override.
- **Vault sync:** the dispatcher pulls `agent_vault` before the run and commits
  nothing after it (`vault_paths` is empty). A MIS-ROUTED promotion is the only
  vault write: the job commits the vault files it changed and pushes, as the
  skill says. If that push fails, the fact keeps its scratch copy and the report
  says so. The step-2 snapshot covers the memory dir only, not a vault commit.
- **Job log line:** the job's whole final response is one line, so stdout
  starts with the job's `expected_stdout_start`. It prints no report and no
  `PASS: auto-memory healthy` line: the report goes only through the notify
  command, and on `SKIP` the done line takes the place of the skill's PASS
  line.
- **Failure:** a notify command that exits non-zero, or a pass that cannot
  finish, ends the run with `consolidate-memory: FAILED <reason>`. That line
  lacks the job's `expected_stdout_start` (`consolidate-memory: done`), so the
  dispatcher fails the run and reports it in the agent log.

To check a first deploy, run the job once with the dispatcher's `--run-now`,
then read the job log for the `consolidate-memory: done` line. On a healthy dir
that line reads `SKIP` and nothing is posted.

## Tests

```bash
python3 tests/smoke-consolidate-memory-job.py
python3 tests/smoke-enforce-memory-routing.py
python3 tests/smoke-migrate.py
python3 tests/smoke-scan.py
python3 tests/smoke-snapshot.py
```

The job suite checks `jobs/consolidate-memory.json` against what this README
and `SKILL.md` promise: the five values, direct posting through the notify
command, silence on `SKIP`, and the `done` and `FAILED` lines. With
`SCHEDULED_JOB_CONTRACTS` naming the dispatcher's `scheduled_job_contracts.py`,
it also validates the job against that contract and resolves a sample tenant
entry; without it, that half is reported as skipped.

The hook suite runs `enforce-memory-routing.py` against a throwaway `$HOME`: the
opt-in gate, trip-type matching (bare, quoted, hyphenated, and inline-commented
YAML values), the silent cases, the `memory_path_regex` override, the null and
undecodable config handling, filename sanitization in the advisory, Windows-path
parity, and the hot-path no-disk-write guarantee. Its blocking cases run the
real `vardemem` against a synthetic tree: a new memory is denied with the route,
an existing file, an Edit and the index pass, and a missing `vardemem` or an
empty `homes` falls back to advice.

The migration suite builds a synthetic memory dir and tree. It checks the dry
run, what `--apply` records and reports, that no memory file changes, and that a
rerun is a no-op.

The scanner suite runs `scan.py`: the bloat/healthy/missing-dir verdicts, that
misroute detection is opt-in (no routing config, or `enabled: false`, means only
bloat trips), and that an unreadable config turns misroute detection off.

The snapshot suite runs `snapshot.sh`: a normal snapshot mirrors the memory dir,
two same-second passes get distinct non-nested dirs (no reliance on `date +%N`),
pruning keeps the last 10, and the prune never follows a symlinked entry.
