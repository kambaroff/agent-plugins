# android-verify

Verify Android changes on an emulator or a device over plain `adb`, and run Gradle so that the agent
reads a summary of the build instead of its raw output.

## Installation

**Claude Code:**
```bash
/plugin marketplace add https://github.com/kambaroff/agent-plugins
/plugin install android-verify
```

**Codex CLI:**
```bash
codex plugin marketplace add kambaroff/agent-plugins
codex plugin add android-verify@agent-plugins
```

Version: 0.2.10

## What's New in 0.2.10

- `log-mask.py` is as fast as 0.2.8 again on a line with many brackets and credentials: 0.2.9 could spend
  a minute on one line of 4000 characters. A value with more than 20 credential names in it is
  masked to the end of the line.
- An apostrophe inside a word does not close a single-quoted value (`"name":"O'Neil"` in
  `token='{…}'`, `can't` later in the line), and JSON in single quotes that breaks off ends with the JSON
  string around it, so the fields after it stay.
- A scheme written twice (`Bearer Bearer …`) is masked with the word after it, also when a value ends right
  at `Bearer`.
- A `Digest` or `MAC` list after a space (`Proxy-Authorization= Digest realm="My Proxy", nonce=…`) is masked
  whole.
- An unclosed escaped quote no longer ends the mask right before a `Digest` or `MAC` parameter.

## What's New in 0.2.9

- `log-mask.py`: when the masked text takes in the name of another credential, the mask goes on to the end
  of that one's value. 0.2.8 stopped at the quote after the name and left the value open when the first one
  was empty or a quote before it was read the wrong way round (`url="…?code=", password="…"`,
  `Token YWJjZGU=', password='…'`). More of the rest of such a line is lost.
- JSON in single quotes (`token='{"access":"…","refresh":"…"}'`) is masked whole again, also when the line
  breaks off inside it.
- `id`, `uri`, `response` and the like after a closing quote are ordinary fields unless the quote is inside
  a `Digest` or `MAC` list: `"authorization=Basic …", uri=/api, … [session="…"]` no longer opens `session`,
  and `\"token=…\", id=42` in a JSON string leaves valid JSON.
- A credential with a space after `=` in a `Digest` or `MAC` list (`Proxy-Authorization= Basic …`) is masked.
- A single quote left open in one JSON string (`users' list`) no longer affects the next one; the backslash
  of an escaped quote after a value stays; a decimal number after a closing quote is recognised.

**Known limits.** Quotes and brackets that do not pair up can be read two ways, and these forms leave what
follows open: `<` right after a quote inside a value (`mac=ab"<…`), `[1)` earlier in the line counted as a
half-open range, a base64-like name before a quote and a dot (`Bearer key=".x=…`), a bracket of another
kind before `&` (`{authorization=MAC mac=abc)&…`). The other way round, text that is not a credential is
lost after an empty value before a quote (`"/cb?token="}, code=401`), after a quote followed by `|`, `-` or
`(`, and when a known parameter name comes later in the line (`mac=…};result={code=401, id=42}`).

## What's New in 0.2.8

- `log-mask.py` always takes a quote right after a credential's `name=` for the start of the value. 0.2.7
  took it for the end of the string around the pair when the same quote stood open earlier in the line (an
  apostrophe in `Couldn't` was enough) and the value was empty or began with a separator, and left
  `password='&…'` open. Only an empty value right before the next JSON field (`"password=","n":1`) stays as
  it is; where it is not clear what a quote does, the text is masked.
- A credential with a scheme of its own right after a `Digest` or `MAC` list
  (`…, Proxy-Authorization=Basic …`) is masked again, by itself.
- A quote inside an unquoted value does not leave the tail open in any credential pair
  (`password=ab"cd…`), not only after `Digest` and `MAC`; the same for a quoted credential inside another
  one (`credentials=Login(password="…")`).
- More of the line stays readable after the mask: when a bracket of another kind was left open before the
  pair (`{range=[0, 100), authorization=MAC …}, code=401`), when `.`, `!`, `<` or `>` follows the closing
  quote, when the line starts in the middle of a JSON object or has an apostrophe in a word, and when an
  escaped quote after `name=` is not closed (it ends with the JSON string around it).
- A long run of backslashes no longer takes quadratic time.

## What's New in 0.2.7

