# Opening things: the name he says, and the thing that opens

"Open X" is the request this user makes most often - mail, Chrome, Notepad, YouTube,
settings, anything installed - and it is the one where the screen is the wrong route.
Finding an icon and double-clicking it costs a screenshot, a plan, a click and a wait;
the shell opens the thing in about 300 ms.

`src/drishti/opening.py` turns what he said into the concrete thing to open, and
`instant.plan()` writes it into the one command line the client carries out. There is
no model in that path and no frame: the instant lane already starts `open` on a
partial transcript (`engine/early.py`), so the answer arrives while he is still
finishing the sentence.

## Three tables, one resolver

| kind | where it comes from | example |
|---|---|---|
| app | `launcher.py`'s index of this machine: Start Menu, App Paths, install roots, plus a built-in list of the shell's own tools | "notpad" -> `C:\Windows\notepad.exe` |
| site | a brand he names, which is an address and not a search | "yutub" -> `https://www.youtube.com` |
| settings | Windows' own `ms-settings:` pages, by what they are called | "bluetooth settings" -> `ms-settings:bluetooth` |
| folder | the known folders | "downloads" -> `%USERPROFILE%\Downloads` |

The app list is scanned once a day and cached at `<data_dir>/apps.json`; the scan is
what would otherwise make the first "open chrome" of the day slow.

## The rule: a wrong launch is worse than a clear refusal

Opening the wrong app is loud, slow to undo, and teaches him not to trust the product.
So a name resolves only when it is exact, or the clear best of several, or a close
misspelling of exactly one thing. Otherwise it asks which one he meant, and a name
nothing resembles is refused in one sentence that says what was looked for.

The close-misspelling rule is the part that has to survive his accent. Speech to text
writes what it hears: "crome", "notpad", "yutub", "settigs", "watsapp", "gogle". Those
are not edit-distance typos, they are the same consonants with different vowels, so
`_skeleton()` reduces a name to its consonant skeleton - c/k collapse, ph/f collapse,
doubles collapse, vowels go - and two names that share a skeleton are the same word
said twice. That is what makes "yutub" resolve, and what makes "teams" against "times"
ask instead of guessing.

The bounds, in numbers: a match must score at least 0.6, and must beat the runner-up
by 0.06 before it is an answer rather than a question. A word inside a longer name
loses to the shorter name by 0.08 per extra word, so "chrome" is Chrome and never
Chrome Remote Desktop.

## What is proven, and where

| Piece | How it is proven | Status |
|---|---|---|
| 40 real phrasings, English, Tenglish, Telugu script, Hindi script, including the misspellings | `tests/test_opening.py`, `drishti open --selftest` | passing (40/40 against a fixed app list) |
| A name nothing resembles is refused, in his language | `tests/test_opening.py` | passing |
| Two names one skeleton ask rather than pick | `tests/test_opening.py` | passing |
| An installed app beats a web player of the same name; "mail" is Gmail | `tests/test_opening.py` | passing |
| `ms-settings:` may be opened, and only in its documented shape | `tests/test_opening.py` + `open_links.py` | passing |
| The app list is cached for a day and rebuilt when stale | `tests/test_opening.py` | passing |
| `os.startfile` on a real page, folder or settings page | needs Windows | **unexecuted** |
| The scan of a real Windows Start Menu | needs Windows | **unexecuted** |

`drishti open "crome"` resolves and prints what it found without opening anything;
`--go` opens it. `drishti open --selftest` runs the fixed list against this machine's
own installed apps and names every row that did not resolve, which is the number that
matters on his laptop rather than on this one.

## Where the resolution runs, and why

In the session, on the machine that opens things. The brain and the client are the
same Windows machine in the shipped product. On a machine that is not Windows - the
harness, CI, a bench - there is nothing to scan, so `Session.opens_resolve` is False
and a name goes to the client exactly as it always did. That keeps the harness and the
CI runs honest instead of resolving "notepad" against a Linux desktop entry.
