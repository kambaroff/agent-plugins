#!/usr/bin/env python3
"""Mask credentials in log lines from stdin, keeping every line.

Usage:
    adb logcat ... | log-mask.py

No line is dropped: the line that explains a failure (`{"error":"invalid_token"}`,
`<-- 401 ... /token`, a request to `/session`) stays readable. The prefix of the
default logcat format (time, pid, tid, level, tag) is left as it is, whatever the
tag is called; in the message only values are replaced with `***`:

- a header whose name is a credential (`Authorization: ...`, `Cookie: ...`,
  `Set-Cookie: ...`, `X-Api-Key: ...`): from its value to the end of the line. A
  header is read at the start of the message, after a space, after `, ; : { ( [`
  or an opening quote, and after an escaped line break. Right after a quote and
  inside the string value of a JSON field only `Authorization`, `Cookie` and
  hyphenated names (`Set-Cookie`, `X-Api-Key`) count, so `"token: expired"`
  stays; in a JSON string the mask ends with that string. A name that ends in
  `Exception` or `Error` is not a header;
- the value of a JSON field whose name is a credential (`token`, `access_token`,
  `refreshToken`, `password`, `secret`, `session`, `otp`, `pin`, `api_key`,
  `signature`, ...): a string with its escapes, or an object or array up to its
  closing bracket (to the end of the line when the line breaks off first). Fields
  nested under other names are checked one by one; escaped JSON (`\\"token\\"`)
  too;
- the value of a `name=value` pair whose name is a credential, quoted or not, and
  `code` after `?` or `&`. An unquoted value runs to the next `& ; ,`, space,
  quote or angle bracket; a closing bracket at its end stays only when it closes
  a bracket opened earlier in the message (brackets inside quotes do not
  count); after an authorization scheme (`Bearer`, `Basic`, `Negotiate`,
  `NTLM`, `Token`) the next word or a quoted value is masked with it, or a list
  of `name="..."` parameters (`Token token="...", nonce="..."`) up to the first
  value without quotes; after `Digest` and `MAC` the whole list of `name=value`
  parameters: a quoted value whole, an unquoted one to a comma the next `name=`
  follows, to the bracket that closes the map or call around it, or to a space,
  unless the words after the space run on to that bracket or to the next `name=`
  of a parameter `Digest` or `MAC` is known to have. The list ends before a
  credential with a scheme of its own (`Proxy-Authorization=Basic ...`). A quote
  right after `name=` opens the value, whatever follows it, unless that is the
  next JSON field. A value that takes in the name of another credential goes on to
  the end of that one's; inside an unquoted value a quote ends it when it closes the
  string the pair stands in, and is part of it when the value goes on. When it
  is not clear which, the text is masked.
  A query inside another pair's value (`url=...?code=...`) is checked pair by
  pair;
- `Bearer <value>` anywhere;
- by shape: a JWT, a long random-looking string (32 or more letters, digits and
  `+=_-` with upper and lower case and a digit, or 32 or more hex digits), and a
  run of 12 to 19 digits, grouped by four or not (card numbers, national ids,
  also millisecond timestamps).

Masking goes by name and by shape: a credential under an unexpected name, or a
short one, passes through. Exit code 0; 2 when stdin cannot be read.
"""
import functools
import re
import sys

SECRET_WORDS = {
    "authorization", "auth", "bearer", "cookies", "tokens", "jwt", "pwd", "passcode", "sid", "csrf",
    "xsrf", "otp", "pin", "cvv", "cvc", "pan", "apikey", "signature", "credential", "credentials",
    "privatekey",
}
SECRET_SUFFIXES = ("token", "secret", "password", "passwd", "session", "sessionid", "sessid", "cookie")

