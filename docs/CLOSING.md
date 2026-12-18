# Closing things: the one fast path that asks first

**Open can be undone and close cannot, so open acts and close confirms.** That is the
whole distinction. "Close chrome" sits in the same lane as "open chrome" - no model, no
frame, no click - and it stops one step short of acting until he says yes.

`src/drishti/closing.py` parses the request, resolves the name through the same tables
"open" uses, counts the windows that belong to it, and asks. The answer to that question
is his next turn: yes closes, no leaves it open, and anything else is read as a new
instruction (the question is dropped rather than left standing, because a person who
says something else has moved on).

## Three permissions, not one

| what he asks | what happens |
|---|---|
| a window ("close chrome" with one window) | asks by name, then closes that window with `WM_CLOSE` |
| an app with several windows | says how many and asks. "Close chrome" with two windows is a choice, not a fact, and taking it costs him work |
| a force ("force close", "kill", "బలవంతంగా", "जबरदस्ती") | its own question, naming that unsaved work is lost, then `TerminateProcess` |

Force is never the fallback when a normal close does not work: a window that did not
close is reported, not killed.

## The app's own dialog is his answer to give

When an app puts up "save changes?", this module stops. It does not press Save, Don't
Save or Cancel. Pressing Don't Save is data loss; pressing Save writes a file he did not
ask for; waiting costs him one sentence. The interface has exactly two methods for a
window - `close` and `force` - and a test asserts that set, so a third one cannot appear
without someone deciding what it means.

## What is proven, and where

| Piece | How it is proven | Status |
|---|---|---|
| 8 close phrasings in English, Tenglish, Telugu script, Hindi script | `tests/test_closing.py`, `drishti open --selftest` | passing |
| "close the dialog", "close it", "close", a refusal: not this lane | `tests/test_closing.py` | passing |
| Nothing is closed before the answer; the question names the count | `tests/test_closing.py` | passing |
| A confirmed plan closes exactly the windows it named, and force forces | `tests/test_closing.py` | passing |
| The module cannot press a button in a save dialog | `tests/test_closing.py` | passing |
| `EnumWindows`, `PostMessage(WM_CLOSE)`, `TerminateProcess` | needs Windows | **unexecuted** |
| The question and the yes/no loop through a real session | needs a client and Windows | **unexecuted** |

`drishti open --selftest` prints the close rows with the open ones, so the one list he
reads covers both verbs.
