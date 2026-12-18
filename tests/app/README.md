# The app's own pages, in a real browser

The site suite (`tests/site`) drives `docs/`. This suite drives the **client**: the
first-run page and the practice canvas, which `src/drishti/client/setup.py` serves from a
real loopback HTTP server. Each spec starts that server through the client's own entry
point (`python -m drishti.client --practice --no-open --practice-json`), reads the
address the server printed, and then talks to it exactly as a person's browser does.

Nothing here reaches into Python. Every assertion is either a browser fact (a title, a
value, a visible card) or a fact the server reported over its own HTTP API, and the last
one is the client's own verdict: the process exits 0 only when the canvas was finished,
and prints the record it wrote to disk.

## What it drives

- **The first-run page** (`/s/<token>/`): loads, its rows fill from `/api/state`, and the
  hotkey and mode it shows are the ones the server reports.
- **The door**: a request without the run's token gets `404 no such page`; the token'd
  address answers `200`. The page is served to the PC it runs on, and this proves the
  refusal rather than assuming it.
- **The practice canvas** (`/s/<token>/practice`): the whole lesson, driven by real keys
  and real typing - the chord held in the window, then the three sentences, each of which
  makes the page press the control it named and report the result. The spec asserts the
  control changed, the page's log says it was verified on the canvas, and the client
  process exits 0 with `done: true` in its record.
- **A refusal**: a sentence that names the wrong control is refused, and nothing is
  pressed. A page that pressed anyway would pass a test that only checked the good path.

## What it cannot drive, and why

- **The pill** (`src/drishti/pill`, Tk): a native window, not a page. A browser cannot see
  it, click it or photograph it. Proving it needs a real desktop, which is what
  `windows-engine` and `client-exe` are for.
- **The desktop actor** (`src/drishti/actor.py`): SendInput, UI Automation and window
  capture. Not DOM. The practice canvas exists precisely because it can teach and check
  the same three verbs without a desktop.
- **The brain's websocket session**: the protocol between client and brain
  (`/v1/session`). It is not HTTP and not a page; `tests/test_engine_*.py` and
  `scripts/ci/windows_engine_session.py` drive it.
- **The setup page's POST routes that write to the machine** (`/api/use-key`,
  `/api/pull`): these save a key or start a model download on the machine running the
  test. The suite reads `/api/state` and the practice routes only, so a run cannot leave a
  key or a download behind.

## Running it

```bash
cd tests/app
npm ci
npx playwright install --only-shell chromium
DRISHTI_PYTHON=python3 npm test
```

`DRISHTI_PYTHON` picks the interpreter (default `python3`); it must be 3.11 or newer,
because that is what the client requires. The suite sets `DRISHTI_HOME` to a temp folder
for every spec, so the practice record lands there and not in the runner's own profile.