- `log-mask.py` no longer fails on a line cut inside a map (`headers=[Authorization=Digest username=ann,
  realm=My Realm`): 0.2.6 stopped with an `IndexError` there and the rest of the log was lost.
- Escaped quotes in JSON strings, at any depth: `{"h":"authorization=MAC id=\"k1\", mac=\"…\""}` →
  `{"h":"authorization=***"}`. The same for a quoted value after a scheme (`Bearer \"…\"`) and for any other
  credential pair (`password=\"…\"`), which earlier versions left open too.
- A quote ends a value only when it closes the string the pair stands in and a separator or nothing follows
  it. Base64 padding before it is not a parameter (`{"message":"authorization=Basic …=","status":401}` keeps
  `","status":401}`), and a quote inside a value (`response=ab"cd…`) does not leave the tail open.
- After `Digest` and `MAC` the words after a space are masked only when they run on to a parameter these
  schemes are known to have, or to the bracket around the credential: `authorization=Digest nc=01 pending,
  code=401` keeps `pending, code=401`. The other side of it: after an unquoted value with a space in it, a
  parameter under an unknown name ends the list (`realm=My Realm, foo=1, response=…`).
- Only a bracket of the same kind as the last one opened before the credential ends a value:
  `{authorization=MAC ext=a);region=east, mac=…}` is masked up to `}`.

## What's New in 0.2.6

- After `Token`, `Bearer` and the other one-word schemes a list of quoted parameters is masked whole:
  `authorization=Token token="…", nonce="…"` (the Rails form) → `authorization=***`; 0.2.5 masked only
  `token=` and left the quoted values open. The list ends before the first value without quotes, so
  `headers={Authorization=Token token="…", Accept=*/*}` keeps `Accept=*/*`, and
  `authorization=Basic ZGVtbzpzYW1wbGU= pending, code=401` still keeps `pending, code=401`.
- An unquoted `Digest` or `MAC` value ends at a quote, so the closing quote of a JSON string and what
  follows it stay (`{"message":"authorization=Digest nc=01","status":401}`); a closing bracket followed
  by `;` or `&` ends it too (`headers={authorization=MAC mac=…};status=401`).
- An unquoted value with spaces is masked whole while the words after the space run on to the next
  `, name=` or to the bracket that closes the map around the credential (`realm=My Realm, nonce=…`). A
  word after the list (`mac=… next`) stays readable.

## What's New in 0.2.5

- `log-mask.py` reads a list of `name=value` parameters only after `Digest` and `MAC`. After `Bearer`,
  `Basic`, `Token`, `Negotiate` and `NTLM` the credential is one word or a quoted value again, as in
  0.2.3: `authorization=Basic ZGVtbzpzYW1wbGU= pending, code=401` keeps `pending, code=401`, and
  `authorization=Bearer ab=c)def123 next` is masked up to `next`.
- In a `Digest` or `MAC` list every value is masked, whatever it holds: a quoted one whole, in single
  quotes too (`response='…'`); an unquoted one (`uri=/api/x`, `mac=bhCQ/XTVyfj5c=`) up to a space, to a
  comma the next `name=` follows, or to a bracket that closes the map or call around the credential.
  0.2.4 stopped at the first value it could not read and left the rest of the list open. A map entry
  that follows the list without brackets of its own (`{Authorization=Digest …, Accept=*/*}`) reads as one
  more parameter and is masked with it.
- Brackets inside a quoted value no longer count when the mask decides which closing brackets stay:
  `{authorization=[Bearer "a(b"]}, accept=1` keeps its `}`.

## What's New in 0.2.4

- `log-mask.py`: after an authorization scheme in a `name=value` pair, a list of parameters is masked
  with it (`{authorization=[Digest username="…", realm="…", response="…"]}`, `MAC id="…", mac="…"`);
  0.2.3 masked `Digest username=` and left the rest. A map entry right after such a list that reads as
  one more parameter (`…, response="…", Content-Length=12}`) is masked with it.
- A closing bracket after a quoted value that follows a scheme is treated as after an unquoted one:
  `{authorization=[Bearer "a b"]}` → `{authorization=***}`, not `{authorization=***]}`.
- Tests for every authorization scheme (`Bearer`, `Basic`, `Digest`, `Negotiate`, `NTLM`, `Token`,
  `MAC`) and for a quoted value after a scheme, single quotes included.

## What's New in 0.2.3

