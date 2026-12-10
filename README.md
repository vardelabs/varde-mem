# varde-mem

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python 3](https://img.shields.io/badge/python-3-blue.svg)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen.svg)

> Persistent memory for a long-running agent, at a fixed reading cost. One file of Python 3, standard library only, no dependencies.

An agent that runs for months piles up more history than it can afford to re-read at the start of every session. VardeMem keeps a **decayed index** over a directory of per-day journal files: recent days stay verbatim, and the older a stretch gets, the fewer lines it keeps, folding a week, then a month, then a quarter into a single line. One read covers all of history within a fixed line budget, however long the history grows; you keep it that cheap by writing a rollup or two per session.

The index is **derived**. Every line comes from a journal file, the journals are never edited, and the index rebuilds from the journal directory alone. A wrong line is a re-summarize, never a lost memory.

## What a read looks like

One bounded pass over a 200-day journal, shown here at a small budget so the whole shape fits on a screen (the default budget is 120 lines):

```
Journal spine: 200 days, 2026-02-13 to 2026-08-31.

2026-02-13..2026-04-17 | Stood up the pipeline and the first ingest path.
2026-04-18..2026-06-20 | Shipped v1; migrated the store off the legacy adapter.
2026-06-21..2026-07-22 | Hardened the config layer; cut v1's ingest path.
2026-07-23..2026-08-07 | Reworked the index arithmetic; tightened the tests.
2026-08-08..2026-08-15 | Traced and fixed the flaky fixture.
2026-08-16..2026-08-23 | Public-ready scaffold; CI now guards the journal.
2026-08-24..2026-08-25 | Trimmed the guard comments to the load-bearing why.
2026-08-26..2026-08-27 | Cut the legacy adapter; stabilised CI.
2026-08-28 | Reviewed the parser change; merged after one round.
2026-08-29 | Flaky test traced to a shared fixture; isolated it.
2026-08-30 | Recast the README for a public reader.
2026-08-31 | Shipped the release; two follow-ups filed.

12 lines, budget 12.
```

The read prints oldest first. Recent days print in full at the bottom; each older stretch folds into a wider block, up to the 64-day blocks at the top. The whole read stays within the line budget however long the history grows. Raise the budget with `read --budget N` for more lines and finer detail.

## Install

You need Python 3. Nothing to build.

In Claude Code, install the `journal` plugin (see [its README](plugins/journal/README.md)). It carries the tool in its `bin/`, so `vardemem` is on the `PATH` of every Bash command the session runs, and its session-start hook runs that same copy.

Anywhere else, clone the repo and link the one file onto your `PATH`:

```bash
ln -s /path/to/varde-mem/plugins/journal/bin/vardemem ~/.local/bin/vardemem
```

Now run `vardemem read`, or invoke the file directly with `python3 vardemem.py read`. The root `vardemem.py` is a link to the same file.

## The loop

Read at the start of a session, write at the end.

```bash
vardemem read                                    # the bounded view above
vardemem put 2026-08-31 "Shipped the release."   # record one day
vardemem due                                     # the next rollup the read needs, if any
vardemem roll 2026-08-16..2026-08-23 "Public-ready scaffold; CI now guards the journal."
```

VardeMem prints the text to compress and takes one line back; it does not summarize for you. The read stays cheap only while those rollups get written: skip the write and the index slowly decays toward one line per day.

## Commands

| Command | Does |
| --- | --- |
| `read [--budget N \| --preload]` | The bounded read. Run it at session start. `--preload` reads at the session preload's budget. |
| `missing` | Days with a journal file and no index line. |
| `draft <date>` | That day's headers and body, to compress from. Writes nothing. |
| `put <date> "..."` | Record, or rewrite, one day line. |
| `put <date> "..." --rebuild` | Insert a day the tree has outgrown, or rewrite one a rollup already summarizes; drops the rollups it invalidates. |
| `due [--all]` | Rollups the reads need, smallest first. |
| `roll <a>..<b> "..."` | Record one rollup. |
| `grep <regex>` | Search day lines and rollups. |
| `forget <a>..<b>` | Drop a bad rollup and everything built on it. |
| `forget --orphaned` | Drop every rollup the day set outgrew, plus any rollup line the parser rejected outright. |
| `owed [--since <iso\|@epoch>] [--surface <slug>] [--journal-surface <slug>] [--repo <path>]... [--threshold N] [--uncommitted]` | Whether work since the last Journal write has earned a Journal line. Prints JSON and always exits 0. See below. |
| `selftest` | Property checks for the arithmetic and the config layer. Needs no journal. |

With no `--budget`, `due`, `roll`, and `put` queue the rollups that both the default read and the session preload (`read --preload`) need. `--budget N` applies to all four alike, so a non-default budget keeps the queue and the read agreeing on which rollups the read needs.

### `owed`

The one definition of "this session owes the Journal a line", for every reminder that asks: a local session's prompt hook (the `journal` plugin's `remind-journal-owed`) and a scheduled agent's periodic tick. It makes no network call and no model call, and it keeps no state: each caller keeps its own cooldown and passes it back as `--since`.

