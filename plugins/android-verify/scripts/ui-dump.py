#!/usr/bin/env python3
"""Pull a fresh `uiautomator dump` from the device, or wait until a screen is ready.

Usage:
    ui-dump.py <out.xml> [--serial <serial>] [--retries <n>]
               [--until <text> | --gone <text>] [--exact] [--timeout <s>] [--interval <s>]

<out.xml> is deleted first, and the dump on the device before every attempt:
`uiautomator dump` exits 0 even when it wrote nothing (`could not get idle
state` on an animated screen), and a pull would then bring back the screen of
an earlier step. An attempt fails when the `rm` fails, the dump exits non-zero,
the pull fails, or an adb call times out. A dump cut at its timeout is never
pulled: the device may still be writing the file. The message names the failing
step and carries the output it got. Without `--until`/`--gone` a failed attempt is
repeated up to `--retries` times (3 by default).

`--until` repeats the dump until a node matches the text, `--gone` until none
does (a loader that should disappear); matching is the one of `ui-nodes.py
--find`. While waiting, a failed attempt only means "not yet". Both give up
after `--timeout` seconds (15 by default): the pause between dumps is cut at the
deadline, no new dump starts after it, and an adb call gets the time that is
left (at least a second). On success `--until` prints the matching nodes as
`ui-nodes.py` does.

Exit code: 0 when a dump was pulled and the condition holds; 1 when the
condition still did not hold at the timeout (the last good dump stays at
<out.xml>); 2 when no dump could be taken at all, a dump cannot be read, or
adb cannot be run.
"""
import argparse
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

DEVICE_PATH = "/sdcard/ui.xml"
CALL_TIMEOUT = 30.0
MIN_CALL_TIMEOUT = 1.0


class AdbMissing(Exception):
    pass


def load_ui_nodes():
    spec = importlib.util.spec_from_file_location("ui_nodes", Path(__file__).with_name("ui-nodes.py"))
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


ui_nodes = load_ui_nodes()


def adb(serial, *args, timeout=CALL_TIMEOUT):
    command = ["adb", *(["-s", serial] if serial else []), *args]
    try:
        return subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 124, "", f"adb {' '.join(args[:2])} timed out after {timeout:g}s")
    except OSError as error:
        raise AdbMissing(str(error)) from error


def output(result):
    text = (result.stdout + result.stderr).strip()
    return text or f"exit {result.returncode}, no output"


def dump_once(serial, out, time_left):
    part = out.with_name(out.name + ".part")
    if part.exists():
        part.unlink()
    removed = adb(serial, "shell", "rm", "-f", DEVICE_PATH, timeout=time_left())
    if removed.returncode != 0:
        return f"rm of the old dump on the device failed: {output(removed)}"
    dumped = adb(serial, "shell", "uiautomator", "dump", DEVICE_PATH, timeout=time_left())
    if dumped.returncode != 0:
        return f"uiautomator dump failed: {output(dumped)}"
    pulled = adb(serial, "pull", DEVICE_PATH, str(part), timeout=time_left())
    if pulled.returncode == 0 and part.is_file():
        os.replace(part, out)
        return None
    if part.exists():
        part.unlink()
    return f"pull failed: {output(pulled)}; uiautomator dump said: {output(dumped)}"


def dump(serial, out, retries, pause, deadline=None):
    def time_left():
        if deadline is None:
            return CALL_TIMEOUT
        return max(MIN_CALL_TIMEOUT, min(CALL_TIMEOUT, deadline - time.monotonic()))

    attempts = 1 if deadline is not None else max(1, retries)
    error = None
    for attempt in range(attempts):
        if attempt:
            time.sleep(pause)
        error = dump_once(serial, out, time_left)
        if error is None:
            return None
    return error


def timed_out(a, needle, out, seen, error):
    if not seen:
        print(f"no dump from the device within {a.timeout:g}s: {error}", file=sys.stderr)
        return 2
    state = "did not appear" if a.until else "is still on screen"
    note = f"; the last attempt failed: {error}" if error else ""
    print(f"{needle!r} {state} after {a.timeout:g}s; last dump: {out}{note}", file=sys.stderr)
    return 1


def wait(a, out, needle):
    deadline = time.monotonic() + a.timeout
    seen = False
    while True:
        error = dump(a.serial, out, a.retries, a.interval, deadline)
        if error is None:
            seen = True
            try:
                found = [n for n in ui_nodes.read(out) if ui_nodes.matches(n, needle, a.exact)]
            except ui_nodes.READ_ERRORS as read_error:
                print(f"cannot read {out}: {read_error}", file=sys.stderr)
                return 2
            if a.until and found:
                for n in found:
                    print(ui_nodes.line(n))
                return 0
            if a.gone and not found:
                return 0
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(a.interval, remaining))
        if time.monotonic() >= deadline:
            return timed_out(a, needle, out, seen, error)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--serial")
    ap.add_argument("--retries", type=int, default=3)
    condition = ap.add_mutually_exclusive_group()
    condition.add_argument("--until")
    condition.add_argument("--gone")
    ap.add_argument("--exact", action="store_true")
    ap.add_argument("--timeout", type=float, default=15)
    ap.add_argument("--interval", type=float, default=1)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    needle = a.until or a.gone
    try:
        if needle:
            return wait(a, out, needle)
        error = dump(a.serial, out, a.retries, a.interval)
    except AdbMissing as missing:
        print(f"cannot run adb: {missing}", file=sys.stderr)
        return 2
    if error is not None:
        print(f"no dump from the device: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