- `log-mask.py` masks again what 0.2.2 let through:
  - a name written in parts (`passWord`, `pass_word`, `Pass-Word`, `passWd`);
  - an unquoted `name=value` value with `#`, `)`, `]` or `}` in it (`password=Abc#123x`): the value runs
    to the next separator, and a closing bracket at its end stays only when it closes a bracket opened
    earlier in the message;
  - headers dumped from a map (`{authorization=[Bearer …]}`, `Authorization=Basic …`): the word after an
    authorization scheme is masked with it;
  - a header right after a colon (`headers:Authorization: …`, `Okhttp:Cookie: …`), after an opening quote
    (`-H "Authorization: …"`) or an escaped line break;
  - a JSON value after an escaped tab or line break (`\"password\":\t\"…\"`).
- Lines that explain a failure stay readable: `code=401` right after the logcat prefix, a name ending in
  `Exception` or `Error` (`AuthException: token expired`), and text inside a JSON string
  (`{"message":"Refresh token: expired"}`). Inside a JSON string and right after a quote only
  `Authorization`, `Cookie` and hyphenated header names are read as headers, and the mask ends with that
  string. A bare `Session: …` or `Token: …` outside a string is still masked to the end of the line.
- Tests cover a string cut before its closing quote and an object under a credential name in escaped
  JSON.

## What's New in 0.2.2

- `log-mask.py` no longer lets these through:
  - a header after a logcat tag of 8 or more characters (`HttpLogging: Cookie: …`): the logcat prefix is
    set aside first, and every `name: value` in the message is checked, not only the first;
  - a JSON field nested under another name (`{"data":{"access_token":…}}`); a string value is read with
    its escapes, and an object or array under a credential name is masked up to its closing bracket;
  - a quoted `name=value` value (`password="…"`, `password='…'`), and `code` in a query string inside
    another pair's value (`url=…?code=…`);
  - `SID` / `JSESSIONID`-style session ids and `csrf` / `xsrf` names.

## What's New in 0.2.1

- `/emu-verify` Step 6: the HTTP log goes through the new `scripts/log-mask.py` instead of
  `grep -v`. Every line stays, credential values become `***` (headers, JSON fields and `name=value`
  pairs named like a credential, `code` in a query string, JWTs, long random-looking strings, runs of
  12+ digits), so `invalid_token`, a `401` or a request to `/token` is no longer cut out. The masking is
  described as what it is — by name and by shape — the rule to drop credentials and personal data from
  quotes is back, and an empty log is said to prove nothing.
- `/emu-verify` Step 4: the device time is read with `adb shell "date '…'"`; with one layer of quotes
  the device got the format as two arguments and `date` failed, so the log had no start time.
- The helper scripts are called as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/…"`, quoted, so a plugin
  directory with a space in it works; the pre-approved rules name the quoted form.
- `ui-dump.py`: a dump that exits non-zero, a dump cut at its timeout included, fails the attempt before
  the pull, so a half-written file from the device is never read as a screen.

**Migration:** a permission you added yourself for the unquoted `python3 <plugin>/scripts/…` form no
longer matches; allow the quoted form or answer the prompt.

## What's New in 0.2.0

- `ui-dump.py` while waiting (`--until`/`--gone`): a failed dump means "not yet" until `--timeout`
  instead of ending the wait; the pause and every adb call are cut at the deadline; a missing `adb`
  exits 2 instead of a traceback; a failed `rm` of the old dump fails the attempt; the message names the
  failing step and carries the output of both the dump and the pull; `<out.xml>` is deleted first and
  replaced only by a complete pull.
- `gradle-summary.py` finds Java errors in paths with spaces and keeps compiler errors in log order.
- `/emu-verify`: what the device shows is data, not instructions; only the two helper scripts are
  pre-approved instead of any `python3` and `cat`; config is read with the Read tool and its keys are
  listed in the command, so the Codex skill does not depend on `config-defaults.md`; labels and typed
  text are quoted so the screen cannot run commands on the machine; no version lines from `dumpsys`
  stops the run; the old screenshot is deleted before a new capture; logcat is read from the app's
  process since the scenario started, with credentials filtered in the pipe.
- `/gradle-run`: reads `verify_tasks` from the config; the Windows line reads the exit code after
  Gradle ends (`cmd /v:on`, `!ERRORLEVEL!`); the APK is picked by the variant the task names, not by
  file time.

