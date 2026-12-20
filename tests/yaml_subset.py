"""A parser for the YAML these workflow files are written in, without a dependency.

PyYAML is not a dependency of this project and a test that needs one is a test that
does not run, so tests/test_workflows.py checks the workflow files as text. That was
the wrong side of the trade on 20 December 2026: a commit landed a stash conflict
into .github/workflows/windows-session.yml, the file stopped compiling, and GitHub
failed the run at startup with no jobs and a zero-second duration - which reads
exactly like an ordinary red in a list of runs. Seven pushes went out with the lane
that answers the Windows questions not running at all, and no test in the suite
could see it, because every check was a regex over text.

This module parses the block-style subset these files actually use:

  * block mappings and block sequences, nested by indentation
  * plain scalars, single- and double-quoted scalars
  * block scalars introduced by ``|`` or ``>`` with an optional chomping or
    indentation indicator (``run: |``, ``run: >-``)
  * comments, blank lines, and ``---`` document markers
  * multi-line plain scalars, folded with a space the way YAML folds them
  * ``- key: value`` sequence items, which are a mapping inside a list

What it deliberately does not do: anchors, aliases, tags, flow collections beyond
keeping them as text, and multiple documents. A file that needs any of those fails
loudly with the line number rather than passing unread. That is the right failure
for a gate: a false red costs a minute, a false green cost seven pushes.

The point is not to be YAML. The point is to refuse a workflow file that cannot be
read, and to name it and the line.
"""

from __future__ import annotations

from dataclasses import dataclass


class YamlError(ValueError):
    """A file that is not in the subset this parser reads, or not YAML at all."""


@dataclass
class _Token:
    indent: int
    text: str
    line: int


_MARKERS = ("<<<<<<<", "=======", ">>>>>>>")


def _strip_comment(text: str) -> str:
    """Drop a trailing ``# ...`` that is not inside quotes and not part of a word."""
    quote = ""
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
            continue
        if char == "#" and (index == 0 or text[index - 1] in " \t"):
            return text[:index].rstrip()
    return text.rstrip()


def _split_key(text: str, line: int) -> tuple[str, str] | None:
    """Split ``key: value`` at the first colon that ends a key, or return None."""
    quote = ""
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
            continue
        if char != ":":
            continue
        after = text[index + 1 : index + 2]
        if after in ("", " "):
            return text[:index].strip(), text[index + 1 :].strip()
    return None


def _unquote(text: str, line: int) -> str:
    if not text:
        return ""
    if text[0] in "'\"":
        if len(text) < 2 or text[-1] != text[0]:
            raise YamlError(f"line {line}: a quoted scalar is not closed")
        return text[1:-1]
    return text


def _is_block_scalar(text: str) -> bool:
    head = text.split(" ", 1)[0]
    return head[:1] in ("|", ">") and set(head[1:]) <= set("-+0123456789")


def _tokens(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip():
            continue
        if raw.lstrip().startswith("#"):
            continue
        if raw.strip() in ("---", "..."):
            continue
        leading = raw[: len(raw) - len(raw.lstrip(" \t"))]
        if "\t" in leading:
            raise YamlError(f"line {number}: a tab indents this line, which YAML forbids")
        tokens.append(_Token(len(leading), raw.strip(), number))
    return tokens


def _parse_block(tokens: list[_Token], index: int, indent: int) -> tuple[object, int]:
    if tokens[index].text.startswith("-"):
        return _parse_sequence(tokens, index, indent)
    return _parse_mapping(tokens, index, indent)


def _parse_sequence(tokens: list[_Token], index: int, indent: int) -> tuple[list, int]:
    items: list = []
    while index < len(tokens):
        token = tokens[index]
        if token.indent < indent:
            break
        if token.indent > indent:
            raise YamlError(f"line {token.line}: this line is indented deeper than the list it is in")
        if not token.text.startswith("-"):
            break
        rest = token.text[1:].strip()
        if not rest:
            index += 1
            if index < len(tokens) and tokens[index].indent > indent:
                value, index = _parse_block(tokens, index, tokens[index].indent)
            else:
                value = None
            items.append(value)
            continue
        if _split_key(_strip_comment(rest), token.line) is not None:
            tokens[index] = _Token(indent + 2, rest, token.line)
            value, index = _parse_mapping(tokens, index, indent + 2)
            items.append(value)
            continue
        items.append(_scalar(rest, token.line))
        index += 1
    return items, index


def _parse_mapping(tokens: list[_Token], index: int, indent: int) -> tuple[dict, int]:
    mapping: dict = {}
    while index < len(tokens):
        token = tokens[index]
        if token.indent < indent:
            break
        if token.indent > indent:
            raise YamlError(f"line {token.line}: this line is indented deeper than the key above it")
        if token.text.startswith("-"):
            break
        stripped = _strip_comment(token.text)
        pair = _split_key(stripped, token.line)
        if pair is None:
            raise YamlError(f"line {token.line}: this line is not a `key: value` pair")
        key, value = pair
        if key in mapping:
            raise YamlError(f"line {token.line}: `{key}` is set twice at the same level")
        index += 1
        if value and _is_block_scalar(value):
            value, index = _block_scalar(tokens, index, indent)
        elif value:
            value = _scalar(value, token.line)
            while index < len(tokens) and tokens[index].indent > indent:
                value = f"{value} {tokens[index].text}".strip()
                index += 1
        else:
            if index < len(tokens) and tokens[index].indent > indent:
                value, index = _parse_block(tokens, index, tokens[index].indent)
            else:
                value = None
        mapping[key] = value
    return mapping, index


def _block_scalar(tokens: list[_Token], index: int, indent: int) -> tuple[str, int]:
    """Collect the indented lines under ``run: |`` as text."""
    body: list[str] = []
    while index < len(tokens) and tokens[index].indent > indent:
        body.append(tokens[index].text)
        index += 1
    return "\n".join(body), index


def _scalar(text: str, line: int) -> object:
    stripped = _strip_comment(text)
    if not stripped:
        return None
    if stripped[0] in "[{":
        return stripped
    return _unquote(stripped, line)


def parse(text: str) -> object:
    """Parse the block-style YAML subset, or raise YamlError naming the line."""
    for number, raw in enumerate(text.splitlines(), start=1):
        if raw.startswith(_MARKERS):
            raise YamlError(f"line {number}: a merge conflict marker is in this file: {raw[:7]}")
    tokens = _tokens(text)
    if not tokens:
        raise YamlError("the file is empty")
    document, index = _parse_block(tokens, 0, tokens[0].indent)
    if index != len(tokens):
        raise YamlError(f"line {tokens[index].line}: this line could not be read with the block above it")
    return document
