# Practice: the first thing a person can finish

A first run had five things in the way - the hotkey, the model, the mode, the phone and the
first task - and only the last one shows the product doing anything. Everything else is
setup, and setup that comes before the first success is setup people walk away from.

Practice moves the first success to the front. It is a canvas inside Drishti's own page:
three controls, three sentences, and the three things the real product does.

    python -m drishti.client --practice            # open it
    python -m drishti.client --practice --no-open  # print the address instead
    python -m drishti.client --practice --practice-json   # the record, as JSON

The packaged client takes the same three flags (`drishti-client.exe --practice`). It needs
no brain, no session, no model, no key and no network: it starts the same loopback server
the first run uses and opens one page.

## The three lessons

1. **Hold the three keys.** Ctrl+Alt+Space, pressed together and held. Read from the page's
   own keydown events, so nothing is registered with the system and no permission is asked
   for. On the real thing the chord is global; here it only counts while the page is in
   front, and the page says so.
2. **Say what you want.** A sentence is typed into a box. A small grammar reads three of
   them; a model reads anything you say, which is the one thing here that is not the real
   thing, and the page says that too.
3. **Watch it press the control you named.** The name is resolved by `byname.find`, the
   resolver the product clicks with, over a table of boxes the page measured itself. The
   line is the protocol's own (`press #2`, `type #1 "hello"`), read back through
   `lines.parse`. The press goes to the centre of the box the name resolved to, and the page
   reports which control was actually at that point.

A task is done when the canvas shows the change that control was asked to make - and not
when a click was sent. A box somebody ticked by hand before saying the sentence does not
count, a press that lands over another control is a miss, and a typed word is judged on
what the field says.

## What it deliberately does not do

- **It does not touch the desktop.** The press is the browser's own activation of the
  control at that coordinate. The pointer is never moved, no input is posted, nothing
  outside the page is read or written, and no permission is requested. Teaching "it clicks
  the button you named" by clicking a stranger's Notepad is how a first run leaves
  somebody's work half-finished.
- **It does not use a model, a key or a network.** The sentences are read by a grammar of
  three, and the practice never probes a provider. `tests/test_practice_page.py` finishes
  the whole practice with every non-loopback connect raising.
- **It does not stand in for the first real task.** It ends by naming the key, the exact
  command that sets it (`setx OPENROUTER_API_KEY "sk-or-..."`), the local-model path, and
  what to do with the three keys on the real thing.
- **It does not mark the setup page as seen.** A person who practises and closes the window
  still gets the page that says where the key goes.

## The number

`practice.json`, in the state folder (`%LOCALAPPDATA%\Drishti` on Windows), written when the
last task is verified:

```json
{
  "install_at": "2026-12-18T07:40:01+05:30",
  "install_source": "installer",
  "chord_at": "...", "completed_at": "...",
  "seconds_install_to_first_task": 78.1,
  "seconds_hold_to_first_task": 4.2,
  "seconds_in_practice": 5.1,
  "tasks": [{"task": "tick", "line": "press #2", "hit": "practice-done", "verified": true}],
  "needed": {"model": "none", "network": "none", "permissions": "none"}
}
```

`install_source` says what the number is anchored to, and there are three answers in order of
how much they are worth:

| source | the anchor |
| --- | --- |
| `installer` | `%LOCALAPPDATA%\Drishti\installed-at`, written by the installer when it finished |
| `first-launch` | this profile's first launch, written once and never rewritten |
| `process-start` | neither file exists, so the anchor is now and the record says so |

The installer writes local wall-clock time, so a daylight-saving change between install and
practice would skew the number by the size of the jump; the record carries the offset it
measured so a reader can see which clock the two ends were read on.

`--practice-json` prints the same record, and exits 0 only when the canvas was finished
(status 11 when it was not), so a runner reads the same measurement a person sees.

## What has actually run

- `tests/test_practice.py`: the grammar, the resolution, the change check, the record and
  the anchor, with no browser and no server.
- `tests/test_practice_page.py`: the page behind the same door as the first run, and a whole
  practice finished over the API with no key in the environment and no connection to
  anything but loopback.
- `tests/test_practice_browser.py`: a real headless Chromium at 420x900, the three keys held
  through the browser's own input pipeline, the sentences typed as keys, the presses landing
  where the resolver pointed. On a machine with no Chromium it skips with the browser's own
  words.

Nobody has sat in front of a Windows laptop and done it yet. The browser test drives the
page the way a person does, but a script is faster than a person, and the number it prints
is a floor for the flow rather than a measured first run.