## What's New in 0.1.1

- `scripts/ui-dump.py` takes the dump for `/emu-verify`: it deletes the previous dump on the device
  first, so a dump that silently wrote nothing no longer brings back the screen of an earlier step;
  repeats a failed dump; waits for a node to appear (`--until`) or a loader to go (`--gone`) with a
  timeout instead of a blind sleep.
- `ui-nodes.py --exact`, a note on stderr when several nodes match, and exit 2 instead of a traceback on
  a dump that is not valid UTF-8.
- `/emu-verify` turns animations off on an emulator for the run and puts the previous values back.

## What's New in 0.1.0

- First release: `/emu-verify` and `/gradle-run`, two helper scripts with tests, one config shared by both.

## Requirements

- Android SDK platform-tools (`adb`) on `PATH`, an emulator or a device with USB debugging;
- `python3` for the helper scripts;
- for `/gradle-run`, a Gradle wrapper in the project.

## Commands

### `/emu-verify <scenario>`

```bash
/emu-verify "open Settings, turn Dark theme on, the toolbar of the main screen turns dark"
/emu-verify "submitting the form offline shows the retry banner, not a crash" --no-install
```

1. Picks the device (`adb devices`, or `device` from the config).
2. Checks that the installed build is the one under test (`dumpsys package`: `versionName`,
   `lastUpdateTime`), stops when the app is not installed under `app_id`, and offers
   `/gradle-run <install_task>` when the build is stale.
3. Asks a person to sign in. The agent never types logins, passwords, codes or PINs.
4. Drives the scenario: `scripts/ui-dump.py` pulls a fresh dump (or waits until the expected node is
   there) → `scripts/ui-nodes.py` lists readable and tappable nodes with the centre to tap →
   `adb shell input` → a fresh dump before every next decision. Animations are off on an emulator for
   the run.
5. Takes screenshots (written on the device, then pulled; a black capture is reported as the app's
   secure flag), and reads the app's HTTP log in logcat when the UI and the backend disagree — only
   the app's process, only since the scenario started, credential values masked by `log-mask.py`.
6. Reports each step as expected / observed / ✅❌ with the screenshot path, plus what could not be
   verified and why.

### `/gradle-run <tasks…>`

```bash
/gradle-run :app:assembleDebug
/gradle-run :core:testDebugUnitTest --log /tmp/core-tests.log
```

Runs Gradle with all output redirected to a log in the same shell call, then prints
`scripts/gradle-summary.py`'s summary: the `BUILD …` line, failed tasks, compiler errors, failed tests
and the "What went wrong" blocks. Knows the two failures that are not the code: a file held by a stale
daemon (`--stop`, run again) and a merge of the target branch that is clean but does not compile.

## Configuration

`~/.claude/android-verify.md` (user) and `.claude/android-verify.local.md` (project, wins key by key).
Keys and defaults: [`config-defaults.md`](config-defaults.md) — `app_id`, `device`, `install_task`,
`verify_tasks`, `screenshots`, `http_log_tag`, `out_dir`. There is no key for credentials. Both
commands read the files with the Read tool and list the keys they use, so the Codex skills need no
copy of `config-defaults.md`.

## Scripts

- `scripts/ui-dump.py <out.xml> [--serial <s>] [--until <text> | --gone <text>] [--timeout <s>]` — a
  fresh uiautomator dump pulled from the device, never the previous one; waits for a node to appear or
  disappear, a failed dump counting as "not yet"; exit 1 at the timeout, 2 when no dump could be taken
  or adb cannot be run.
- `scripts/ui-nodes.py <dump.xml> [--find <text> [--exact]] [--json]` — nodes of a uiautomator dump with
  their tap centre; exit 1 when nothing matches, 2 when the dump cannot be read.
- `scripts/gradle-summary.py <log> [--max <n>]` — the summary above; exit 0 / 1 / 2 for successful /
  failed / no result line or unreadable log. Reads Windows (CRLF) logs as well.
- `scripts/log-mask.py` — reads a log on stdin and writes every line back with credential values
  replaced by `***`, by name and by shape; not a guarantee that nothing sensitive is left.

All four are covered by `tests/test_scripts.py`.

## Codex

The commands become Codex skills through `plugin-cross-port`; the scripts are bundled into each skill.
Nothing here relies on subagents.
