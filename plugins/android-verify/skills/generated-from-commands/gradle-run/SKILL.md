---
name: android-verify-gradle-run
description: Run Gradle tasks with the output in a log file: the agent reads the result, the failed tasks and the first errors instead of thousands of lines. Use when the user invokes /gradle-run.
version: 0.1.0
---

> Converted from Claude Code command `/gradle-run`.
> Review and adapt: hooks and MCP tool IDs may need manual mapping for Codex.
> Helper scripts ship in this skill's own `scripts/` directory. Replace
> `<this skill directory>` with the path Codex reported when it loaded this skill —
> a bare relative path would resolve against the repository under review instead.

# Gradle, read through its log

A full Android build prints thousands of lines; read through a terminal tool, they flood its output
limit long before the error. Redirect everything to a log, then read the summary.

## Arguments

**$ARGUMENTS**

- the Gradle tasks, as you would pass them to `gradlew`;
- `--log <path>` — where to write the log; default `${TMPDIR:-/tmp}/gradle-<YYYYMMDD-HHMMSS>.log`
  (`%TEMP%` on Windows).

## Step 0 — Config

Read `.claude/android-verify.local.md` (project-level, wins) and `~/.claude/android-verify.md`
(user-level) with the Read tool; a missing file is fine. One key is used here: `verify_tasks` — the
compile and static-analysis tasks to run after a merge of the target branch
(`:app:compileDebugKotlin detekt`); empty: name them per case.

## Step 1 — Run, redirected in the same shell call

macOS / Linux:
```bash
./gradlew <tasks> --console=plain > "<log>" 2>&1; echo "exit=$?"
```

Windows (`cmd`):
```bat
cmd /v:on /c "gradlew.bat <tasks> --console=plain > "<log>" 2>&1 & echo exit=!ERRORLEVEL!"
```

Not `& echo exit=%ERRORLEVEL%`: `%…%` expands when cmd reads the line, before Gradle runs, and prints
the exit code of whatever ran before. `!ERRORLEVEL!` under `/v:on` is read after Gradle ends.

Redirect inside the call that runs Gradle. Do not detach it (a trailing `&` in a POSIX shell,
`start /b`, `nohup` from a wrapper that exits): the child dies with the wrapper and leaves an empty
log. If the build outlives the tool's time limit, use the tool's own way of running long commands and
poll — still with the redirect.

## Step 2 — Read the summary

```bash
python3 "<this skill directory>/scripts/gradle-summary.py" "<log>"
```

The script path stays in double quotes as written: the plugin directory can have a space in it, and the
pre-approved rule names the quoted form.

It prints the `BUILD …` line, failed tasks, compiler errors, failed tests and the "What went wrong"
blocks. Exit code 0 = successful, 1 = failed, 2 = no result line yet or the log cannot be read. Trust
it over the exit code of a wrapper shell, which on some setups reports success for a failed build.
Open the log around a line only when the summary is not enough.

## Step 3 — Known failures that are not the code

- **A file held by another process** ("used by another process", "Unable to delete", a locked
  `classes.jar`): a stale daemon. `./gradlew --stop`, then run once more.
- **After merging the target branch in**: a merge without conflicts is not a merge that compiles.
  Compile and run static analysis for the modules the merge touched — `verify_tasks` from Step 0 when
  set — not only the module you changed.

## Step 4 — Which APK was built

For an assemble or install task, read the `output-metadata.json` of the variant the task names: the
flavours joined in camelCase, then the build type — `:app:assembleFullDemoDebug` →
`app/build/outputs/apk/fullDemo/debug/output-metadata.json`, `:app:assembleDebug` without flavours →
`app/build/outputs/apk/debug/output-metadata.json`.

`versionName` and `versionCode` come from it, not from the log: a task that was up to date prints
nothing about the version. Up to date also means the file was not rewritten, so it can be older than
this run and still be the right one; its time only helps to tell two candidates apart. When the task
names no variant (`assemble`, several modules), list the candidates and report the one the user asked
about, or all of them:
```bash
find . -path "*/build/outputs/apk/*" -name output-metadata.json
```

## Step 5 — Report

The result line, failed tasks, the first errors with `file:line`, the APK version when one was built,
and the log path. Never paste the whole log.
