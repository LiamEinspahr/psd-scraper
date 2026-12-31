"""Parse Showdown's `exports.X = ...;` data files without running any JavaScript.

Two shapes are supported:
- a JS object literal (unquoted keys, single- or double-quoted strings), converted to JSON text
  token by token and then loaded with `json.loads`;
- `JSON.parse('...')`, where the JS string literal is decoded and its contents loaded as JSON.
"""

import json
import re

EXPORT_PREFIX = re.compile(r"exports\.[A-Za-z_$][A-Za-z0-9_$]*\s*=\s*")
JSON_PARSE_PREFIX = "JSON.parse("

SIMPLE_ESCAPES = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "b": "\b",
    "f": "\f",
    "v": "\v",
    "0": "\0",
}

LITERALS = {"true", "false", "null"}
NUMBER_CHARS = "0123456789+-.eE"


def parse_js_export(text: str) -> dict:
    """Return the object assigned by a Showdown `exports.X = ...;` file."""
    body = skip_leading_comments(text)
    match = EXPORT_PREFIX.match(body)
    if match is None:
        raise ValueError("expected 'exports.<Name> = ' at the start of the data")
    value_text = body[match.end() :].rstrip()
    if value_text.endswith(";"):
        value_text = value_text[:-1].rstrip()

    if value_text.startswith(JSON_PARSE_PREFIX):
        result = parse_json_parse_call(value_text)
    else:
        result = json.loads(js_literal_to_json(value_text))

    if not isinstance(result, dict):
        raise ValueError(f"expected an object, got {type(result).__name__}")
    return result


def skip_leading_comments(text: str) -> str:
    """Drop blank lines and `//` comment lines before the first statement."""
    position = 0
    while position < len(text):
        line_end = text.find("\n", position)
        if line_end == -1:
            line_end = len(text)
        line = text[position:line_end].strip()
        if line == "" or line.startswith("//"):
            position = line_end + 1
        else:
            break
    return text[position:]


def parse_json_parse_call(value_text: str) -> object:
    """Load `JSON.parse('<js string>')`."""
    inner_start = len(JSON_PARSE_PREFIX)
    if not value_text.endswith(")"):
        raise ValueError("JSON.parse( call is not closed")
    if inner_start >= len(value_text) or value_text[inner_start] not in "'\"":
        raise ValueError(f"expected a string literal at position {inner_start}")
    decoded, end = read_js_string(value_text, inner_start)
    if value_text[end:-1].strip() != "":
        raise ValueError(f"unexpected text after the JSON.parse string at position {end}")
    return json.loads(decoded)


def read_js_string(text: str, start: int) -> tuple[str, int]:
    """Decode the JS string literal at `start`. Return its value and the index after it."""
    quote = text[start]
    parts: list[str] = []
    position = start + 1
    next_quote = -1
    next_escape = -1
    escapes_left = True
    while True:
        # Re-search only once the position has moved past the last hit, so a long string with
        # many escapes and a distant closing quote is scanned once, not once per escape.
        if next_quote < position:
            next_quote = text.find(quote, position)
            if next_quote == -1:
                raise ValueError(f"unterminated string starting at position {start}")
        if escapes_left and next_escape < position:
            next_escape = text.find("\\", position)
            if next_escape == -1:
                escapes_left = False
        if not escapes_left or next_quote < next_escape:
            parts.append(text[position:next_quote])
            return "".join(parts), next_quote + 1
        parts.append(text[position:next_escape])
        value, position = read_escape(text, next_escape)
        parts.append(value)


def read_escape(text: str, start: int) -> tuple[str, int]:
    """Decode the escape sequence whose backslash is at `start`."""
    if start + 1 >= len(text):
        raise ValueError(f"unfinished escape at position {start}")
    letter = text[start + 1]
    if letter == "u":
        if start + 2 < len(text) and text[start + 2] == "{":
            close = text.find("}", start + 3)
            if close == -1:
                raise ValueError(f"unterminated \\u{{...}} escape at position {start}")
            return chr(parse_hex(text[start + 3 : close], start)), close + 1
        return chr(parse_hex(text[start + 2 : start + 6], start, 4)), start + 6
    if letter == "x":
        return chr(parse_hex(text[start + 2 : start + 4], start, 2)), start + 4
    if letter == "\r" and text.startswith("\r\n", start + 1):
        return "", start + 3
    if letter == "\n" or letter == "\r":
        return "", start + 2
    if letter in SIMPLE_ESCAPES:
        return SIMPLE_ESCAPES[letter], start + 2
    return letter, start + 2


def parse_hex(digits: str, position: int, length: int = 0) -> int:
    if length and len(digits) != length:
        raise ValueError(f"bad hex escape at position {position}")
    try:
        return int(digits, 16)
    except ValueError:
        raise ValueError(f"bad hex escape at position {position}") from None


def js_literal_to_json(text: str) -> str:
    """Convert a JS object/array literal made only of data into JSON text."""
    out: list[str] = []
    position = 0
    length = len(text)
    while position < length:
        char = text[position]
        if char in "'\"":
            value, position = read_js_string(text, position)
            out.append(json.dumps(value, ensure_ascii=False))
        elif char in "{}[]:" or char.isspace():
            out.append(char)
            position += 1
        elif char == ",":
            following = next_significant(text, position + 1)
            if following == "}" or following == "]":
                position += 1
            else:
                out.append(char)
                position += 1
        elif char.isalpha() or char == "_" or char == "$":
            end = position + 1
            while end < length and (text[end].isalnum() or text[end] == "_" or text[end] == "$"):
                end += 1
            word = text[position:end]
            if next_significant(text, end) == ":":
                out.append(json.dumps(word))
            elif word in LITERALS:
                out.append(word)
            else:
                raise ValueError(f"unexpected identifier {word!r} at position {position}")
            position = end
        elif char.isdigit() or char == "-":
            end = position + 1
            while end < length and text[end] in NUMBER_CHARS:
                end += 1
            number = text[position:end]
            if next_significant(text, end) == ":":
                out.append(json.dumps(number))
            else:
                out.append(number)
            position = end
        else:
            raise ValueError(f"unexpected character {char!r} at position {position}")
    return "".join(out)


def next_significant(text: str, position: int) -> str:
    """Return the next non-whitespace character at or after `position`, or "" at the end."""
    while position < len(text):
        if not text[position].isspace():
            return text[position]
        position += 1
    return ""