LOGCAT_PREFIX = re.compile(r"\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3}\s+\d+\s+\d+\s+[VDIWEFA]\s+[^:]*?\s*:\s")
HEADER = re.compile(r"(?:^|(?<=[\s,;:{(\[\"'])|(?<=\\n))([A-Za-z][A-Za-z0-9-]{0,63}):[ \t]+(?=\S)")
JSON_KEY = re.compile(r'(\\?")([A-Za-z_][A-Za-z0-9_.-]{0,63})\1(?:\s|\\[nrt])*:(?:\s|\\[nrt])*')
PAIR_KEY = re.compile(r"(?:^|(?<=[?&;,\s(\[{\"']))([A-Za-z_][A-Za-z0-9_.-]{0,63})=")
UNQUOTED_PAIR_VALUE = re.compile(r"[^&;,\s\"'<>]*")
INNER_NAME = re.compile(r"([A-Za-z_][A-Za-z0-9_.-]{0,63})=$")
AUTH_SCHEME = re.compile(r"(?i)[(\[{]*(?:bearer|basic|digest|negotiate|ntlm|token|mac)")
SCHEME_GAP = re.compile(r"[ \t]+")
SCHEME_AND_GAP = re.compile(AUTH_SCHEME.pattern + r"[ \t]+")
TOKEN_BEFORE = re.compile(r"(?i)token[ \t]+$")
PARAM_SCHEME = re.compile(r"(?i)[(\[{]*(?:digest|mac)")
AUTH_PARAM_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+[ \t]*=[ \t]*")
AUTH_PARAM_NEXT = re.compile(r",[ \t]*[A-Za-z0-9!#$%&'*+.^_`|~-]+[ \t]*=")
AUTH_PARAM_GAP = re.compile(r"[ \t]*,[ \t]*")
KNOWN_PARAM = (
    r"(?:username\*?|realm|nonce|uri|response|algorithm|cnonce|opaque|qop|nc|userhash|domain|stale|charset"
    r"|id|ts|ext|mac|bodyhash)[ \t]*="
)
AUTH_PARAM_KNOWN = re.compile(r"(?i),[ \t]*" + KNOWN_PARAM)
KNOWN_NAME = re.compile(r"(?i)" + KNOWN_PARAM)
KNOWN_LATER = re.compile(r"(?i)(?=[,;&\s]" + KNOWN_PARAM + ")")
SPACED_WORDS = re.compile(r"(?:[ \t]+[^\s,\"'()\[\]{}]+)+")
VALUE_END = " \t,;&\"'\\)]}"
QUOTE = re.compile(r"(?<!\\)(\\*)([\"'])")
AFTER_STRING = re.compile(
    r"$|[\s\"'\\<>]"
    r"|[.!?:;,&)\]}>]+(?:$|[\s\"'\\<{\[]|[\w.-]+=|(?:-?\d+(?:\.\d+)?|true|false|null)\s*[,\]}])"
)
NEXT_FIELD = re.compile(r"\s*,\s*(\\*)([\"'])[\w.-]+\1\2\s*:")
BRACKETS = {")": "(", "]": "[", "}": "{"}
CLOSERS = re.compile(r"[)\]}]*")
SCALAR = re.compile(r"[^,}\]\s\\]*")
BEARER = re.compile(r"(?i)\b(bearer)\s+([A-Za-z0-9._~+/=-]+)")
BEARER_LAST = re.compile(r"(?i)\bbearer[ \t]*$")
JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*")
LONG = re.compile(r"(?<![A-Za-z0-9+=_-])[A-Za-z0-9+=_-]{32,}(?![A-Za-z0-9+=_-])")
DIGITS = re.compile(r"(?<![\w.-])(?:\d{12,19}|\d{4}(?:[ -]\d{4}){2}[ -]\d{1,7})(?![\w-]|\.\d)")
MASK = "***"
INNER_CREDENTIALS = 20


def words(name):
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return [w.lower() for w in re.split(r"[^A-Za-z0-9]+", spaced) if w]


def secret_word(word):
    return word in SECRET_WORDS or word.endswith(SECRET_SUFFIXES)


def secret_name(name):
    parts = words(name)
    if not parts:
        return False
    if secret_word("".join(parts)):
        return True
    if any(secret_word(p) for p in parts):
        return True
    return any(secret_word(a + b) for a, b in zip(parts, parts[1:]))


def header_name(name):
    return secret_name(name) and words(name)[-1] not in ("exception", "error")


def http_header(name):
    return "-" in name or name.lower() in ("authorization", "cookie")


