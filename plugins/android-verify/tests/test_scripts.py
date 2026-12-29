import importlib.util
import json
import random
import subprocess
import tempfile
import time
import unittest
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


DUMP = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout" content-desc="" clickable="false" bounds="[0,0][1080,2400]">
    <node index="0" text="Amount" resource-id="com.example:id/amount" class="android.widget.EditText" content-desc="" clickable="true" bounds="[48,300][1032,420]" />
    <node index="1" text="" resource-id="" class="android.widget.ImageButton" content-desc="Back" clickable="true" bounds="[0,100][120,220]" />
    <node index="2" text="Настройки экрана" resource-id="" class="android.widget.TextView" content-desc="" clickable="false" bounds="[48,240][600,290]" />
    <node index="3" text="" resource-id="" class="android.view.View" content-desc="" clickable="false" bounds="[0,0][1080,10]" />
    <node index="4" text="Hidden" resource-id="" class="android.view.View" content-desc="" clickable="false" bounds="[10,10][10,10]" />
  </node>
</hierarchy>
"""


class UiNodesTest(unittest.TestCase):
    def setUp(self):
        self.module = load("ui-nodes")
        self.tmp = tempfile.TemporaryDirectory()
        self.dump = Path(self.tmp.name) / "ui.xml"
        self.dump.write_text(DUMP, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, *args):
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(StringIO()) as err:
            code = self.module.main([str(self.dump), *args])
        self.stderr = err.getvalue()
        return code, out.getvalue()

    def test_lists_readable_and_tappable_nodes_with_their_centre(self):
        found = self.module.nodes(DUMP)
        self.assertEqual(
            [(n["x"], n["y"], n["clickable"]) for n in found],
            [(540, 360, True), (60, 160, True), (324, 265, False)],
        )

    def test_skips_empty_and_zero_size_nodes(self):
        texts = [n["text"] for n in self.module.nodes(DUMP)]
        self.assertNotIn("Hidden", texts)
        self.assertEqual(len(texts), 3)

    def test_find_matches_text_description_and_id_case_insensitively(self):
        code, out = self.run_main("--find", "back")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), '60,160  tap  desc="Back"')
        code, out = self.run_main("--find", "AMOUNT")
        self.assertIn("540,360", out)

    def test_non_ascii_text_survives(self):
        code, out = self.run_main("--find", "настройки")
        self.assertEqual(code, 0)
        self.assertIn("Настройки экрана", out)

    def test_json_output(self):
        code, out = self.run_main("--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[0]["id"], "com.example:id/amount")

    def test_nothing_found_exits_1(self):
        code, _ = self.run_main("--find", "no such label")
        self.assertEqual(code, 1)

    def test_unreadable_dump_exits_2(self):
        self.dump.write_text("<hierarchy><node", encoding="utf-8")
        code, _ = self.run_main()
        self.assertEqual(code, 2)

    def test_dump_with_invalid_utf8_exits_2(self):
        self.dump.write_bytes(DUMP.encode("utf-8").replace(b"Amount", b"Am\xffount"))
        code, _ = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("cannot read", self.stderr)

    def test_exact_needs_the_whole_value(self):
        code, out = self.run_main("--find", "amount", "--exact")
        self.assertEqual(code, 0)
        self.assertIn("540,360", out)
        code, _ = self.run_main("--find", "amou", "--exact")
        self.assertEqual(code, 1)

    def test_several_matches_are_reported(self):
        self.dump.write_text(LIST_DUMP, encoding="utf-8")
        code, out = self.run_main("--find", "more")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 3)
        self.assertIn("3 nodes match", self.stderr)
        code, out = self.run_main("--find", "more", "--exact")
        self.assertEqual(len(out.splitlines()), 2)
        self.assertIn("2 nodes match", self.stderr)
        code, _ = self.run_main("--find", "about delivery")
        self.assertEqual(self.stderr, "")


def screen(*labels):
    rows = "\n".join(
        f'    <node index="{i}" text="{label}" resource-id="" class="android.widget.TextView" '
        f'content-desc="" clickable="true" bounds="[0,{100 * i}][1080,{100 * i + 90}]" />'
        for i, label in enumerate(labels)
    )
    return (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>\n<hierarchy rotation=\"0\">\n"
        f"  <node index=\"0\" text=\"\" class=\"android.widget.FrameLayout\" bounds=\"[0,0][1080,2400]\">\n{rows}\n  </node>\n</hierarchy>\n"
    )


LIST_DUMP = screen("More", "More", "More about delivery")


class FakeDevice:
    def __init__(self, screens, failing=(), left_over=None, rm_failing=(), cut_dumps=(), broken_pulls=()):
        self.screens = list(screens)
        self.failing = set(failing)
        self.rm_failing = set(rm_failing)
        self.cut_dumps = set(cut_dumps)
        self.broken_pulls = set(broken_pulls)
        self.file = left_over
        self.dumps = 0
        self.rms = 0
        self.pulls = 0
        self.calls = []
        self.timeouts = []

    def __call__(self, serial, *args, timeout=None):
        self.calls.append(args)
        self.timeouts.append(timeout)
        if args[:2] == ("shell", "rm"):
            attempt = self.rms
            self.rms += 1
            if attempt in self.rm_failing:
                return subprocess.CompletedProcess(args, 1, "", "rm: /sdcard/ui.xml: Read-only file system\n")
            if args == ("shell", "rm", "-f", "/sdcard/ui.xml"):
                self.file = None
        elif args[:3] == ("shell", "uiautomator", "dump"):
            attempt = self.dumps
            self.dumps += 1
            if attempt in self.cut_dumps:
                screen_xml = self.screens[min(attempt, len(self.screens) - 1)]
                self.file = screen_xml[: len(screen_xml) // 2]
                return subprocess.CompletedProcess(args, 124, "", "adb shell uiautomator timed out after 1s")
            if attempt not in self.failing:
                self.file = self.screens[min(attempt, len(self.screens) - 1)]
                return subprocess.CompletedProcess(args, 0, "UI hierchary dumped to: /sdcard/ui.xml\n", "")
            return subprocess.CompletedProcess(args, 0, "ERROR: could not get idle state.\n", "")
        elif args[0] == "pull":
            attempt = self.pulls
            self.pulls += 1
            if self.file is None:
                return subprocess.CompletedProcess(args, 1, "", "adb: error: failed to stat remote object\n")
            if attempt in self.broken_pulls:
                Path(args[2]).write_text(self.file[: len(self.file) // 2], encoding="utf-8")
                return subprocess.CompletedProcess(args, 1, "", "adb: error: connection reset\n")
            Path(args[2]).write_text(self.file, encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, "", "")


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class UiDumpTest(unittest.TestCase):
    def setUp(self):
        self.module = load("ui-dump")
        self.real_adb = self.module.adb
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "ui-3.xml"
        self.clock = Clock()
        self.module.time = self.clock

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, device, *args):
        self.module.adb = device
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(StringIO()) as err:
            code = self.module.main([str(self.out), "--serial", "emulator-5554", *args])
        self.stderr = err.getvalue()
        return code, out.getvalue()

    def test_failed_dump_never_brings_back_the_previous_screen(self):
        self.out.write_text(screen("Screen of an earlier step"), encoding="utf-8")
        device = FakeDevice([screen("Next screen")], failing={0, 1, 2}, left_over=screen("Previous screen"))
        code, _ = self.run_main(device)
        self.assertEqual(code, 2)
        self.assertEqual(device.dumps, 3)
        self.assertFalse(self.out.exists())
        self.assertIn("could not get idle state", self.stderr)
        self.assertIn("failed to stat remote object", self.stderr)

    def test_old_dump_is_deleted_before_every_dump(self):
        device = FakeDevice([screen("A")], failing={0})
        self.run_main(device)
        dumps = [i for i, call in enumerate(device.calls) if call[:3] == ("shell", "uiautomator", "dump")]
        self.assertEqual(len(dumps), 2)
        for i in dumps:
            self.assertEqual(device.calls[i - 1], ("shell", "rm", "-f", "/sdcard/ui.xml"))

    def test_a_failed_dump_is_retried(self):
        device = FakeDevice([screen("Ready")], failing={0})
        code, _ = self.run_main(device)
        self.assertEqual(code, 0)
        self.assertIn("Ready", self.out.read_text(encoding="utf-8"))
        self.assertEqual(device.dumps, 2)
        self.assertEqual(set(device.timeouts), {30.0})

    def test_a_failed_rm_fails_the_attempt(self):
        device = FakeDevice([screen("Ready")], left_over=screen("Previous screen"), rm_failing={0})
        code, _ = self.run_main(device)
        self.assertEqual(code, 0)
        self.assertEqual((device.rms, device.dumps), (2, 1))
        self.assertIn("Ready", self.out.read_text(encoding="utf-8"))

    def test_rm_failing_every_time_names_the_step(self):
        device = FakeDevice([screen("Ready")], left_over=screen("Previous screen"), rm_failing={0, 1, 2})
        code, _ = self.run_main(device)
        self.assertEqual(code, 2)
        self.assertEqual(device.dumps, 0)
        self.assertFalse(self.out.exists())
        self.assertIn("rm of the old dump", self.stderr)
        self.assertIn("Read-only file system", self.stderr)

    def test_until_waits_for_the_node_and_prints_it(self):
        device = FakeDevice([screen("Loading"), screen("Loading"), screen("Transfer sent", "Done")])
        code, out = self.run_main(device, "--until", "done", "--timeout", "10")
        self.assertEqual(code, 0)
        self.assertEqual(device.dumps, 3)
        self.assertIn('text="Done"', out)
        self.assertEqual(self.clock.sleeps, [1, 1])

    def test_until_treats_a_failed_dump_as_not_yet(self):
        device = FakeDevice([screen("Loading"), screen("Loading"), screen("Done")], failing={0, 1})
        code, out = self.run_main(device, "--until", "done", "--timeout", "10")
        self.assertEqual(code, 0)
        self.assertEqual(device.dumps, 3)
        self.assertIn('text="Done"', out)

    def test_gone_treats_a_failed_dump_as_not_yet(self):
        device = FakeDevice([screen("Loading"), screen("Amount")], failing={0})
        code, _ = self.run_main(device, "--gone", "loading", "--timeout", "10")
        self.assertEqual(code, 0)
        self.assertEqual(device.dumps, 2)

    def test_until_times_out_and_keeps_the_last_dump(self):
        device = FakeDevice([screen("Loading")])
        code, _ = self.run_main(device, "--until", "Done", "--timeout", "3")
        self.assertEqual(code, 1)
        self.assertEqual(device.dumps, 3)
        self.assertIn("did not appear", self.stderr)
        self.assertIn("Loading", self.out.read_text(encoding="utf-8"))

    def test_last_good_dump_stays_when_later_attempts_fail(self):
        device = FakeDevice([screen("Loading")], failing={1, 2})
        code, _ = self.run_main(device, "--until", "Done", "--timeout", "3")
        self.assertEqual(code, 1)
        self.assertIn("Loading", self.out.read_text(encoding="utf-8"))
        self.assertIn("the last attempt failed", self.stderr)

    def test_until_with_no_dump_at_all_exits_2_at_the_timeout(self):
        device = FakeDevice([screen("Done")], failing=set(range(100)))
        code, _ = self.run_main(device, "--until", "Done", "--timeout", "3")
        self.assertEqual(code, 2)
        self.assertEqual(device.dumps, 3)
        self.assertEqual(self.clock.now, 3)
        self.assertIn("no dump from the device within 3s", self.stderr)

    def test_gone_waits_for_the_loader_to_disappear(self):
        device = FakeDevice([screen("Loading"), screen("Amount")])
        code, _ = self.run_main(device, "--gone", "loading")
        self.assertEqual(code, 0)
        self.assertEqual(device.dumps, 2)

    def test_gone_times_out_while_the_loader_stays(self):
        device = FakeDevice([screen("Loading")])
        code, _ = self.run_main(device, "--gone", "loading", "--timeout", "3")
        self.assertEqual(code, 1)
        self.assertEqual(device.dumps, 3)
        self.assertIn("is still on screen", self.stderr)

    def test_exact_applies_to_until(self):
        device = FakeDevice([screen("More about delivery"), screen("More")])
        code, out = self.run_main(device, "--until", "more", "--exact", "--timeout", "5")
        self.assertEqual(code, 0)
        self.assertEqual(device.dumps, 2)
        self.assertIn('text="More"', out)
        self.assertNotIn("delivery", out)

    def test_unreadable_dump_exits_2(self):
        device = FakeDevice(["<hierarchy><node"])
        code, _ = self.run_main(device, "--until", "Done")
        self.assertEqual(code, 2)
        self.assertIn("cannot read", self.stderr)

    def test_pause_and_adb_calls_never_run_past_the_deadline(self):
        device = FakeDevice([screen("Loading")])
        code, _ = self.run_main(device, "--until", "Done", "--timeout", "2.5")
        self.assertEqual(code, 1)
        self.assertEqual(self.clock.sleeps, [1, 1, 0.5])
        self.assertEqual(device.dumps, 3)
        self.assertEqual(device.timeouts, [2.5] * 3 + [1.5] * 3 + [1.0] * 3)

    def test_a_pull_that_fails_halfway_leaves_no_file(self):
        device = FakeDevice([screen("Ready")], broken_pulls={0, 1, 2})
        code, _ = self.run_main(device)
        self.assertEqual(code, 2)
        self.assertEqual(device.pulls, 3)
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.out.parent.iterdir()), [])
        self.assertIn("connection reset", self.stderr)

    def test_a_pull_that_fails_halfway_is_retried(self):
        device = FakeDevice([screen("Ready")], broken_pulls={0})
        code, _ = self.run_main(device)
        self.assertEqual(code, 0)
        self.assertEqual(device.pulls, 2)
        self.assertIn("</hierarchy>", self.out.read_text(encoding="utf-8"))
        self.assertEqual(list(self.out.parent.iterdir()), [self.out])

    def test_a_dump_cut_at_its_timeout_is_not_pulled(self):
        device = FakeDevice([screen("Done")], cut_dumps={0})
        code, out = self.run_main(device, "--until", "Done", "--timeout", "5")
        self.assertEqual(code, 0)
        self.assertEqual((device.dumps, device.pulls), (2, 1))
        self.assertIn('text="Done"', out)

    def test_a_dump_that_exits_non_zero_names_the_step(self):
        device = FakeDevice([screen("Ready")], cut_dumps={0, 1, 2})
        code, _ = self.run_main(device)
        self.assertEqual(code, 2)
        self.assertEqual(device.pulls, 0)
        self.assertIn("uiautomator dump failed", self.stderr)
        self.assertIn("timed out", self.stderr)

    def test_missing_adb_while_waiting_exits_2_without_a_traceback(self):
        with mock.patch.object(self.module.subprocess, "run", side_effect=FileNotFoundError(2, "No such file", "adb")):
            code, _ = self.run_main(self.real_adb, "--until", "Done", "--timeout", "3")
        self.assertEqual(code, 2)
        self.assertIn("cannot run adb", self.stderr)

    def test_missing_adb_exits_2_without_a_traceback(self):
        with mock.patch.object(self.module.subprocess, "run", side_effect=FileNotFoundError(2, "No such file", "adb")):
            code, _ = self.run_main(self.real_adb)
        self.assertEqual(code, 2)
        self.assertIn("cannot run adb", self.stderr)

    def test_an_adb_call_that_hangs_is_cut_and_fails_the_attempt(self):
        def hang(command, **kwargs):
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])

        with mock.patch.object(self.module.subprocess, "run", side_effect=hang) as run:
            code, _ = self.run_main(self.real_adb, "--until", "Done", "--timeout", "5")
        self.assertEqual(code, 2)
        self.assertEqual(run.call_args_list[0].kwargs["timeout"], 5)
        self.assertIn("timed out after", self.stderr)


class LogMaskTest(unittest.TestCase):
    def setUp(self):
        self.module = load("log-mask")

    def run_main(self, data):
        out = StringIO()
        code = self.module.main(stdin=iter(data.encode("utf-8").splitlines(keepends=True)), stdout=out)
        return code, out.getvalue()

    def mask(self, line):
        return self.module.mask_line(line)

    def test_every_line_stays_and_endings_are_kept(self):
        data = "a: 1\r\nAuthorization: Bearer x\r\n\nlast"
        code, out = self.run_main(data)
        self.assertEqual(code, 0)
        self.assertEqual(out, "a: 1\r\nAuthorization: ***\r\n\nlast")

    def test_credential_headers_are_masked_to_the_end_of_the_line(self):
        prefix = "12-10 18:41:07.123  1234  5678 I OkHttp  : "
        self.assertEqual(self.mask(prefix + "Authorization: Bearer abc.def"), prefix + "Authorization: ***")
        self.assertEqual(self.mask("Cookie: SESSION=abcd; theme=dark"), "Cookie: ***")
        self.assertEqual(self.mask("Set-Cookie: sid=1; Path=/"), "Set-Cookie: ***")
        self.assertEqual(self.mask("X-Api-Key: k-123"), "X-Api-Key: ***")
        self.assertEqual(self.mask("Content-Type: application/json"), "Content-Type: application/json")

    def test_headers_after_a_tag_of_eight_or_more_characters(self):
        threadtime = "12-11 10:00:00.000  1234  5678 D "
        for tag, header in (
            ("HttpLogging", "Cookie: JSESSIONID=abc"),
            ("Retrofit", "Set-Cookie: SID=abc; Path=/"),
            ("HttpLogging", "Authorization: Basic dXNlcjpwYXNz"),
            ("HttpLogging", "X-Api-Key: k3y"),
        ):
            name = header.split(":")[0]
            self.assertEqual(self.mask(f"{threadtime}{tag}: {header}"), f"{threadtime}{tag}: {name}: ***")
        self.assertEqual(self.mask("D/HttpLogging( 1234): Cookie: a=b"), "D/HttpLogging( 1234): Cookie: ***")
        self.assertEqual(self.mask("12-11 10:00:00.000 D/Retrofit: X-Api-Key: k"), "12-11 10:00:00.000 D/Retrofit: X-Api-Key: ***")

    def test_every_header_in_the_message_is_checked(self):
        self.assertEqual(
            self.mask("headers: Content-Type: application/json, Authorization: Bearer x"),
            "headers: Content-Type: application/json, Authorization: ***",
        )

    def test_a_tag_named_like_a_credential_masks_nothing_by_itself(self):
        for line in (
            "12-11 10:00:00.000  1234  5678 D AuthInterceptor: --> GET https://host/api/v1/profile",
            "D/AuthInterceptor( 1234): --> GET https://host/api/v1/profile",
            "12-11 10:00:00.000 D/AuthInterceptor: --> GET https://host/api/v1/profile",
        ):
            self.assertEqual(self.mask(line), line)

    def test_lines_that_explain_a_failure_stay_readable(self):
        for line in (
            '{"error":"invalid_token","error_description":"Token expired"}',
            "<-- 401 Unauthorized https://host/api/v1/token (35ms)",
            "--> POST https://host/api/v1/session",
            '{"errorCode":"OTP_INVALID","code":401,"message":"Wrong code"}',
            "--> POST https://host/api/counterparty-transfer-details-request-v2",
        ):
            self.assertEqual(self.mask(line), line)

    def test_json_fields_named_like_credentials(self):
        self.assertEqual(
            self.mask('{"accessToken":"x1","refresh_token":"y2","userName":"Ann","sessionId":42}'),
            '{"accessToken":"***","refresh_token":"***","userName":"Ann","sessionId":***}',
        )
        self.assertEqual(self.mask('{"password" : "p@ss w"}'), '{"password" : "***"}')
        self.assertEqual(self.mask('{\\"pin\\":\\"1234\\"}'), '{\\"pin\\":\\"***\\"}')
        self.assertEqual(self.mask('{"shipping":"pickup"}'), '{"shipping":"pickup"}')
        self.assertEqual(self.mask('{"sid":"s1","privateKey":"k1","side":"left"}'), '{"sid":"***","privateKey":"***","side":"left"}')
        self.assertEqual(self.mask('{"csrftoken":"c1","usersecret":"s1"}'), '{"csrftoken":"***","usersecret":"***"}')

    def test_json_fields_nested_under_other_names(self):
        self.assertEqual(self.mask('{"data":{"access_token":"opaqueAcc1"}}'), '{"data":{"access_token":"***"}}')
        self.assertEqual(
            self.mask('{\\"data\\":{\\"pin\\":\\"1 2\\\\\\"3\\"}}'), '{\\"data\\":{\\"pin\\":\\"***\\"}}'
        )

    def test_json_string_values_keep_their_escapes(self):
        self.assertEqual(self.mask('{"password":"a\\"b c","user":"ann"}'), '{"password":"***","user":"ann"}')
        self.assertEqual(self.mask('{"password":"a\\\\","user":"ann"}'), '{"password":"***","user":"ann"}')
        self.assertEqual(
            self.mask('{\\"pin\\":\\"1\\\\\\\\\\",\\"user\\":\\"ann\\"}'), '{\\"pin\\":\\"***\\",\\"user\\":\\"ann\\"}'
        )

    def test_json_objects_and_arrays_under_a_credential_name(self):
        self.assertEqual(self.mask('{"token":["abc","def"],"next":1}'), '{"token":***,"next":1}')
        self.assertEqual(
            self.mask('{"session":{"id":"s1","user":{"name":"} ]"}},"ok":true}'), '{"session":***,"ok":true}'
        )
        self.assertEqual(self.mask('{"token":{"a":"b}"'), '{"token":***')

    def test_pairs_and_the_code_of_a_query_string(self):
        self.assertEqual(
            self.mask("GET https://host/oauth/authorize?code=abc123&state=xyz"),
            "GET https://host/oauth/authorize?code=***&state=xyz",
        )
        self.assertEqual(self.mask("otp=123456&pin=1234&amount=100"), "otp=***&pin=***&amount=100")
        self.assertEqual(self.mask("retry code=7"), "retry code=7")
        self.assertEqual(self.mask("token=&state=1"), "token=&state=1")
        self.assertEqual(self.mask("set JSESSIONID=abc; theme=dark"), "set JSESSIONID=***; theme=dark")

    def test_quoted_pair_values_are_masked_whole(self):
        self.assertEqual(self.mask('password="hunter2xyz" next'), 'password="***" next')
        self.assertEqual(self.mask("password='hunter 2' next"), "password='***' next")
        self.assertEqual(self.mask('User(name=Ann, token="a\\"b")'), 'User(name=Ann, token="***")')
        self.assertEqual(self.mask("Creds(token=abc, user=ann)"), "Creds(token=***, user=ann)")
        self.assertEqual(self.mask('msg="token=abc"'), 'msg="token=***"')

    def test_a_query_inside_another_value_is_checked_pair_by_pair(self):
        self.assertEqual(self.mask("url=https://h.invalid/cb?code=abc123"), "url=https://h.invalid/cb?code=***")
        self.assertEqual(
            self.mask('redirect url="https://h.invalid/cb?state=1&code=abc123"'),
            'redirect url="https://h.invalid/cb?state=1&code=***"',
        )

    def test_names_split_into_parts_are_credentials(self):
        for name in ("passWord", "pass_word", "Pass-Word", "passWd", "pass_w_d", "passWordHash"):
            self.assertEqual(self.mask('{"%s":"hunter2"}' % name), '{"%s":"***"}' % name)
        self.assertEqual(self.mask("passWord=hunter2 next"), "passWord=*** next")
        self.assertEqual(self.mask('{"keyWord":"kotlin","compassHeading":"N"}'), '{"keyWord":"kotlin","compassHeading":"N"}')

    def test_an_unquoted_credential_value_runs_to_the_separator(self):
        self.assertEqual(self.mask("password=Abc#123x"), "password=***")
        self.assertEqual(self.mask("?password=P@ss)w0rd&user=a"), "?password=***&user=a")
        self.assertEqual(self.mask("pin=12#34 next"), "pin=*** next")
        self.assertEqual(self.mask("token=abc}def"), "token=***")
        self.assertEqual(self.mask("token=abc]def"), "token=***")
        self.assertEqual(self.mask("password=abc) next"), "password=*** next")

    def test_a_closing_bracket_stays_when_it_was_opened_before_the_value(self):
        self.assertEqual(self.mask("Creds(user=ann, token=abc)"), "Creds(user=ann, token=***)")
        self.assertEqual(self.mask("[otp=1234] {pin=12)3}"), "[otp=***] {pin=***}")
        self.assertEqual(self.mask("call(a) token=abc)"), "call(a) token=***")
        self.assertEqual(self.mask("Wrap(Creds(token=abc)))"), "Wrap(Creds(token=***))")
        self.assertEqual(self.mask("Creds(password=a(b))"), "Creds(password=***)")
        self.assertEqual(self.mask("Creds(token=)"), "Creds(token=)")
        self.assertEqual(self.mask("done) Creds(token=abc)"), "done) Creds(token=***)")
        self.assertEqual(self.mask("Login(password=p@ss)w0rd, otp=1234)"), "Login(password=***, otp=***)")

    def test_headers_dumped_from_a_map(self):
        self.assertEqual(self.mask("{authorization=[Bearer x1]}"), "{authorization=***}")
        self.assertEqual(
            self.mask("headers={Authorization=Bearer abc.def-1, Accept=*/*}"), "headers={Authorization=***, Accept=*/*}"
        )
        self.assertEqual(self.mask("{authorization=[Basic dXNlcjpwYXNz], accept=[*/*]}"), "{authorization=***, accept=[*/*]}")
        self.assertEqual(self.mask("authorization=basic\tdXNl next"), "authorization=*** next")
        self.assertEqual(self.mask('authorization=Bearer "a b" next'), "authorization=*** next")
        self.assertEqual(self.mask("authorization=Bearer , next"), "authorization=*** , next")
        self.assertEqual(self.mask("token=abc def"), "token=*** def")

    def test_every_authorization_scheme_masks_the_word_after_it(self):
        for scheme in ("Bearer", "Basic", "Digest", "Negotiate", "NTLM", "Token", "MAC", "token", "NEGOTIATE"):
            with self.subTest(scheme=scheme):
                self.assertEqual(self.mask("{authorization=[%s abc123]}" % scheme), "{authorization=***}")
                self.assertEqual(self.mask("authorization=%s abc123 next" % scheme), "authorization=*** next")
        self.assertEqual(self.mask("authorization=Tokens abc123 next"), "authorization=*** abc123 next")

    def test_a_quoted_value_after_a_scheme_is_masked_whole(self):
        self.assertEqual(self.mask("authorization=Basic 'dXNl cjpw' next"), "authorization=*** next")
        self.assertEqual(self.mask('authorization=Token "a b" next'), "authorization=*** next")
        self.assertEqual(self.mask("{authorization=[Bearer 'a b'], accept=[*/*]}"), "{authorization=***, accept=[*/*]}")
        self.assertEqual(self.mask("authorization=Basic 'dXNl cjpw"), "authorization=***")

    def test_parameters_after_a_scheme_are_masked_with_it(self):
        self.assertEqual(
            self.mask('{authorization=[Digest username="ann", realm="r", nonce="n1", response="6629fae4"], accept=[*/*]}'),
            "{authorization=***, accept=[*/*]}",
        )
        self.assertEqual(
            self.mask('{authorization=[MAC id="h480djs93hd8", ts="1336363200", mac="bhCQXTVyfj5c="]}'),
            "{authorization=***}",
        )
        self.assertEqual(
            self.mask('authorization=Digest qop=auth, nc=00000001, response="66a0" next'), "authorization=*** next"
        )
        self.assertEqual(
            self.mask('headers={Authorization=Digest username="ann", response="66a0", Accept=*/*}'),
            "headers={Authorization=***}",
        )
        self.assertEqual(self.mask('{authorization=[Digest username="ann", response="66a0'), "{authorization=***")
        self.assertEqual(self.mask("{authorization=[NTLM TlRMTVNTUAABAAAAB4IIog==]}"), "{authorization=***}")

    def test_digest_and_mac_values_are_masked_whatever_they_hold(self):
        self.assertEqual(self.mask("authorization=MAC id=h480, ts=13, mac=bhCQ/XTVyfj5c="), "authorization=***")
        self.assertEqual(self.mask('authorization=Digest username="ann", uri=/api/x, response="66a0f"'), "authorization=***")
        self.assertEqual(self.mask("authorization=MAC id=h480, mac=bhCQXTVyfj5c= next"), "authorization=*** next")
        self.assertEqual(self.mask("authorization=Digest username='ann', response='66a0' next"), "authorization=*** next")
        self.assertEqual(self.mask('authorization=digest username="a", response="b"'), "authorization=***")
        self.assertEqual(self.mask("authorization=MAC id=1, mac=ab,cd next"), "authorization=*** next")
        self.assertEqual(
            self.mask('{authorization=[Digest username="ann", uri=/a, response=66a0], accept=[*/*]}'),
            "{authorization=***, accept=[*/*]}",
        )
        self.assertEqual(self.mask("Login(authorization=MAC id=1, mac=p)w) done"), "Login(authorization=***) done")
        self.assertEqual(self.mask("Login(authorization=MAC mac=a(b), id=1) done"), "Login(authorization=***) done")
        self.assertEqual(self.mask("authorization=Digest a=x) next"), "authorization=*** next")
        self.assertEqual(self.mask('authorization=Digest username="a", then more'), "authorization=***, then more")
        self.assertEqual(
            self.mask('authorization=[Digest username="a", response="b"], accept=[*/*]'), "authorization=***, accept=[*/*]"
        )
        self.assertEqual(
            self.mask('authorization=[Digest username="a", nc=01], accept=[*/*]'), "authorization=***, accept=[*/*]"
        )
        self.assertEqual(self.mask("authorization=MAC mac=ab), id=1, ts=2"), "authorization=***")

    def test_only_digest_and_mac_take_a_parameter_list(self):
        self.assertEqual(self.mask("authorization=Bearer ab=c)def123 next"), "authorization=*** next")
        self.assertEqual(self.mask("{authorization=[Token k=v]x9secret]}"), "{authorization=***}")
        self.assertEqual(
            self.mask("authorization=Basic ZGVtbzpzYW1wbGU= pending, code=401"), "authorization=*** pending, code=401"
        )

    def test_a_quoted_parameter_list_after_any_scheme(self):
        self.assertEqual(self.mask('authorization=Token token="abc123", nonce="def456"'), "authorization=***")
        self.assertEqual(
            self.mask('headers={Authorization=Token token="abc123", Accept=*/*}'), "headers={Authorization=***, Accept=*/*}"
        )
        self.assertEqual(self.mask('authorization=Token id="k1", mac="sigvalue"'), "authorization=***")
        self.assertEqual(self.mask('{Authorization=[Token token="abc123"]}'), "{Authorization=***}")
        self.assertEqual(self.mask("authorization=Bearer token='x y' next"), "authorization=*** next")
        self.assertEqual(
            self.mask('authorization=Token token="a", expires=10 next'), "authorization=***, expires=10 next"
        )

    def test_an_unquoted_value_ends_at_a_string_or_a_separator(self):
        self.assertEqual(
            self.mask('{"message":"authorization=Digest nc=01","status":401}'),
            '{"message":"authorization=***","status":401}',
        )
        self.assertEqual(
            self.mask('{\\"message\\":\\"authorization=Digest nc=01\\",\\"status\\":401}'),
            '{\\"message\\":\\"authorization=***\\",\\"status\\":401}',
        )
        for separator in ";&":
            line = "headers={authorization=MAC mac=demo}%sstatus=401" % separator
            self.assertEqual(self.mask(line), "headers={authorization=***}%sstatus=401" % separator)

    def test_a_line_cut_inside_a_map(self):
        self.assertEqual(self.mask("{authorization=MAC mac=ab next"), "{authorization=*** next")
        self.assertEqual(
            self.mask("headers=[Authorization=Digest username=ann, realm=My Realm"), "headers=[Authorization=*** Realm"
        )
        self.assertEqual(self.mask("{authorization=[Digest realm=My Realm, nonce=ab cd"), "{authorization=*** cd")

    def test_parameters_in_escaped_json(self):
        self.assertEqual(
            self.mask('{"h":"authorization=MAC id=\\"k1\\", mac=\\"sigvalue\\"","n":1}'), '{"h":"authorization=***","n":1}'
        )
        self.assertEqual(
            self.mask(r'{\"h\":\"authorization=Digest realm=\\\"a b\\\", response=\\\"66a0\\\"\",\"n\":1}'),
            r'{\"h\":\"authorization=***\",\"n\":1}',
        )
        self.assertEqual(
            self.mask('{"h":"authorization=Token token=\\"a b\\", nonce=\\"cd\\"","n":1}'), '{"h":"authorization=***","n":1}'
        )
        self.assertEqual(self.mask('{"h":"authorization=Bearer \\"a b\\"","n":1}'), '{"h":"authorization=***","n":1}')
        self.assertEqual(self.mask('{"h":"password=\\"a b\\", n=1"}'), '{"h":"password=\\"***\\", n=1"}')

    def test_a_quote_inside_an_unquoted_value(self):
        self.assertEqual(self.mask('{"h":"authorization=MAC response=ab\\"cd9secret"}'), '{"h":"authorization=***"}')
        self.assertEqual(self.mask('authorization=MAC response=ab"cd9secret next'), "authorization=*** next")
        self.assertEqual(self.mask('{"h":"authorization=MAC response=ab"cd9secret","n":1}'), '{"h":"authorization=***","n":1}')
        self.assertEqual(self.mask('authorization=MAC nonce=ab", ext=cd9secret'), "authorization=***")
        self.assertEqual(self.mask('"x" authorization=MAC nonce=ab", ext=cd9secret'), '"x" authorization=***')

    def test_padding_before_the_quote_that_closes_the_string(self):
        for scheme in ("Basic", "Bearer"):
            self.assertEqual(
                self.mask('{"message":"authorization=%s YTo=","status":401}' % scheme),
                '{"message":"authorization=***","status":401}',
            )
            self.assertEqual(
                self.mask(r'{\"message\":\"authorization=%s YTo=\",\"status\":401}' % scheme),
                r'{\"message\":\"authorization=***\",\"status\":401}',
            )
            self.assertEqual(
                self.mask("{'message': 'authorization=%s YTo=', 'status': 401}" % scheme),
                "{'message': 'authorization=***', 'status': 401}",
            )
        self.assertEqual(
            self.mask('{"a":"it\'s","b":"authorization=Basic YTo=","n":1}'), '{"a":"it\'s","b":"authorization=***","n":1}'
        )
        self.assertEqual(self.mask('{"h":"authorization=MAC mac=","n":1}'), '{"h":"authorization=***","n":1}')
        self.assertEqual(self.mask('{"h":"password=","n":1}'), '{"h":"password=","n":1}')
        self.assertEqual(self.mask('5" screen authorization=Token token="abc", nonce="d"'), '5" screen authorization=***')

    def test_words_after_a_list_stay_unless_a_known_parameter_follows(self):
        self.assertEqual(
            self.mask("authorization=Digest nc=01 pending, code=401"), "authorization=*** pending, code=401"
        )
        self.assertEqual(self.mask("authorization=Digest realm=My Realm,Nonce=ab"), "authorization=***")
        self.assertEqual(self.mask("authorization=MAC ext=a b, bodyhash=cd"), "authorization=***")

    def test_a_quote_right_after_the_name_opens_the_value(self):
        self.assertEqual(
            self.mask("Couldn't refresh: LoginRequest(login='ann', password='&Kx92qLm')"),
            "Couldn't refresh: LoginRequest(login='ann', password='***')",
        )
        self.assertEqual(
            self.mask('request "headers={authorization=Digest username="ann", opaque="", response="6629fae4"}" 401'),
            'request "headers={authorization=***}" 401',
        )
        self.assertEqual(
            self.mask('"LoginRequest(login="ann", password=":Kx92qLm")"'), '"LoginRequest(login="ann", password="***")"'
        )
        self.assertEqual(self.mask('"x authorization=Token token=":abc", nonce="&d""'), '"x authorization=***"')
        self.assertEqual(self.mask('"x authorization=Token mac=":abc""'), '"x authorization=***"')
        self.assertEqual(self.mask('"x authorization=Token oauth_token=":abc""'), '"x authorization=***"')
        for name in ("Token key", "Bearer mac", "Bearer oauth_token", "Bearer error"):
            with self.subTest(name=name):
                self.assertEqual(self.mask('"x authorization=%s=" abc""' % name), '"x authorization=***"')
        self.assertEqual(self.mask(r'led: password=\","n":"cd\"'), r'led: password=\"***\"')
        self.assertEqual(self.mask('authorization=Bearer key="a b", n=1'), "authorization=***, n=1")
        self.assertEqual(self.mask('credentials=Login(password="a b") ok'), "credentials=*** ok")

    def test_a_credential_after_a_parameter_list(self):
        self.assertEqual(
            self.mask(
                'headers={Authorization=Digest username="ann", response="66a0", Proxy-Authorization=Basic dXNlcjpwYXNz, Accept=*/*}'
            ),
            "headers={Authorization=***, Proxy-Authorization=***, Accept=*/*}",
        )
        self.assertEqual(self.mask('authorization=Token nonce="a", token="b", id="c"'), "authorization=***")

    def test_a_bracket_of_another_kind_left_open_before_the_pair(self):
        self.assertEqual(
            self.mask("{range=[0, 100), authorization=MAC id=1, mac=abc}, code=401, error=invalid_token"),
            "{range=[0, 100), authorization=***}, code=401, error=invalid_token",
        )
        self.assertEqual(
            self.mask("f(range=[0, 100), authorization=MAC id=1, mac=abc), code=401"),
            "f(range=[0, 100), authorization=***), code=401",
        )
        self.assertEqual(
            self.mask("{msg=[abc, authorization=MAC id=1, mac=abc}, code=401, n=[1]"),
            "{msg=[abc, authorization=***}, code=401, n=[1]",
        )
        self.assertEqual(
            self.mask("[range=(0, 10], authorization=MAC id=1, mac=abc], code=401"),
            "[range=(0, 10], authorization=***], code=401",
        )
        self.assertEqual(self.mask("Login({authorization=MAC ext=demo);region=east, mac=sample"), "Login({authorization=***")
        self.assertEqual(self.mask("Login({authorization=MAC ext=demo);region=cd9secret}) ok"), "Login({authorization=***}) ok")
        self.assertEqual(self.mask("{authorization=MAC ext=demo};region=east, mac=sample}"), "{authorization=***}")

    def test_the_rest_of_the_line_after_a_closing_quote(self):
        self.assertEqual(
            self.mask(r'{"error":"no value for \"token=\".","status":401}'),
            r'{"error":"no value for \"token=\"***\"","status":401}',
        )
        for end in ".!<>":
            self.assertEqual(
                self.mask('no "authorization=Digest nc=01"%s status 401' % end), 'no "authorization=***"%s status 401' % end
            )
        self.assertEqual(
            self.mask('led: authorization=Digest nc=01","status":401,"error":"invalid_token"}'),
            'led: authorization=***","status":401,"error":"invalid_token"}',
        )
        self.assertEqual(
            self.mask('Can\'t parse {"msg":"user\'s authorization=Basic YTo=","status":401}'),
            'Can\'t parse {"msg":"user\'s authorization=***","status":401}',
        )
        self.assertEqual(self.mask('["authorization=Digest nc=01",401]'), '["authorization=***",401]')
        self.assertEqual(self.mask('h="authorization=Digest nc=01";status=401'), 'h="authorization=***";status=401')
        self.assertEqual(self.mask('{"h":"authorization=Basic YTo="}, code=401'), '{"h":"authorization=***"}, code=401')
        self.assertEqual(self.mask('{"h":"token=YTo="}, code=401'), '{"h":"token=***"}, code=401')

    def test_an_escaped_quote_that_is_not_closed_ends_with_its_string(self):
        self.assertEqual(
            self.mask(r'{"msg":"password=\"Kx92","status":401}'), r'{"msg":"password=\"***\"","status":401}'
        )
        self.assertEqual(
            self.mask(r'{"msg":"authorization=MAC mac=\"Kx92","status":401}'), '{"msg":"authorization=***","status":401}'
        )
        self.assertEqual(
            self.mask('{"msg":"password=\\"Kx92\\\\","status":401}'), r'{"msg":"password=\"***\"","status":401}'
        )
        self.assertEqual(self.mask('{"msg":"password=\'Kx92","status":401}'), '{"msg":"password=\'***\'","status":401}')
        self.assertEqual(self.mask("\"Login(password='a\", b')\""), "\"Login(password='***')\"")

    def test_a_quote_inside_a_plain_value(self):
        self.assertEqual(
            self.mask('LoginRequest(user=ann, password=ab"cd9secret)'), "LoginRequest(user=ann, password=***)"
        )
        self.assertEqual(self.mask('{"h":"password=ab","n":1}'), '{"h":"password=***","n":1}')
        self.assertEqual(self.mask("user's authorization=MAC nonce=ab', x=cd9secret"), "user's authorization=***")
        self.assertEqual(
            self.mask('{"h":"authorization=MAC nonce=ab", ext=cd9secret","n":1}'), '{"h":"authorization=***","n":1}'
        )

    def test_every_known_parameter_after_a_value_with_a_space(self):
        for name in (
            "username", "username*", "realm", "nonce", "uri", "response", "algorithm", "cnonce", "opaque", "qop", "nc",
            "userhash", "domain", "stale", "charset", "id", "ts", "ext", "mac", "bodyhash",
        ):
            with self.subTest(name=name):
                self.assertEqual(self.mask("authorization=Digest a=My Realm, %s=66a0f1" % name), "authorization=***")

    def test_a_quote_of_another_escape_level_does_not_close_the_string(self):
        self.assertEqual(
            self.mask(r'{"h":"authorization=MAC nonce=ab\", ext=cd9secret","n":1}'), '{"h":"authorization=***","n":1}'
        )
        self.assertEqual(
            self.mask(r'{"h":"authorization=MAC nonce=ab\", x=cd9secret","n":1}'), '{"h":"authorization=***","n":1}'
        )

    def test_a_run_of_backslashes_takes_linear_time(self):
        start = time.monotonic()
        masked = self.mask("\\" * 4000 + " token=a&" * 100)
        self.assertLess(time.monotonic() - start, 1)
        self.assertEqual(masked, "\\" * 4000 + " token=***&" * 100)

    def test_a_value_with_many_brackets_or_credentials_takes_linear_time(self):
        for line, masked in (
            ('"({' + "token=Digest a=[ " * 94 + ")" * 2400 + "}", '"({token=***'),
            ("token=Digest " * 300, 'token=***'),
        ):
            start = time.monotonic()
            out = self.mask(line)
            self.assertLess(time.monotonic() - start, 1)
            self.assertEqual(out, masked)
        inner = " ".join("pin=a%d" % n for n in range(20))
        self.assertEqual(self.mask("token='%s' ok" % inner), "token='***' ok")
        self.assertEqual(self.mask("token='%s pin=b' ok" % inner), "token='***'")

    def test_an_apostrophe_inside_a_word_does_not_close_a_value(self):
        for line, masked in (
            ("""Session{token='{"access":"aB3x","name":"O'Neil","refresh":"zQ9k"}'}""", "Session{token='***'}"),
            (
                """{"msg":"password='Kx92","status":401,"error":"can't refresh"}""",
                """{"msg":"password='***'","status":401,"error":"can't refresh"}""",
            ),
            (
                r"""{"msg":"Cannot parse session='{\"user\":\"ann\",\"acc","status":401,"error":"invalid_token"}""",
                """{"msg":"Cannot parse session='***'","status":401,"error":"invalid_token"}""",
            ),
            ('"Login(password=\'a", b9secret', '"Login(password=\'***\''),
            ("""{"msg":"session='[","status":401}""", """{"msg":"session='***'"""),
        ):
            with self.subTest(line=line):
                self.assertEqual(self.mask(line), masked)

    def test_a_parameter_after_the_quote_that_would_end_an_unclosed_value(self):
        self.assertEqual(
            self.mask(r'{"msg":"authorization=MAC id=\"k1", mac=cd9secret","status":401}'),
            '{"msg":"authorization=***","status":401}',
        )

    def test_a_scheme_written_twice(self):
        for line, masked in (
            ("credentials=Login(token=Bearer Bearer Kx92qLm)", "credentials=***)"),
            ("Authorization=Bearer Bearer Kx92qLm ok", "Authorization=*** ok"),
            ("authorization=Basic Bearer Token Kx92qLm ok", "authorization=*** ok"),
            ("authorization=MAC Bearer id=1, mac=ab ok", "authorization=*** ok"),
            ("authorization=Bearer Digest id=1, mac=ab ok", "authorization=*** ok"),
            ("authorization=Bearer Bearer", "authorization=***"),
            ("authorization=Basic Basic , x=1", "authorization=*** , x=1"),
            ("password=a)|Bearer Kx92qLm ok", "password=*** ok"),
            ("password=a)|Bearer Bearer Kx92qLm ok", "password=*** ok"),
            ("password=a)|Bearer token=Kx92qLm ok", "password=*** token=*** ok"),
        ):
            with self.subTest(line=line):
                self.assertEqual(self.mask(line), masked)

    def test_json_in_single_quotes(self):
        self.assertEqual(self.mask("""Session{token='{"access":"aB3x","refresh":"zQ9k"}'}"""), "Session{token='***'}")
        self.assertEqual(self.mask("""token='["aB3x","refresh":"zQ9k"]' ok"""), "token='***' ok")
        self.assertEqual(self.mask("""{"m":"x token='a","b":"zQ9k' y"}"""), """{"m":"x token='***' y"}""")
        for value in ('{"access":"aB3x","refresh":"zQ9', '["aB3x","refresh":"zQ9'):
            with self.subTest(value=value):
                self.assertEqual(self.mask("Session{token='" + value), "Session{token='***'")
                self.assertEqual(self.mask('"req token=\'' + value), '"req token=\'***\'')
        self.assertEqual(self.mask("""token='aB3x","refresh":"zQ9k"""), "token='***'")

    def test_a_value_that_takes_in_another_credential_goes_on_to_its_end(self):
        for line, masked in (
            ('request url="https://h/cb?code=", password="Kx92qLm"', 'request url="https://h/cb?code="***"'),
            ('request "cookie=SID=" failed [password="ab cd9zqxw"]', 'request "cookie=***]'),
            ("Header{value='Authorization=Token YWJjZGU=', password='Kx92qLm'}", "Header{value='Authorization=***}"),
            ('u="/a?token=", v="/b?code=", w="/c?pin=", password="Kx92qLm" ok', 'u="/a?token="***"/b?code="***"/c?pin="***" ok'),
            ('u="/a?token=", v="/b?code="Kx 92" ok', 'u="/a?token="***"/b?code="***" ok'),
            ('u="/a?token=", authorization=Basic dXNlcjpwYXNz ok', 'u="/a?token="***"'),
            ('token="/a?pin=", password="ab cd9zqxw" ok', 'token="***" ok'),
            ("credentials=Login(authorization=Basic dXNlcjpwYXNz) ok", "credentials=***) ok"),
            ('token="/cb?code="Kx92qLm" ok', 'token="***" ok'),
            ('u="/a?token=", password=ab"cd9secret ok', 'u="/a?token="***" ok'),
            ('u="/a?token=" "password=Basic dXNlcjpwYXNz ok', 'u="/a?token="***"password=*** ok'),
        ):
            with self.subTest(line=line):
                self.assertEqual(self.mask(line), masked)

    def test_ordinary_fields_after_a_closing_quote(self):
        self.assertEqual(
            self.mask('POST /x "authorization=Basic dXNlcjpwYXNzMTI=", uri=/api/login, code=401 [session="cd9zqxw"]'),
            'POST /x "authorization=***", uri=/api/login, code=401 [session="***"]',
        )
        self.assertEqual(
            self.mask(r'{"msg":"request \"token=abc\", id=42 failed","status":401}'),
            r'{"msg":"request \"token=***\", id=42 failed","status":401}',
        )

    def test_a_space_after_the_name_of_a_credential_in_a_list(self):
        for tail, masked in (("}", "}"), (", Accept=*/*}", ", Accept=*/*}")):
            line = 'headers={Authorization=Digest username="ann", Proxy-Authorization= Basic dXNlcjpwYXNz' + tail
            self.assertEqual(self.mask(line), "headers={Authorization=***}")
        for line, masked in (
            ("authorization=Digest a=1, token= Bearer aB3x ok", "authorization=*** ok"),
            ('authorization=Digest a=1, token= Bearer "ab cd9zqxw" ok', "authorization=*** ok"),
            (
                'headers={Authorization=Digest username="ann", Proxy-Authorization= Digest realm="My Proxy", nonce="n1", '
                'response="cd9secret"}',
                "headers={Authorization=***}",
            ),
            ('authorization=Digest a=1, token= Digest realm="a"b9secret ok', "authorization=*** ok"),
            ("authorization=Digest a=1, token= Digest realm=My Realm, nonce=ab, response=cd ok", "authorization=*** ok"),
        ):
            with self.subTest(line=line):
                self.assertEqual(self.mask(line), masked)

    def test_a_single_quote_left_open_inside_a_json_string(self):
        self.assertEqual(
            self.mask('{"note":"users\' list","msg":"authorization=Digest realm=Users\' Network, nonce=demo","status":401}'),
            '{"note":"users\' list","msg":"authorization=***","status":401}',
        )

    def test_json_stays_json_after_an_odd_quote(self):
        self.assertEqual(
            self.mask(r'{"msg":"5\" screen \"req authorization=Basic zQ12\", code=401","status":401}'),
            r'{"msg":"5\" screen \"req authorization=***\", code=401","status":401}',
        )

    def test_what_ends_a_value(self):
        for line, masked in (
            ('credentials=Login(token=a" ok "b"', 'credentials=***" ok "b"'),
            ('authorization=Digest username="a", token=Basic9, id="c"', "authorization=***"),
            ('"x authorization=Bearer MAC=" abc""', '"x authorization=***"'),
            ("{authorization=MAC ext=demo}&mac=sample}", "{authorization=***}"),
            ("{authorization=MAC ext=demo}&region=east, mac=sample}", "{authorization=***}"),
            ("{authorization=MAC ext=demo}, id=5", "{authorization=***}, id=5"),
            ('("authorization=Basic YTo=") code=401', '("authorization=***") code=401'),
            ('["authorization=Digest nc=01",true]', '["authorization=***",true]'),
            ('["authorization=Digest nc=01",false]', '["authorization=***",false]'),
            ('["authorization=Digest nc=01",null]', '["authorization=***",null]'),
            ('["authorization=MAC id=1",1.5]', '["authorization=***",1.5]'),
            (r'\"x password=\"ab\", n=1', r'\"x password=\"***\", n=1'),
            (r'{"msg":"credentials=Login(password=\"Kx92","status":401}', '{"msg":"credentials=***","status":401}'),
            (r'{"msg":"authorization=Bearer \"Kx92","status":401}', '{"msg":"authorization=***","status":401}'),
            ("authorization=Digest realm=Basic next", "authorization=*** next"),
            (r''''req {"m":"password=\"Kx' 92","n":1}''', r''''req {"m":"password=\"***\"","n":1}'''),
            ("([x, authorization=MAC mac=ab), n=1) ok", "([x, authorization=***), n=1) ok"),
            ('authorization=Digest username="ann", realm=Basic Auth, response=cd9secret', "authorization=***"),
        ):
            with self.subTest(line=line):
                self.assertEqual(self.mask(line), masked)

    def test_generated_lines_keep_no_credential(self):
        rnd = random.Random(8)
        leads = ("", "&", ":", ")", " ", ",", ";", ".", "}", "/", "=")
        before = ("", "Couldn't refresh: ", "can't ", "user's ", '"x" ', '5" screen ', "users' list ", "range=[0, 100), ", "[x, ", ":) ")
        around = (
            "%s", "{%s}", "Login(%s)", "Login({%s})", '"req %s"', "'req %s'", "{x=[%s]}", 'url="/cb?%s"',
        )
        after = (
            ", code=401", ", id=5", ", uri=/api, code=401", "", "; token=zQ4", ', password="zQ5"', ", session='zQ8'",
            ' failed [password="ab zQ7"]', ' [session="zQ6"]',
        )
        names = ("username", "realm", "nonce", "uri", "response", "mac", "id", "ext", "opaque")

        def quoted(quote):
            return quote + rnd.choice(leads) + "zQ" + rnd.choice(("", "=", "/x", "(b)", " zQ2", ")w")) + quote

        def credential():
            quote, kind = rnd.choice("\"'"), rnd.randrange(11)
            if kind == 0:
                return "password=" + quoted(quote)
            if kind == 1:
                return "authorization=Basic " + rnd.choice(("zQ1=", "zQab123=", "zQ12", "zQ1=="))
            if kind == 2:
                return "authorization=Token token=%s, nonce=%s" % (quoted(quote), quoted(quote))
            if kind == 3:
                return rnd.choice(("code", "token", "password", "cookie=SID")) + "="
            if kind == 4:
                return """token='{"access":"zQ3x","refresh":"zQ9k"}'"""
            if kind == 5:
                return "authorization=Token " + rnd.choice(("zQJjZGU=", "zQ1=", "zQ12"))
            if kind == 6:
                return 'Authorization=Digest username="ann", Proxy-Authorization=%sBasic zQNlcjpw' % rnd.choice(("", " "))
            if kind == 7:
                schemes = rnd.choice(("Bearer Bearer", "Bearer Basic", "Basic Token"))
                return "authorization=%s %s" % (schemes, rnd.choice(("zQ1", "zQ12=", '"zQ a"')))
            if kind == 8:
                return """token='{"access":"zQ3x","name":"O'zQil","refresh":"zQ9k"}'"""
            if kind == 9:
                return 'authorization=Digest a=1, token= Digest realm="zQ Proxy", nonce=%s' % rnd.choice(('"zQ"', "zQ1"))
            values = [rnd.choice((quoted(quote), quote * 2, "zQ/x=", "zQ(b)")) for _ in range(3)]
            pairs = ", ".join("%s=%s" % pair for pair in zip(rnd.sample(names, 3), values))
            return "authorization=%s %s" % (rnd.choice(("Digest", "MAC")), pairs)

        for _ in range(6000):
            line = rnd.choice(before) + rnd.choice(around) % credential() + rnd.choice(after)
            depth = rnd.randrange(3)
            for _ in range(depth):
                line = json.dumps({"msg": line, "status": 401}, separators=(",", ":"))
            masked = self.mask(line)
            self.assertNotIn("zQ", masked, line)
            if depth:
                self.assertEqual(json.loads(masked)["status"], 401, line)
            self.assertNotIn("zQ", self.mask(line[: rnd.randrange(len(line))]), line)

    def test_only_the_bracket_of_the_same_kind_ends_a_value(self):
        self.assertEqual(
            self.mask("headers={authorization=MAC ext=demo);region=east, mac=sample}"), "headers={authorization=***}"
        )
        self.assertEqual(
            self.mask("Login({authorization=MAC ext=demo);region=east, mac=sample}) ok"), "Login({authorization=***}) ok"
        )
        self.assertEqual(self.mask("f(a[0], {authorization=MAC mac=ab}, n=1)"), "f(a[0], {authorization=***}, n=1)")
        self.assertEqual(self.mask("{note=:), authorization=MAC mac=ab}"), "{note=:), authorization=***}")

    def test_an_unquoted_value_with_spaces(self):
        self.assertEqual(
            self.mask("authorization=Digest username=ann, realm=My Realm, nonce=abc, response=66a0f1"), "authorization=***"
        )
        self.assertEqual(self.mask("{authorization=[Digest realm=My Realm]}, n=1"), "{authorization=***}, n=1")
        self.assertEqual(self.mask("authorization=MAC mac=a(b c)d next"), "authorization=*** next")
        self.assertEqual(self.mask("authorization=MAC mac=ab next more"), "authorization=*** next more")
        self.assertEqual(
            self.mask('{"h":"{authorization=MAC realm=My Realm}","n":1}'), '{"h":"{authorization=***}","n":1}'
        )
        self.assertEqual(
            self.mask('{\\"h\\":\\"{authorization=MAC realm=My Realm}\\",\\"n\\":1}'),
            '{\\"h\\":\\"{authorization=***}\\",\\"n\\":1}',
        )

    def test_brackets_inside_quotes_do_not_count(self):
        self.assertEqual(self.mask('{authorization=[Bearer "a(b"]}, accept=1'), "{authorization=***}, accept=1")
        self.assertEqual(
            self.mask('{authorization=[Digest username="a(b", response="c"]}, accept=1'), "{authorization=***}, accept=1"
        )
        self.assertEqual(self.mask("{authorization=[Basic 'x[y'], n=1}"), "{authorization=***, n=1}")

    def test_a_header_right_after_a_colon_or_a_quote(self):
        threadtime = "12-14 10:00:00.000  1234  5678 D "
        self.assertEqual(self.mask("headers:Authorization: Basic abc"), "headers:Authorization: ***")
        self.assertEqual(self.mask(threadtime + "Okhttp:Cookie: x"), threadtime + "Okhttp:Cookie: ***")
        self.assertEqual(self.mask('curl -H "Authorization: Basic abc" https://h'), 'curl -H "Authorization: ***')
        self.assertEqual(self.mask("curl -H 'Cookie: a=b' https://h"), "curl -H 'Cookie: ***")
        self.assertEqual(self.mask('curl -H "X-Api-Key: k1" https://h'), 'curl -H "X-Api-Key: ***')
        self.assertEqual(self.mask("said 'sent Token: abc1' twice"), "said 'sent Token: ***")
        self.assertEqual(self.mask("raw: Accept: */*\\nAuthorization: Basic abc"), "raw: Accept: */*\\nAuthorization: ***")

    def test_a_response_code_right_after_the_prefix_stays(self):
        threadtime = "12-14 10:00:00.000  1234  5678 D OkHttp  : "
        for line in (threadtime + "code=401 message=Unauthorized", "code=401 message=Unauthorized"):
            self.assertEqual(self.mask(line), line)
        self.assertEqual(self.mask(threadtime + "?code=abc123"), threadtime + "?code=***")

    def test_diagnostics_named_like_a_credential_stay_readable(self):
        for line in (
            "AuthException: token expired, code=401",
            "E TokenError: refresh failed, status=401",
            '{"message":"Refresh token: expired","status":401}',
            '{\\"message\\":\\"Refresh token: expired\\",\\"status\\":401}',
            '{"message":"Refresh token: expired',
            '{"error":"auth: invalid credentials","status":401}',
            '{"error":"session: not found, retry"}',
            "msg='Token: expired' status=401",
            'msg="auth: failed" status=401',
        ):
            self.assertEqual(self.mask(line), line)
        self.assertEqual(self.mask("AuthExceptionId: abc"), "AuthExceptionId: ***")

    def test_a_header_inside_a_json_string_is_masked_to_the_end_of_that_string(self):
        self.assertEqual(
            self.mask('{"h":"Authorization: Basic abc","status":401}'), '{"h":"Authorization: ***","status":401}'
        )
        self.assertEqual(
            self.mask('{"h":"Accept: */*, Cookie: a=b","n":1}'), '{"h":"Accept: */*, Cookie: ***","n":1}'
        )
        self.assertEqual(self.mask('{"h":"sent Authorization: Basic abc","n":1}'), '{"h":"sent Authorization: ***","n":1}')
        self.assertEqual(self.mask('{"h":"X-Api-Key: k1","n":1}'), '{"h":"X-Api-Key: ***","n":1}')
        self.assertEqual(
            self.mask('{"raw":"Accept: */*\\r\\nAuthorization: Basic abc","n":1}'),
            '{"raw":"Accept: */*\\r\\nAuthorization: ***","n":1}',
        )
        self.assertEqual(
            self.mask('{"raw":"Accept: */*\\nCookie: a=b","n":1}'), '{"raw":"Accept: */*\\nCookie: ***","n":1}'
        )
        self.assertEqual(
            self.mask('{\\"h\\":\\"Authorization: Basic abc\\",\\"n\\":1}'), '{\\"h\\":\\"Authorization: ***\\",\\"n\\":1}'
        )
        self.assertEqual(
            self.mask('{"body":"{\\"h\\":\\"Cookie: a=b\\",\\"n\\":1}","ok":true}'),
            '{"body":"{\\"h\\":\\"Cookie: ***\\",\\"n\\":1}","ok":true}',
        )
        self.assertEqual(
            self.mask('{"a":"Cookie: a=b","b":"Authorization: Basic abc"}'),
            '{"a":"Cookie: ***","b":"Authorization: ***"}',
        )
        self.assertEqual(self.mask('{"h":"Authorization: Basic ab'), '{"h":"Authorization: ***')
        self.assertEqual(self.mask('{"h":"Cookie: a=b; Authorization: Basic x","n":1}'), '{"h":"Cookie: ***","n":1}')
        self.assertEqual(self.mask('{"a":"b"} Authorization: Basic abc'), '{"a":"b"} Authorization: ***')

    def test_an_escaped_line_break_or_tab_before_a_json_value(self):
        self.assertEqual(self.mask('"{\\"password\\":\\t\\"sample\\"}"'), '"{\\"password\\":\\t\\"***\\"}"')
        self.assertEqual(self.mask('"{\\"password\\"\\n:\\r\\n\\"sample\\"}"'), '"{\\"password\\"\\n:\\r\\n\\"***\\"}"')

    def test_a_string_cut_before_its_closing_quote_is_masked_to_the_end(self):
        self.assertEqual(self.mask('{"password":"abc def'), '{"password":"***"')
        self.assertEqual(self.mask('{\\"password\\":\\"abc def'), '{\\"password\\":\\"***\\"')
        self.assertEqual(self.mask("password='abc def"), "password='***'")
        self.assertEqual(self.mask('password="abc def'), 'password="***"')

    def test_an_object_under_a_credential_name_in_escaped_json(self):
        self.assertEqual(
            self.mask('{\\"token\\":{\\"a\\":\\"x}y\\",\\"b\\":\\"v\\"},\\"next\\":1}'), '{\\"token\\":***,\\"next\\":1}'
        )

    def test_bearer_and_jwt_anywhere(self):
        self.assertEqual(self.mask("sent bearer abc.def-1 to the server"), "sent bearer *** to the server")
        self.assertEqual(self.mask("t eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig end"), "t *** end")

    def test_long_random_strings_and_digit_runs(self):
        self.assertEqual(self.mask("Ab3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3z"), "***")
        self.assertEqual(self.mask("id 0f8c2a9e4b7d4c1e9a3f5b6d7e8f9a0b"), "id ***")
        self.assertEqual(self.mask("card 4400 4300 1234 5678 ok"), "card *** ok")
        self.assertEqual(self.mask('{"number":"4400430012345678"}'), '{"number":"***"}')
        self.assertEqual(self.mask("national id 990101300123."), "national id ***.")

    def test_ids_amounts_and_masked_cards_stay(self):
        for line in (
            "id 123e4567-e89b-12d3-a456-426614174000",
            '{"amount":1500.25,"count":12345}',
            '{"cardMask":"4400 43** **** 5678"}',
            "12-10 18:41:07.123  1234  5678 I OkHttp  : <-- 200 OK",
        ):
            self.assertEqual(self.mask(line), line)

    def test_invalid_utf8_does_not_stop_the_stream(self):
        out = StringIO()
        code = self.module.main(stdin=iter([b"bad \xff byte\n", b"token=abc\n"]), stdout=out)
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), "bad \ufffd byte\ntoken=***\n")


