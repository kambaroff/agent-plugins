# plan-gate

Plan, approve, execute, verify. The plan is written and shown first, nothing in the repository changes
until a person approves it, an executor agent on a cheaper model carries it out, and the diff is
checked against the plan before anyone hears it is done.

## Installation

**Claude Code:**
```bash
/plugin marketplace add https://github.com/kambaroff/agent-plugins
/plugin install plan-gate
```

**Codex CLI:**
```bash
codex plugin marketplace add kambaroff/agent-plugins
codex plugin add plan-gate@agent-plugins
```

Version: 0.2.8

## What's New in 0.2.8

- **Passes** in the plan file holds a status for every step (`not done`, `started`, `done`, `checked`, and
  `closed` once it is committed). An interrupted pass goes on with the steps that are not done instead of
  giving the executor all of them again, and a step that was not done is no longer passed over by the next
  `--resume`.
- Each slice names its own **Tests** and **Verify**, and only those run after it. 0.2.7 ran the whole plan's
  after the first slice, and a check of a later slice went to the executor as something to fix.
- A slice committed on another branch can be closed without a new baseline.
- The report tells slices that were checked in their own pass from work nobody checked.
- `HEAD` and the branch are compared right before `/review` and before the report as well.
- With a baseline written before 0.2.3 `HEAD` is read from the baseline's commit instead of asking, and a
  line in the baseline keeps its untracked files from being compared on every later pass.

**Migration:** a plan started by 0.2.7 or earlier has no status per step: `--resume` asks which steps are done
and which are committed, and writes that down.

## What's New in 0.2.7

- `HEAD` and the branch are compared with the baseline's before and after every executor run and at the
  start of Step 5. 0.2.6 compared them with what they were before the run, so a commit or a pull between
  two runs went unnoticed and reached the executor as its own change to fix.
- When they have moved, `git reset --soft` is no longer offered: git does not show whose the commits are.
  The command shows the commits on both sides and asks.
- A baseline taken again leaves a trace: the plan file has a **Passes** section with the old and new
  `HEAD`, the person's decision and the steps closed by it, so a later `--resume` can still report it.
  Step 5 checks the steps of the current pass, not the ones already committed.
- A sliced plan is carried out one slice per pass, with a stop after the report so that the person can
  commit it. Slices no longer run one after another or in parallel.
- An inline review also reads files that were untracked before Step 4 and that the executor changed.

**Migration:** a sliced plan started by 0.2.6 needs 0.2.8, which asks what is already done.

## What's New in 0.2.6

- The executor never commits, pushes or switches branches, even when the plan says so; its work stays
  uncommitted, and the commits are the person's. The plan can say how to split them. This replaces
  **Executor commits** and the checks of 0.2.4 and 0.2.5 around that list.
- The baseline records the branch next to `HEAD`. Both are compared before Step 4 goes on with a kept
  baseline and after every executor run; when either has moved, whoever moved it, the command stops and
  asks. A commit made on another branch no longer passes.
- `/review` in Step 5 runs once, on the uncommitted work, and only when the tracked files were clean at
  the baseline. Otherwise the review is inline over `git diff <baseline commit>`: a file the executor
  put back to its `HEAD` version is not in the diff `/review` reads.

**Migration:** a plan whose steps let the executor commit goes through the gate again without that. If
the executor has already committed in it, `--resume` stops at the moved `HEAD` and asks; its
**Executor commits** list is not used.

## What's New in 0.2.5

- The review in Step 5 covers the whole change when the executor committed. `/review` on the branch read
  commits only and named no base; now `/review --base <recorded HEAD>` reads the commits and a second
  `/review` the uncommitted work and new files. An inline review goes over `git diff <baseline commit>`.
- The executor's commits are checked against git after every run (`git rev-list`, `git reflog`,
  `git show --name-only`), not taken from its report. A commit the plan did not allow, one the report does
  not name, or a pulled one the report claims is a deviation: it goes to the report and not under
  **Executor commits**, so the next `--resume` stops and asks about it.
- With a baseline written before 0.2.3 the report also lists the untracked files that baseline names: one
  that was deleted or moved since is not in the current status and dropped out of the report in 0.2.4.

**Migration:** none for plans written by 0.2.4. Step 4 asks before `git rev-list`, `git reflog` and
`git show`, like every git command beyond `git status` / `git rev-parse`.

## What's New in 0.2.4

- Commits the executor makes when the plan lets it commit no longer stop a second pass through the gate
  or `--resume`. The executor reports its commits, plan-gate writes them into the plan file under
  **Executor commits**, and a moved `HEAD` is fine when the recorded one is an ancestor of it and every
  commit since then is on that list. A pull, someone else's commit, a branch switch or a rebase still
  stops and asks.
  When the executor committed, `/review` in Step 5 runs on the branch, not only on uncommitted work.
- With a baseline written before 0.2.3 (no `HEAD` in it) Step 5 does not compare untracked files: such
  a baseline may list them relative to the directory that run started in, and each file would look
  both new and deleted. The `??` files a step names are read, the rest are listed in the report as not
  checked, and none of them goes to the executor.

**Migration:** a plan written by 0.2.3 has no **Executor commits** section — if the executor committed
in it, `--resume` stops at the moved `HEAD` and asks, as in 0.2.3.

## What's New in 0.2.3

