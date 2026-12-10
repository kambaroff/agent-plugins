#!/usr/bin/env python3
"""Mask credentials in log lines from stdin, keeping every line.

Usage:
    adb logcat ... | log-mask.py

No line is dropped: the line that explains a failure (`{"error":"invalid_token"}`,
`<-- 401 ... /token`, a request to `/session`) stays readable. Only values are
replaced with `***`:

- a header whose name is a credential (`Authorization: Bearer ...`, `Cookie: ...`,
  `Set-Cookie: ...`, `X-Api-Key: ...`): the rest of the line;
- a JSON field or a `name=value` pair whose name is a credential (`token`,
  `access_token`, `refreshToken`, `password`, `secret`, `session`, `otp`, `pin`,
  `api_key`, `signature`, ...), and `code` in a query string;
- `Bearer <value>` anywhere;
- by shape: a JWT, a long random-looking string (32 or more letters, digits and
  `+=_-` with upper and lower case and a digit, or 32 or more hex digits), and a
  run of 12 to 19 digits, grouped by four or not (card numbers, national ids,
  also millisecond timestamps).

Masking goes by name and by shape: a credential under an unexpected name, or a
short one, passes through. Exit code 0; 2 when stdin cannot be read.
"""
import re
import sys

SECRET_WORDS = {
    "authorization", "auth", "bearer", "cookie", "cookies", "token", "tokens", "jwt", "password",
    "passwd", "pwd", "passcode", "secret", "session", "sessionid", "otp", "pin", "cvv", "cvc", "pan",
    "apikey", "signature", "credential", "credentials", "privatekey",
}
SECRET_SUFFIXES = ("token", "secret", "password", "passwd", "session", "cookie")

HEADER = re.compile(r"(?P<pre>(?:^|(?<=[\s:]))(?P<name>[A-Za-z][A-Za-z0-9-]{0,63}):[ \t]+)(?P<value>\S.*)$")
JSON_FIELD = re.compile(
    r'(?P<pre>(?P<q>\\?")(?P<name>[A-Za-z_][A-Za-z0-9_.-]{0,63})(?P=q)\s*:\s*)'
    r'(?P<value>(?P=q)(?:(?!(?P=q)).)*(?P=q)|[^,}\]\s]+)'
)
PAIR = re.compile(r"(?P<pre>(?P<sep>^|[?&;,\s])(?P<name>[A-Za-z_][A-Za-z0-9_.-]{0,63})=)(?P<value>[^&;,\s\"'<>]*)")
BEARER = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+")
JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*")
LONG = re.compile(r"(?<![A-Za-z0-9+=_-])[A-Za-z0-9+=_-]{32,}(?![A-Za-z0-9+=_-])")
DIGITS = re.compile(r"(?<![\w.-])(?:\d{12,19}|\d{4}(?:[ -]\d{4}){2}[ -]\d{1,7})(?![\w-]|\.\d)")
MASK = "***"


def words(name):
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return [w.lower() for w in re.split(r"[^A-Za-z0-9]+", spaced) if w]


def secret_name(name):
    parts = words(name)
    if not parts:
        return False
    if "".join(parts) in SECRET_WORDS:
        return True
    if any(p in SECRET_WORDS or p.endswith(SECRET_SUFFIXES) for p in parts):
        return True
    return any(a + b in SECRET_WORDS for a, b in zip(parts, parts[1:]))


def random_looking(token):
    if re.fullmatch(r"[0-9a-fA-F]+", token):
        return bool(re.search(r"\d", token)) and bool(re.search(r"[a-fA-F]", token))
    return bool(re.search(r"[a-z]", token) and re.search(r"[A-Z]", token) and re.search(r"\d", token))


def mask_header(match):
    if secret_name(match.group("name")):
        return match.group("pre") + MASK
    return match.group(0)


def mask_json(match):
    if not secret_name(match.group("name")):
        return match.group(0)
    value, quote = match.group("value"), match.group("q")
    if value.startswith(quote) and len(value) >= 2 * len(quote):
        return match.group("pre") + quote + MASK + quote
    return match.group("pre") + MASK


def mask_pair(match):
    name, sep = match.group("name"), match.group("sep")
    if not match.group("value"):
        return match.group(0)
    if secret_name(name) or (name.lower() == "code" and sep in "?&"):
        return match.group("pre") + MASK
    return match.group(0)


def mask_long(match):
    return MASK if random_looking(match.group(0)) else match.group(0)


def mask_line(line):
    line = HEADER.sub(mask_header, line, count=1)
    line = JSON_FIELD.sub(mask_json, line)
    line = PAIR.sub(mask_pair, line)
    line = BEARER.sub(lambda m: m.group(1) + " " + MASK, line)
    line = JWT.sub(MASK, line)
    line = LONG.sub(mask_long, line)
    return DIGITS.sub(MASK, line)


def main(stdin=None, stdout=None):
    stdin = stdin if stdin is not None else sys.stdin.buffer
    stdout = stdout if stdout is not None else sys.stdout
    reconfigure = getattr(stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(encoding="utf-8", errors="replace")
    try:
        for raw in stdin:
            line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
            body = line.rstrip("\r\n")
            stdout.write(mask_line(body) + line[len(body):])
    except OSError as error:
        print(f"cannot read the log: {error}", file=sys.stderr)
        return 2
    stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