def random_looking(token):
    if re.fullmatch(r"[0-9a-fA-F]+", token):
        return bool(re.search(r"\d", token)) and bool(re.search(r"[a-fA-F]", token))
    return bool(re.search(r"[a-z]", token) and re.search(r"[A-Z]", token) and re.search(r"\d", token))


def backslashes_before(text, i):
    n = 0
    while i - n - 1 >= 0 and text[i - n - 1] == "\\":
        n += 1
    return n


def escape_level(n):
    """Backslashes that belong to a quote after n of them: 0 in plain JSON, 1 escaped once, 3 twice; the rest
    are escaped backslashes in front of it."""
    return (n ^ (n + 1)) >> 1


def closes(text, i, level):
    """Whether the `"` at i ends a string whose quotes are escaped with level backslashes."""
    return escape_level(backslashes_before(text, i)) == level


def in_word(text, i):
    """Whether the quote at i stands between two letters or digits."""
    return text[max(i - 1, 0) : i].isalnum() and text[i + 1 : i + 2].isalnum()


def string_close(text, start, quote):
    """Index of the quote that closes the string opened at start (`"`, `\\"`, `\\\\\\"` or `'`); -1 if it breaks off.
    An apostrophe inside a word does not close it."""
    level = escape_level(len(quote) - 1)
    i = start + len(quote)
    while True:
        i = text.find(quote[-1], i)
        if i < 0 or closes(text, i, level) and not (quote[-1] == "'" and in_word(text, i)):
            return i
        i += 1


def string_end(text, start, quote):
    """End of that string, past its closing quote; end of line if it breaks off."""
    close = string_close(text, start, quote)
    return len(text) if close < 0 else close + 1


def bracket_end(text, start, level):
    """End of the object or array that opens at start, past its closing bracket; end of line if it breaks off."""
    depth = 0
    in_string = False
    for i in range(start, len(text)):
        c = text[i]
        if c == '"':
            if closes(text, i, level):
                in_string = not in_string
        elif not in_string and c in "{[":
            depth += 1
        elif not in_string and c in "}]":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def json_strings(text):
    """String values of JSON fields, nested ones too: (opening quote, end of the content) of each."""
    spans = []
    for match in JSON_KEY.finditer(text):
        quote, start = match.group(1), match.end()
        if text.startswith(quote, start):
            close = string_close(text, start, quote)
            spans.append((start, len(text) if close < 0 else close - len(quote) + 1))
    return spans


def mask_headers(text):
    strings = json_strings(text)
    out, pos = [], 0
    for match in HEADER.finditer(text):
        name, at = match.group(1), match.start()
        if at < pos or not header_name(name):
            continue
        inside = max((span for span in strings if span[0] <= at < span[1]), default=None)
        quoted = inside is not None or text[max(at - 1, 0) : at] in ('"', "'")
        if quoted and not http_header(name):
            continue
        if inside is None:
            return "".join(out) + text[pos : match.end()] + MASK
        out += [text[pos : match.end()], MASK]
        pos = inside[1]
    return "".join(out) + text[pos:]


def mask_json(text):
    out, pos, i = [], 0, 0
    while True:
        match = JSON_KEY.search(text, i)
        if not match:
            break
        i = match.end()
        if not secret_name(match.group(2)):
            continue
        quote, start = match.group(1), match.end()
        if text.startswith(quote, start):
            end, masked = string_end(text, start, quote), quote + MASK + quote
        elif start < len(text) and text[start] in "{[":
            end, masked = bracket_end(text, start, len(quote) - 1), MASK
        else:
            end, masked = start + len(SCALAR.match(text, start).group(0)), MASK
        out += [text[pos:start], masked]
        pos = i = end
    out.append(text[pos:])
    return "".join(out)


def open_brackets(text):
    """Brackets opened in text and not closed in it, outermost first. `)` closes a `[` right inside it and `]`
    a `(`: half-open ranges."""
    opened = []
    for c in text:
        if c in "([{":
            opened.append(c)
        elif c in ")]}" and opened:
            if opened[-1] + c in ("[)", "(]"):
                opened.pop()
            elif BRACKETS[c] in opened:
                while opened.pop() != BRACKETS[c]:
                    pass
    return opened