```json
{"owed": true, "commits": 6, "last_journal": "2026-10-09T17:02:11+00:00", "reason": "6 commits since the last Journal write (threshold 5)"}
```

- **Last Journal write:** the committer time of the newest commit touching the journal directory. File mtimes never count, since a pull or a checkout resets them. `--journal-surface <slug>` counts only Journal commits whose `Writer-Surface:` trailer matches; `--uncommitted` also treats a dirty journal as written now, for a local session whose own edit is not committed yet.
- **Cutoff:** the later of the last Journal write and `--since`.
- **Work:** non-merge commits on each `--repo` HEAD after the cutoff (default: the journal's repo), counted once per sha. A commit touching only the journal is not work. `--surface <slug>` counts only commits with that trailer; every agent surface commits as one author, so an author filter cannot separate sessions. On a feature branch, commits reachable from `origin/HEAD` (or `origin/main`) are excluded, so a worktree does not count the default branch's history. A squash-merged branch's own commits stay unreachable from the default branch, so they still count if they are newer than the cutoff.
- **Owed:** work commits reach `--threshold` (default 5).
- **Errors:** `owed` is `false` and an `error` key says why. A reminder that breaks goes quiet.

## Claude Code Plugins

`plugins/` holds two optional Claude Code plugins for an agent that keeps its history in VardeMem. Both are opt-in per user, fail open, and resolve the journal the same way `vardemem` does.

- **`journal`**: hooks that keep the journal non-empty and well-formed. They block a session end once when the session did real work and wrote no journal line, deny an untagged entry, load the bounded read at session start, and add a reminder when `vardemem owed` reports a line is due. See [`plugins/journal/README.md`](plugins/journal/README.md).
- **`memory-hygiene`**: a skill and a hook that keep Claude Code's auto-memory directory small. See [`plugins/memory-hygiene/README.md`](plugins/memory-hygiene/README.md).

Install either plugin from this repo's marketplace:

```
/plugin marketplace add vardelabs/varde-mem
/plugin install journal@varde-mem
/plugin install memory-hygiene@varde-mem
```

To try one from a checkout instead, start Claude Code with `claude --plugin-dir plugins/journal`.

## Configuration

A managed tree carries a `.vardemem.json` at its root. That file is both the config and the marker: the directory holding it is the root.

```json
{ "journal": "history" }
```

| Key | Required | Meaning |
| --- | --- | --- |
| `journal` | yes | Directory of `journal-<YYYY-MM-DD>.md` day files, resolved against the root. |
| `archive` | no | A second day-file directory (`<YYYY-MM-DD>.md`) from before a cutover, resolved against the journal directory. |
| `spine` | no | The index file, resolved against the journal directory. Defaults to `SPINE.md`, so the index sits beside the day files. |
| `pruned_before` | no | A `YYYY-MM-DD` date. The journal files before it were removed on purpose, so `missing` does not list their spine lines as having no journal behind them. |
| `homes` | no | Where rules and facts go, by kind. See [Rules and facts](#rules-and-facts). |

Each path stays under its own base: no absolute paths, no `..`. To keep a journal elsewhere, symlink the directory in.

**Finding the root.** VardeMem walks up from the current directory for a `.vardemem.json`, but only trusts directories on a list you control, so opening an unrelated repo can never auto-read whatever config it happens to carry:

```
~/.config/vardemem/trust.json
```
```json
["/path/to/your/first-tree", "/path/to/your/second-tree"]
```

If the walk finds nothing trusted, VardeMem falls back to `$AGENT_VAULT` when it is set; otherwise it reports that there is no journal. The trust decision lives in your environment, which is operator input. `$AGENT_VAULT` names a root directly, and an absolute `$VARDEMEM_TRUST_FILE` overrides where the trusted-roots list is read from (a relative value is ignored); its default, `~/.config/vardemem/trust.json`, is taken from your passwd entry rather than `$HOME`, so a reset `$HOME` cannot move it. A repo you merely open sets none of these, so it cannot redirect the tool at itself; a repo whose shell hooks you have allowed to set your environment already can, like any program you let configure your shell.

## Exit codes

| Code | Means |
| --- | --- |
| `0` | The command did what it says. |
| `1` | A failure, named on stderr (except `selftest`, which prints its own report to stdout). |
| `3` | No journal to read: no configured journal resolved. Either nothing trusted answered and `$AGENT_VAULT` is unset, or the tree that answered sets no `journal` key or points at a journal directory that is not there. Distinct from `1` so a session-start caller can stay quiet where there was never a journal, and loud everywhere else. |
| `130` | Interrupted (Ctrl-C). |

## How it stays bounded

VardeMem tiles history with aligned power-of-two blocks whose detail thins with age: the newest days are single lines, and each older region folds into a block twice as wide. A fixed line budget therefore covers unbounded history. When a block's summary has not been written yet, the read shows that stretch in finer lines and, past the budget, withholds the oldest and names the range it dropped, so it degrades rather than fails.

**Keep the write bounded.** Normal accrual owes little, usually nothing and at most a handful as the history grows, so a few rollups per session keep the read current. The one event that owes a lot at once is backfilling a day older than the whole history: it shifts every block boundary and invalidates the tree (73 rollups on a 400-day history, measured). Clear a few and let the rest re-accrue; the read stays usable meanwhile, just less compressed.

**Concurrency.** On a POSIX host, two writers serialize under a file lock (where `fcntl` is unavailable, such as Windows, there is none). A real conflict needs two diverged checkouts recording the same day, and date-keying localizes it to one line or one file: a clashing index line is derived, so keep either side or re-summarize; a journal day file is real append-only history, so keep both.

## Rules and facts

The journal records what happened. A durable rule or fact ("always do X", "this tool breaks when Y") goes to the one place that owns it, chosen by its kind before it is written. The config declares those places as homes:

```json
{
  "journal": "Journal",
  "homes": {
    "agent-rules": {"kinds": ["agent-rule"], "file": "Rules/agent-rules.md"},
    "repo-x": {"kinds": ["repo-process"], "repo": "example-org/repo-x", "file": "CONTRIBUTING.md"}
  }
}
```

- A home with only `file` is in this tree. `vardemem rule <kind> "<text>"` adds one entry line there, and a restatement of an existing entry adds nothing.
- A home with `repo` is in another repository. VardeMem never writes it: the command names the repo and file, exits 4, and the rule goes in through a change to that repo.
- The `repo-process` kind (how one repo is changed, merged or released) may only name a repo home, so such a rule can never land in this tree.
- `vardemem route <kind>` prints the one home for a kind. A kind with no home, or with more than one and no `--home`, is refused with the choices listed.
- `vardemem rules` reads back the entries in this tree's homes, within the line budget.

## Files

| Path | Purpose |
| --- | --- |
| `plugins/journal/bin/vardemem` | The tool. Implementation plus `selftest`. `vardemem.py` at the root links to it. |
| `plugins/` | The optional Claude Code plugins, each with its own README and smoke tests. |
| `CONTRIBUTING.md` | Pre-PR checklist and the boundaries a change keeps. |
| `SECURITY.md` | How to report a vulnerability. |

CI runs two checks. `selftest` runs the property checks and the plugin smoke suites on pull requests; `no-journal-content` keeps real history out of the repo. The job definitions live outside this repo.

## Contributing

This repository ships no real journal content, test fixtures included; fixtures are synthetic by construction. See [CONTRIBUTING.md](CONTRIBUTING.md) for the pre-PR checklist and the [code of conduct](CODE_OF_CONDUCT.md).

## Status

Pre-1.0. VardeMem is in daily use as the memory of long-running agents, but commands and `.vardemem.json` keys can still change, and the plugins change faster than the tool. Open work is tracked in [issues](https://github.com/vardelabs/varde-mem/issues).

## Security

Report a vulnerability privately. See [`SECURITY.md`](SECURITY.md).

## Credit

The decay idea is [OptMem](https://github.com/VictorTaelin/OptMem)'s: tile history with aligned power-of-two blocks whose detail thins with age, so a fixed line budget covers unbounded history. The implementation here is an independent reimplementation from a behavioural specification; OptMem states no license, so no code was copied.

## License

This project is licensed under the Apache License, Version 2.0. See
[`LICENSE`](LICENSE) for the complete text.
