"""A Windows command line, read the way cmd and PowerShell split it.

`gate_rules.WINDOWS_DENY_TEXT` reads a shell command that sits where it looks like
one: at the start of the text, after a separator, or right after `cmd`, `powershell`
or `pwsh`. A shell started some other way walks past it, and every line below is a
command that would delete, format, stop something or run a script it built to hide:

    %COMSPEC% /c del C:\\work         a shell reached through a variable
    $env:ComSpec /c rd /s /q C:\\work  the same, in PowerShell's spelling
    cmd /e:on /c del C:\\work         a switch that carries a value
    cmd,/c del C:\\work               cmd splits words at , ; and =
    powershell -w hidden -enc AAAA    switches with values, then an encoded command
    set x=del&& call %x% C:\\work     the command hidden in a variable's value
    d^el C:\\work                     a caret the shell drops
    d"e"l C:\\work                    quotes inside a word
    & ("Remove"+"-Item") C:\\work     a command name built out of strings

Two things are missing in each case, and this module supplies them without a second
list of dangerous commands. The first is the reading: the same text with the escapes
a shell would drop and with a built name put back together. The second is the command
position: after a shell word or one of the words that starts a command, past the
switches that stand in front of it, and after a `set` assignment. Every position is
handed back to the same pattern as a line that begins `cmd /c `, so what counts as
dangerous stays in `gate_rules` and this module only says where to look.

Readings only add: the raw text is always read too, so nothing that is refused today
becomes allowed. The scan is one pass over the text per shell word, with no
expression that can backtrack over a run of whitespace, because the gate reads text a
model wrote and a rule that can be made slow is a rule that can be made to hang.
"""

from __future__ import annotations

import re

from . import gate_rules

# A shell word, however it is spelled: the two variables that hold cmd's own path,
# and the three programs, with or without .exe. A boundary on both sides, so
# `cmdline` is not a shell and `run-cmd` is not one either.
SHELL = re.compile(r"%comspec%|\$\{?env:comspec\}?|(?<![\w.-])(?:cmd|powershell|pwsh)(?:\.exe)?(?![\w.-])", re.I)

# The words that start a command of their own: cmd's `call`, the body of a `for`,
# and the two branches of an `if`.
STARTERS = re.compile(r"(?<![\w.-])(?:call|do|then|else|start)(?![\w.-])", re.I)

# A `set` assignment. cmd runs the value back when the variable is used, so the value
# is a command position even when the `call` that would run it is not in the text.
ASSIGNMENT = re.compile(r"""(?<![\w.-])set\s+(?:/[ap]\s+)?["']?[\w.#$@-]+=""", re.I)

# A switch may open with any dash PowerShell accepts, or with the slash cmd uses.
DASHES = "-/\u2013\u2014\u2015"

# PowerShell switches that take their value as the next word, by their long name.
# Matched by prefix because PowerShell accepts any unambiguous one: -w, -wind and
# -WindowStyle are the same switch. cmd has none: every cmd switch is one word.
VALUED = (
    "windowstyle",
    "executionpolicy",
    "argumentlist",
    "workingdirectory",
    "configurationname",
    "psconsolefile",
    "inputformat",
    "outputformat",
    "settingsfile",
    "customizations",
    "verb",
    "version",
    "file",
)

# The short forms PowerShell documents. -ve is Version; -ver is Verbose, which takes
# nothing, so it is left out.
SHORT = {"w": "windowstyle", "ex": "executionpolicy", "ep": "executionpolicy", "arg": "argumentlist"}

# -EncodedCommand, and `-ec`, the one alias PowerShell adds to it. Every prefix of the
# long name is accepted, `-e` included.
ENCODED = "encodedcommand"

# What a launch answers when the command after it is encoded: nothing readable
# follows, so the launch is the whole of what it does.
HIDDEN = "\x00"


def _is_encoded(name: str) -> bool:
    return name == "ec" or (bool(name) and ENCODED.startswith(name))


def _takes_a_value(name: str) -> bool:
    return name in SHORT or any(long.startswith(name) for long in VALUED if name)


def _words(text: str) -> list[str]:
    """The words of a command line, quotes kept, split where cmd splits words.

    cmd ends a word at a space, a comma, a semicolon, an equals sign or a pipe, and
    a quoted run is one word however much whitespace it holds.
    """
    words: list[str] = []
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i] in " \t,;=&|()\r\n":
            i += 1
        if i >= n:
            break
        start = i
        quote = text[i] if text[i] in "\"'" else ""
        if quote:
            i += 1
            while i < n and text[i] != quote:
                i += 1
            i = min(i + 1, n)
        else:
            while i < n and text[i] not in " \t,;=&|()\r\n":
                i += 1
        words.append(text[start:i])
    return words