FAILED_LOG = """> Task :app:compileDebugKotlin FAILED
e: file:///src/app/src/main/java/com/example/Foo.kt:42:13 Unresolved reference: bar

FAILURE: Build failed with an exception.

* What went wrong:
Execution failed for task ':app:compileDebugKotlin'.
> Compilation error. See log for more details

* Try:
> Run with --stacktrace option to get the stack trace.

BUILD FAILED in 12s
"""

TEST_LOG = """> Task :core:testDebugUnitTest

com.example.FooTest > returns empty list when nothing stored FAILED
    org.opentest4j.AssertionFailedError at FooTest.kt:31

> Task :core:testDebugUnitTest FAILED

BUILD FAILED in 40s
"""


JAVA_LOG = """> Task :legacy:compileDebugJavaWithJavac FAILED
C:\\Users\\Dev\\My Projects\\legacy\\src\\main\\java\\com\\example\\Bar.java:17: error: cannot find symbol
        baz();
        ^

BUILD FAILED in 8s
"""


class GradleSummaryTest(unittest.TestCase):
    def setUp(self):
        self.module = load("gradle-summary")
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "gradle.log"

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, text, newline="\n"):
        self.log.write_bytes(text.replace("\n", newline).encode("utf-8"))
        out = StringIO()
        with redirect_stdout(out):
            code = self.module.main([str(self.log)])
        return code, out.getvalue()

    def test_success(self):
        code, out = self.run_main("> Task :app:assembleDebug\n\nBUILD SUCCESSFUL in 1m 3s\n57 actionable tasks\n")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("BUILD SUCCESSFUL in 1m 3s"))

    def test_compile_failure_names_task_error_and_reason(self):
        code, out = self.run_main(FAILED_LOG)
        self.assertEqual(code, 1)
        self.assertIn(":app:compileDebugKotlin", out)
        self.assertIn("Foo.kt:42:13 Unresolved reference: bar", out)
        self.assertIn("Execution failed for task ':app:compileDebugKotlin'.", out)
        self.assertNotIn("--stacktrace", out)

    def test_failed_test_is_listed(self):
        code, out = self.run_main(TEST_LOG)
        self.assertEqual(code, 1)
        self.assertIn("com.example.FooTest > returns empty list when nothing stored", out)
        self.assertIn(":core:testDebugUnitTest", out)

    def test_crlf_log_from_windows(self):
        code, out = self.run_main(FAILED_LOG, newline="\r\n")
        self.assertEqual(code, 1)
        self.assertIn("Foo.kt:42:13", out)

    def test_no_result_line_exits_2(self):
        code, out = self.run_main("> Task :app:preBuild UP-TO-DATE\n")
        self.assertEqual(code, 2)
        self.assertIn("no BUILD result line", out)

    def test_last_result_wins_in_an_appended_log(self):
        code, _ = self.run_main(FAILED_LOG + "\nBUILD SUCCESSFUL in 9s\n")
        self.assertEqual(code, 0)

    def test_java_error_with_spaces_in_the_path(self):
        code, out = self.run_main(JAVA_LOG)
        self.assertEqual(code, 1)
        self.assertIn("My Projects\\legacy\\src\\main\\java\\com\\example\\Bar.java:17: error: cannot find symbol", out)

    def test_compiler_errors_keep_the_order_of_the_log(self):
        log = "e: file:///a/A.kt:1:1 first\n/src/B.java:2: error: second\ne: file:///a/C.kt:3:1 third\nBUILD FAILED in 1s\n"
        _, out = self.run_main(log)
        self.assertLess(out.index("first"), out.index("second"))
        self.assertLess(out.index("second"), out.index("third"))

    def test_unreadable_log_exits_2(self):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.module.main([str(Path(self.tmp.name) / "missing.log")])
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err.getvalue())


if __name__ == "__main__":
    unittest.main()