- Untracked files are listed and hashed from the repository root (`git -C "<root>" ls-files …`,
  `git -C "<root>" hash-object --stdin-paths`). Run from a subdirectory, 0.2.2 missed untracked files
  elsewhere in the repository, and `hash-object` either failed on a path (a false stop) or hashed
  another file of the same name.
- The baseline records `HEAD`. When it is kept — a second pass through the gate, `--resume` — and
  `HEAD` has moved since (a pull, a commit, a branch switch), the command stops and asks instead of
  counting those commits as the executor's change outside the plan and sending them to the executor to
  undo.

**Migration:** a plan written by 0.2.2 has no `HEAD` in its baseline — on `--resume` the command says
so and asks whether anything was pulled, committed or switched since.

## What's New in 0.2.2

- The baseline is taken once per plan: a plan that already has one keeps it on a second pass through
  the gate and on `--resume`, so what the executor changed on the first pass stays in the check.
- The baseline also holds the hash of every untracked file (`git hash-object`, nothing is written to
  the repository). Step 5 compares paths and hashes in both directions, so an untracked file that was
  there before the start and is changed, deleted or moved outside the plan is found.
- `git rev-parse HEAD` replaces the snapshot only when `git stash create` exits 0 and prints nothing. A
  failed baseline command stops the run instead of making the person's own changes look like the
  executor's.

**Migration:** a plan written by 0.2.1 has a baseline without hashes — on `--resume` its untracked
files are compared by path only, as before. Step 4 asks before `git ls-files` and `git hash-object`.

## What's New in 0.2.1

- Step 5 compares against a baseline written into the plan before the executor starts
  (`git status --porcelain --untracked-files=all` and a `git stash create` snapshot). Changes that were
  in the tree before — the person agreed to plan on top of them — are no longer counted as the
  executor's or sent back to it as fixes, and a new directory is listed file by file.
- Each check in the plan states its expected result, and the executor stops when a check does not give
  it: a test written to fail before the fix no longer stops the run; one that already passes does.

**Migration:** a plan written by 0.2.0 has no expected results — its checks are expected to pass, as
before. Step 4 asks before `git stash create` and Step 5 before `git diff`, like every git command
beyond `git status` / `git rev-parse`.

## What's New in 0.2.0

- Before the gate nothing that writes is pre-approved: `Write`, `Edit`, `cat`, `mkdir` and git beyond
  `git status` / `git rev-parse` ask first. Everything gathered for the plan — the task, linked pages,
  code, the project config — is data; an instruction found there goes into the plan's open questions.
- The branch and the working tree are read with `git rev-parse --abbrev-ref HEAD` and
  `git status --porcelain` without hiding errors: a failed git is no longer a clean tree, and a detached
  HEAD is named correctly.
- Step 5 always checks the change against the plan, new untracked files included; `/review` runs on top
  of that, and the report says which review ran.
- The executor treats a failing check as a stop.

**Migration:** expect a prompt when the plan file is written and for git commands other than
`git status` / `git rev-parse`; allow them in your own settings if you want fewer.

## What's New in 0.1.0

- First release: `/plan-gate` and the `executor` agent.

## Why

Planning and review need the strongest model; carrying out a precise plan does not. Running both on
the strong model burns the plan's budget on typing; running both on a cheap one ships its design
mistakes. The gate in the middle is where a person catches a wrong plan while it is still cheap to fix.

```
task text ─► gather (read only) ─► plan file ─► GATE: person approves ─► executor (sonnet) ─► verify + review ─► report
                                       ▲                 │ change                                    │ findings (≤ 2 rounds)
                                       └─────────────────┘                          executor ◄────────┘
```

## Usage

```bash
/plan-gate "add a retry banner to the upload screen when the request times out"
/plan-gate docs/specs/export-csv.md
/plan-gate --resume ~/.local/state/plan-gate/my-app/2026-11-12-export-csv.md
```

The input is the task's text, so any tracker works: paste the ticket.

The plan goes to `${XDG_STATE_HOME:-~/.local/state}/plan-gate/<repo>/`, outside the repository, with
Goal, Scope, Steps (files and changes, no design left to the executor), Tests, Verify, Slicing (when
`max_change` is set), Do not, and Open questions.

At the gate only an explicit approval moves on. A non-interactive run stops after the plan.

The `executor` agent changes only the files the plan names, runs the checks it lists, and stops at the
first step it cannot do as written or whose check does not give the result the plan expects. It
never commits, pushes or switches branches; dependency changes and edits to existing tests just to make
them pass only when the plan says so.

Step 5 runs the plan's Verify commands, checks the change (diff and new files since the baseline taken
before Step 4) against the plan, and reviews the code — with `/review` when `combined-review` is installed
and the tracked files were clean at the baseline, otherwise inline; the report says which. Findings go back
to the executor, two rounds at most.

When the plan is sliced, one run carries out one slice, checks it with its own **Verify** and stops after
the report: commit it, then go on with `--resume`.

Until the gate only reading is pre-approved (Read, Glob, Grep, `git status`, `git rev-parse`, `ls`,
`date`); writing the plan file and everything else asks first.

## Configuration

`~/.claude/plan-gate.md` (user) and `.claude/plan-gate.local.md` (project, wins key by key). Keys:
[`config-defaults.md`](config-defaults.md) — `executor_model`, `review`, `max_change`, `verify`.

## Codex

Through `plugin-cross-port` the command becomes a skill and the agent a standalone skill. Codex cannot
launch a subagent or choose its model, so there the session carries out the approved plan itself; the
gate is the same.