def _quoted_line(value: str) -> str | None:
    """The command line a quoted switch value holds, when it opens one.

    Start-Process powershell -ArgumentList '/c del x' passes the quoted line to the
    shell it starts, so what it holds is a command position of its own.
    """
    if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
        inner = value[1:-1]
        if inner[:3].lower() in ("/c ", "-c ", "/k ", "-k "):
            return inner
    return None


def _command(words: list[str], powershell: bool) -> str | None:
    """The command a launch runs, past the switches that stand in front of it.

    None means the run is switches and nothing else. HIDDEN means an encoded
    command: nothing readable follows it, so the launch is the danger by itself.
    """
    i = 0
    while i < len(words):
        word = words[i]
        if not word:
            i += 1
            continue
        if word[0] in DASHES:
            name = word[1:].split(":", 1)[0].split("=", 1)[0].lower()
            if powershell and _is_encoded(name):
                return HIDDEN
            if powershell and _takes_a_value(name) and ":" not in word and "=" not in word:
                if i + 1 < len(words):
                    nested = _quoted_line(words[i + 1])
                    if nested is not None:
                        return nested
                i += 2
                continue
            i += 1
            continue
        if word.startswith("@"):
            i += 1
            continue
        return " ".join(words[i:])
    return None


def _lines(reading: str) -> list[str]:
    """Every command line one reading holds, each ready for the pattern.

    The words are taken once and then walked, so a line with many shell words is
    read in one pass rather than one pass per word: the gate reads text a model
    wrote, and a scan that gets slower the more it finds is one an attacker chooses
    the cost of.
    """
    lines: list[str] = []
    for match in ASSIGNMENT.finditer(reading):
        lines.append(reading[match.end() :])
    words = _words(reading)
    for i, word in enumerate(words):
        shell = SHELL.match(word.lstrip("\"'@"))
        if shell is not None:
            name = shell.group(0).lower()
            found = _command(words[i + 1 :], name.startswith(("powershell", "pwsh")))
            if found is not None:
                lines.append(found)
    for match in STARTERS.finditer(reading):
        lines.append(reading[match.end() :])
    return lines


_STRING = re.compile(r"""'([^'\r\n]*)'|"([^"\r\n]*)\"""")

# A command name built out of strings and run with & or .: & ('Remove'+'-Item').
BUILT = re.compile(r"""[&.]\s*\(\s*((?:'[^'\r\n]*'|"[^"\r\n]*")(?:\s*\+\s*(?:'[^'\r\n]*'|"[^"\r\n]*"))*)\s*\)""")

# A variable inside a word splits it: cmd expands d%x%el and, with delayed
# expansion, d!x!el to del. Only a variable touching a letter goes, so the
# %COMSPEC% that stands on its own stays for the launch scan.
VARIABLE = r"%(?:[^%\r\n]{1,64})%|!(?:[^!\r\n]{1,64})!"
IN_WORD = re.compile(rf"(?<=[A-Za-z])(?:{VARIABLE})|(?:{VARIABLE})(?=[A-Za-z])", re.I)


def _plain(text: str) -> str:
    """The text with the escapes a shell would drop taken out.

    cmd joins the next line on after a caret at the end of one, and drops a caret
    before a character; PowerShell does the same with a backtick. Quotes inside or
    around a bare word vanish in both. A caret right after a quote or a slash is a
    regular expression's start anchor (`findstr "^del "`), so it stays.
    """
    out = re.sub(r"\^\r?\n", "", text)
    out = re.sub(r"`\r?\n", " ", out)
    out = re.sub(r"""(['"])([\w./-]*)\1""", r"\2", out)
    out = re.sub(r"""(?<!["'/\\])\^(?=[A-Za-z0-9])""", "", out)
    return re.sub(r"`(?=[A-Za-z0-9_.-])", "", out)


def _joined(text: str) -> str:
    """`text` with a command name that was built out of strings put back together."""
    return BUILT.sub(lambda m: "& " + "".join(a or b for a, b in _STRING.findall(m.group(1))), text)


def readings(text: str) -> tuple[str, ...]:
    """The texts the deny check reads, the raw one first, each one once."""
    plain = _plain(text)
    built = IN_WORD.sub("", _plain(_joined(text)))
    return tuple(dict.fromkeys((text, plain, built)))


def denies(text: str) -> bool:
    """True when a Windows shell command in `text` would delete, format or stop
    something, or run a command it went to the trouble of hiding."""
    for reading in readings(text):
        if gate_rules.WINDOWS_DENY_TEXT.search(reading):
            return True
        for line in _lines(reading):
            if line == HIDDEN or gate_rules.WINDOWS_DENY_TEXT.search("cmd /c " + line):
                return True
    return False
