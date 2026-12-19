# Typing: how it actually behaves

Typing is where an assistant most often lies to itself. It says "I typed it" when
the field was never focused, when the text went into another window, when the value
was set on a node that does not render it, or when a Telugu word went in as question
marks. So typing here has one rule and three routes.

## The rule

**The text is read back out of the field and compared.** A mismatch is a failure,
not a success. On a mismatch the field is cleared and the text is typed again by the
next route, so a retry is never appended to the wrong text. If the field cannot be read,
the text is left alone: the result says the input was sent but could not be checked.
A genuinely empty field is different; a reliable empty read can still justify a retry.

## The routes, and when each is tried first

| route | what it does | tried first when |
|---|---|---|
| `value` | sets the field's value through the accessibility or DOM layer | plain ASCII, short, and the control says it has a settable value |
| `keys` | real keystrokes, one character at a time | the text is not plain ASCII (Telugu, Devanagari, an emoji), or the control has no settable value |
| `paste` | clipboard plus one paste | the text is longer than 200 characters |

The others stay as fallbacks in the order `value`, `keys`, `paste`.

## Focus is verified before anything is typed

The field is found as an element, focused, and then the focused element is read
back. If focus went somewhere else, **nothing is typed at all** and the answer says
which window actually had focus. That is what makes the wrong-window correction
possible: the mistake is caught before the text lands, and if it did land, the
correction removes it from that window first and retypes in the right one.

## Measured on this machine, 2026-12-16

Headless Chrome 159 through the browser's own protocol, a real input element, text
read back and compared. A short sentence (45 characters) and a paragraph (270
characters):

| route | characters | milliseconds | characters/second | exact read-back |
|---|---|---|---|---|
| value set | 45 | 5.14 | 8751 | yes |
| insertText (paste) | 45 | 4.76 | 9457 | yes |
| one character per call (typing) | 45 | 63.79 | 705 | yes |
| value set | 270 | 0.45 | 596250 | yes |
| insertText (paste) | 270 | 1.30 | 207402 | yes |
| one character per call (typing) | 270 | 292.08 | 924 | yes |

Telugu `నమస్కారం, ఎలా ఉన్నారు` and the emoji `👍` came back byte-exact through both
the value route and the insertText route on this page.

What those numbers mean, said plainly:

- A sentence lands in about **5 milliseconds** by value or paste, and about
  **64 milliseconds** character by character. Both are fast enough to feel instant.
- A paragraph by paste is **1.3 milliseconds**; character by character it is
  **292 milliseconds**, which is the difference a user would start to feel. That is
  why a paragraph takes the paste route.
- The per-character route here is one protocol call per character, which is a
  *proxy* for real keystrokes and not the same thing: a real `SendInput` keystroke on
  Windows has its own cost, and it is not measured here.

## What is measured here, and what is not

| Piece | How it is proven | Status |
|---|---|---|
| Route choice by text and control | `tests/test_typing.py` | passing |
| Focus verified, and nothing typed when focus went elsewhere | `tests/test_typing.py` | passing |
| Read-back mismatch caught and retyped by another route | `tests/test_typing.py` | passing |
| Telugu and emoji exact through both routes on a real page | `tests/test_typing_cdp.py` | passing |
| Paste route for long text, and fallback when a paste fails | `tests/test_typing.py` | passing |
| Speeds in the table above | measured in headless Chrome, this box | measured |
| Real Windows keystrokes (`SendInput`) into a native app | needs Windows | **unexecuted** |
| Reading the value back from a native control over UIA | needs Windows | **unexecuted** |

The wrong-window correction is **not implemented** in the engine. It was written once as
`repair.wrong_window_typed`, in a module nothing called, and that module has been
deleted rather than left in the tree looking like a safeguard. `drishti.typing` does
refuse to type when focus verification fails, so the wrong window is usually caught
before any text goes in; what is missing is the undo after the fact, which belongs in
the engine's typing path where a change can be verified.