def open_strings(text):
    """Strings opened in text and not closed in it: (escape level, quote) of each. An apostrophe inside a word
    is not a quote."""
    opened = []
    for match in QUOTE.finditer(text):
        if match.group(2) == "'" and in_word(text, match.start(2)):
            continue
        string = (escape_level(len(match.group(1))), match.group(2))
        if string in opened:
            del opened[opened.index(string):]
        else:
            opened.append(string)
    return opened


def next_field(text, quote):
    """Whether the matched quote is followed by the next field of a JSON object with quotes like it."""
    field = NEXT_FIELD.match(text, quote.end())
    return bool(field) and field.group(1) == quote.group(1) and field.group(2) == quote.group(2)


def closing_quote(text, i, strings):
    """Index of the quote at i, its backslashes included, when it closes a string around the credential: one of
    those opened before, with nothing or a separator after it, or one the next JSON field follows. -1
    otherwise."""
    match = QUOTE.match(text, i)
    if not match:
        return -1
    level = escape_level(len(match.group(1)))
    known = (level, match.group(2)) in strings and AFTER_STRING.match(text, match.end())
    return match.start(2) - level if known or next_field(text, match) else -1


def opening_quote(text, i):
    """The quote that opens a value at i, with its backslashes; empty when there is none, or when the next JSON
    field follows it right away (`"password=","n":1`)."""
    match = QUOTE.match(text, i)
    return match.group(0) if match and not next_field(text, match) else ""


def quoted_end(text, start, quote, strings):
    """End of the quoted value that starts at start. When it is not closed, it ends with the string around it: at
    a quote escaped less than its own, or, in single quotes, than the ones of the JSON it holds; a single quote
    before other text ends before the next JSON field."""
    end = string_end(text, start, quote)
    level, json_inside = escape_level(len(quote) - 1), False
    if quote == "'":
        if string_close(text, start, quote) >= 0:
            return end
        json_inside = text[start + 1 : start + 2] in ("{", "[")
    elif not level:
        return end
    for match in QUOTE.finditer(text, start + len(quote), end):
        if match.group(2) != '"':
            continue
        around = escape_level(len(match.group(1)))
        if json_inside:
            level = max(level, around)
        if around < level or quote == "'" and not json_inside and (around, '"') in strings and next_field(text, match):
            close = closing_quote(text, match.start(), strings)
            if close >= 0 and not AUTH_PARAM_KNOWN.match(text, match.end()):
                return close
    return end


def padded_word(text, i, name, strings):
    """Whether what reads as `name=` at i is a base64 word with its padding, right before the end of the string
    around it. `Token` takes parameters, so after it a name is a name."""
    if TOKEN_BEFORE.search(text, 0, i):
        return False
    word = text[i : name.end()]
    if len(word) % 4 or KNOWN_NAME.match(word):
        return False
    return closing_quote(text, name.end(), strings) >= 0


def without_spans(text, start, end, spans):
    """text[start:end] without the spans (start, end) in it."""
    parts, pos = [], start
    for a, b in spans:
        if a >= end:
            break
        parts.append(text[pos:a])
        pos = max(pos, min(b, end))
    parts.append(text[pos:end])
    return "".join(parts)


def word_end(text, i, strings):
    """End of the unquoted word at i. A quote ends it, its backslashes left out when it closes the string around
    the word, unless the word goes on right after it. The quoted value of a credential named inside the word
    (`credentials=Login(password="...")`) is a part of it."""
    while True:
        end = UNQUOTED_PAIR_VALUE.match(text, i).end()
        run = i + len(text[i:end].rstrip("\\"))
        inner = INNER_NAME.search(text[i:run])
        if inner and secret_name(inner.group(1)) and opening_quote(text, run):
            i = quoted_end(text, run, opening_quote(text, run), strings)
            continue
        close = closing_quote(text, run, strings)
        if close >= 0:
            return close
        quote = QUOTE.match(text, run)
        if not quote:
            return end
        if run == i or AFTER_STRING.match(text, quote.end()) or text[quote.end()] in VALUE_END:
            return quote.start(2) - escape_level(len(quote.group(1)))
        i = quote.end()


@functools.lru_cache(maxsize=4)
def closed_from(text):
    """For every index of text, the kinds of brackets that are closed from there on without being opened there."""
    kinds, unopened = [frozenset()] * (len(text) + 1), [-1] * (len(text) + 1)
    for i in range(len(text) - 1, -1, -1):
        c = text[i]
        if c in BRACKETS:
            kinds[i], unopened[i] = kinds[i + 1] | {BRACKETS[c]}, i
        else:
            after = i + 1
            if c in "([{" and unopened[after] >= 0:
                after = unopened[after] + 1
            kinds[i], unopened[i] = kinds[after], unopened[after]
    return kinds


@functools.lru_cache(maxsize=4)
def last_known_parameter(text):
    """Index of the separator before the last Digest or MAC parameter in text; -1 when there is none."""
    return max((match.start() for match in KNOWN_LATER.finditer(text)), default=-1)


def closes_around(text, i, opened):
    """Whether a bracket at i ends the value: it closes the last bracket opened before the credential, or an
    earlier one when those after it are never closed and no Digest or MAC parameter follows."""
    kind = BRACKETS.get(text[i : i + 1])
    if kind not in opened or not (i + 1 == len(text) or text[i + 1] in VALUE_END):
        return False
    known_later = last_known_parameter(text) > i
    if kind == opened[-1]:
        return text[i + 1 : i + 2] not in (";", "&") or not known_later
    at = len(opened) - opened[::-1].index(kind)
    return not known_later and closed_from(text)[i + 1].isdisjoint(opened[at:])


def param_value_end(text, i, opened, strings):
    """End of an unquoted parameter value at i: the quote that closes the string around the credential, a
    comma the next name= follows, the bracket that closes the one opened before the credential, or a space,
    unless the words after it run on to that bracket or to the next Digest or MAC parameter."""
    inner = 0
    while i < len(text):
        c = text[i]
        if c in " \t" and not inner:
            words = SPACED_WORDS.match(text, i)
            if words and (AUTH_PARAM_KNOWN.match(text, words.end()) or closes_around(text, words.end(), opened)):
                i = words.end()
                continue
            break
        quote = QUOTE.match(text, i)
        if quote:
            close = closing_quote(text, i, strings)
            if close >= 0 and not AUTH_PARAM_KNOWN.match(text, quote.end()):
                return close
            i = quote.end()
            continue
        if c == "," and AUTH_PARAM_NEXT.match(text, i):
            break
        if c in "([{":
            inner += 1
        elif c in ")]}":
            if inner:
                inner -= 1
            elif closes_around(text, i, opened):
                break
        i += 1
    return i


def auth_params_end(text, pos, opened, strings, quoted, quoted_only):
    """End of the name=value parameters after an authorization scheme at pos; quoted values go to quoted. The
    list ends before a credential with a scheme of its own (`Proxy-Authorization=Basic ...`) and, with
    quoted_only, before the first parameter whose value is not quoted."""
    end = pos
    while True:
        name = AUTH_PARAM_NAME.match(text, pos)
        scheme = SCHEME_AND_GAP.match(text, name.end()) if secret_name(name.group(0)) else None
        at = scheme.end() if scheme else name.end()
        quote = opening_quote(text, at)
        if quote:
            stop = quoted_end(text, at, quote, strings)
            quoted.append((at, stop))
        elif quoted_only:
            return end
        else:
            stop = param_value_end(text, at, opened, strings)
        end = max(end, stop)
        if scheme and AUTH_PARAM_NAME.match(text, at):
            pos = at
            continue
        gap = AUTH_PARAM_GAP.match(text, end)
        name = AUTH_PARAM_NAME.match(text, gap.end()) if gap else None
        if not name:
            return end
        if PAIR_KEY.fullmatch(text, gap.end(), name.end()) and secret_name(name.group(0)):
            if SCHEME_AND_GAP.match(text, name.end()):
                return end
        pos = gap.end()


def unquoted_end(text, start, before, strings):
    """End of the unquoted value of a credential pair that starts at start; before is the masked text up to
    it, strings the ones open there."""
    end = word_end(text, start, strings)
    quoted = []
    gap = SCHEME_GAP.match(text, end)
    if gap and AUTH_SCHEME.fullmatch(text, start, end):
        rest, listed = gap.end(), PARAM_SCHEME.fullmatch(text, start, end)
        again = SCHEME_AND_GAP.match(text, rest)
        while again:
            rest, listed = again.end(), listed or PARAM_SCHEME.match(text, rest)
            again = SCHEME_AND_GAP.match(text, rest)
        name = AUTH_PARAM_NAME.match(text, rest)
        quote = opening_quote(text, rest)
        if quote:
            end = quoted_end(text, rest, quote, strings)
            quoted.append((rest, end))
        elif name and (listed or opening_quote(text, name.end()) and not padded_word(text, rest, name, strings)):
            opened = open_brackets(before + text[start:rest])
            end = auth_params_end(text, rest, opened, strings, quoted, not listed)
        else:
            word = word_end(text, rest, strings)
            end = word if word > rest else len(text[:rest].rstrip())
        end += len(CLOSERS.match(text, end).group(0))
    body = start + len(text[start:end].rstrip(")]}"))
    spare = max(0, end - body - len(open_brackets(without_spans(text, start, body, quoted))))
    return end - min(spare, len(open_brackets(before)))


def credential_pair(text, match):
    """Whether the matched `name=` names a credential; `code` does after `?` or `&`."""
    name, before = match.group(1), text[max(match.start() - 1, 0) : match.start()]
    return secret_name(name) or (name.lower() == "code" and before in ("?", "&"))


def bearer_end(text, start, end):
    """end, or the end of the word after `Bearer` when text[start:end] stops at it; the name of another credential
    is not that word, its pair is masked by itself."""
    while True:
        last = BEARER_LAST.search(text, max(start, end - 16), end)
        value = BEARER.match(text, last.start()) if last else None
        if not value:
            return end
        name = PAIR_KEY.match(text, value.start(2))
        if name and credential_pair(text, name):
            return end
        end = value.end()


def pair_end(text, start, head):
    """Opening quote and end of the value of a credential pair at start; head is the masked text up to it. When
    the value takes in the name of another credential, it goes on to the end of that one's value: a quote was
    read the wrong way round, and what follows the second name is not to be left open. The same for a value that
    takes in `Bearer` and stops before the word after it. With more than INNER_CREDENTIALS names in it the value
    goes on to the end of the line: each one costs a pass over the line."""
    strings = open_strings(head)
    quote = opening_quote(text, start)
    end = quoted_end(text, start, quote, strings) if quote else unquoted_end(text, start, head, strings)
    match, inside = PAIR_KEY.search(text, start, end), 0
    while match:
        if credential_pair(text, match):
            inside += 1
            if inside > INNER_CREDENTIALS:
                return quote, len(text)
            before = text[: match.end()]
            strings, inner = open_strings(before), opening_quote(text, match.end())
            if inner:
                end = max(end, quoted_end(text, match.end(), inner, strings))
            else:
                end = max(end, unquoted_end(text, match.end(), before, strings))
        match = PAIR_KEY.search(text, match.end(), end)
    return quote, bearer_end(text, start, end)


def mask_pairs(text):
    out, pos, i = [], 0, 0
    while True:
        match = PAIR_KEY.search(text, i)
        if not match:
            break
        i = match.end()
        start = match.end()
        if not credential_pair(text, match):
            continue
        quote, end = pair_end(text, start, "".join(out) + text[pos:start])
        if end == start:
            continue
        out += [text[pos:start], quote + MASK + quote]
        pos = i = end
    out.append(text[pos:])
    return "".join(out)


def mask_long(match):
    return MASK if random_looking(match.group(0)) else match.group(0)


def mask_message(text):
    text = mask_headers(text)
    text = mask_json(text)
    text = mask_pairs(text)
    text = BEARER.sub(lambda m: m.group(1) + " " + MASK, text)
    text = JWT.sub(MASK, text)
    text = LONG.sub(mask_long, text)
    return DIGITS.sub(MASK, text)


def mask_line(line):
    prefix = LOGCAT_PREFIX.match(line)
    cut = prefix.end() if prefix else 0
    return line[:cut] + mask_message(line[cut:])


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
