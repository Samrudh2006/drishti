# Changelog

Newest first. Versions follow the tags in this repository.

## 0.2.0

**Not published.** `0.2.0` is the number in the tree (`src/drishti/__init__.py`), and the
tree is ahead of the last tag. What a person can install today is
[v0.1.9](https://github.com/Samrudh2006/drishti/releases/tag/v0.1.9), which is the last tag
and the only release. Nothing in this section has shipped yet.

- **One line installs it, on Windows today and on Linux as soon as a release carries the
  tarball.** `scripts/install/install.ps1` resolves the newest release from the GitHub
  API, downloads the installer with the `.sha256` published beside it, refuses the
  download unless the two digests agree, and runs it silently for the account - no
  administrator, no winget, no tag written into the script. `scripts/install/install.sh`
  is the same for the Linux tarball: it refuses on anything but Linux x86_64, checks the
  tarball against its published digest, and hands it to the installer inside it, which
  needs no root and writes only under XDG paths. Both say one sentence and stop when the
  digest does not match, when the release publishes no digest, when there is no network,
  and when the platform is not the one the script is for. `docs/INSTALL.md` is the page,
  including why winget is not the front door while its manifest is in review.
  `tests/test_install_scripts.py` proves the shell script's refusal by putting a `curl`
  of its own first on PATH; the PowerShell script has never run on Windows, and the test
  says so rather than implying otherwise.

- **The machine remembers the work it did, and repeats it only when the screen still
  matches.** A run that finishes is written down - the words that asked for it, the app,
  the window, every step that reached the screen, how it ended - in
  `~/.drishti/work-memory.jsonl`, one JSON object per line, owner-only, bounded to the
  last 200 records and 30 days with the newest ten always kept. A step is a command that
  means the same thing tomorrow or a control named by its role and its name; a coordinate
  is never stored, so there is nothing to replay at a stale pixel, and **what was typed is
  never stored either** - only the control it went into and how many characters, because
  a memory that kept keystrokes would be a keystroke log of everything typed into Drishti.
  A run that typed is still repeatable: the typing step is a gap the repeat asks for, and
  the person supplies the words.
  "do that again" resolves to the newest run that finished in the app in front (or the
  newest anywhere, named with its time and app), re-finds every control through the
  recovery ladder, and refuses with the step that stopped it rather than planning
  something fresh that would look like the same work. A run the person stops is recorded
  as a correction, and the next task in that app is told to do that step differently.
  `drishti memory` lists, shows, finds, forgets (loudly: how many, and which apps) and
  takes a correction in the person's own words. `drishti again` refuses in one sentence and
  names the run: repeating drives a screen, so it is the window's command. Driven end to end by the real `SessionOurBrain` in the suite; not yet run against a
  live Windows desktop.

- **The skills library goes from nine to twenty-five, and the four jobs it cannot do are
  written down.** A skill is a folder with a `SKILL.md`: a name, the phrases that select
  it, and the steps the planner follows, so a class of task costs a file rather than an
  engine change. Thirteen new ones ship, each written against the verbs this build
  actually has and each with a `Does not handle` section that refuses in a sentence
  instead of guessing: `apply-to-a-job` (fills only what is in a facts file he owns, leaves
  every unknown field empty and names it, stops before Submit), `mail-brief`,
  `draft-a-reply`, `draft-a-message`, `check-my-repo`, `read-a-long-document`,
  `summarise-a-spreadsheet`, `compare-two-documents`, `read-the-error`,
  `translate-the-screen`, `tidy-a-folder`, `find-in-files`, `find-large-files`,
  `focus-session`, `quiz-me`, `catch-up-on-chat`, `upload-my-work`. Two of the old
  nine are not what they claimed: `inbox-on-autopilot` declared `needs: gmail` and called
  `drishti.inbox.triage`, but nothing in this build feeds a mailbox - `capabilities.PROVIDERS`
  is empty and `open "mail"` opens Gmail in the browser - so it is retired and its job is
  `mail-brief`, which reads the inbox on screen; `daily-report` said "write a report about
  today" with no source of truth, and now reads `git log` in the repository he names. The
  page in `docs/SKILLS-AND-LEARNING.md` names the four jobs the product looks like it can
  do and cannot - screenshot to a file, collecting receipts, a timer that comes back, and
  appending to a note - with the two capabilities the library needs next (a capture-to-file
  verb and an append mode for `write`). `tests/test_skill_library.py` holds every skill to
  the four bars: a real job, steps that parse, a refusal section, and a stop before
  anything that commits the person. The library has not been driven on a real desktop; what
  is proven here is that each skill loads, that each trigger phrase selects its own skill
  and no other, and that every step written as a command is a command the grammar accepts.

- **Background mode really posts to the app, and says what it did.** The mode was
  offered to anyone who named an app, and the shipped Python client carried every line
  out with `SendInput`: the pill promised "your pointer stays yours" while the pointer
  moved. The client now posts the window messages a real mouse and keyboard produce
  (`act/background.py`, `act/win_post.py`) to the windows the target app owns, checked
  by pid *and* process creation time, and the mouse messages are resolved from the point
  the line planned - a point over another app is refused and names both programs rather
  than clicking whatever is there. Three answers are possible and all three are
  reported: `posted` (nothing moved), `input` (the app would not take the messages, or a
  typed field never showed the text, so the line ran with the real pointer and the ack
  says the pointer moved and why), and `refused` (a chord, a drag, a bare move: the
  line needs the keyboard or the pointer by its nature, so it does not run and the
  sentence names the app and the reason). A client with no posting path refuses the
  mode instead of carrying it out with the pointer, and the mode is only offered when
  both halves exist. The step's detail and the journal carry the same sentence, and the
  pill puts a short form under the row ("no pointer moved" / "took the mouse: ...") so
  the promise is checked per step, not asserted per run. Drive mode is untouched: a
  line the person is watching still moves the pointer and takes the keyboard, and the
  tests say so. Executed on Linux against a fake desktop; the Win32 calls are
  type-checked and not yet run on a real Windows desktop.


- **A pixel click on a control that has a name is refused, and the journal says how
  every line aimed.** "Acts by name" was a prompt preference plus a refusal for a bad
  element number: nothing counted element lines against coordinate lines, and nothing
  stopped a click at pixels that landed on a button the table already numbered. Now the
  loop writes `by: name|pixel` on each journal line from the decision itself, so
  `drishti journal` prints the count out of the record rather than out of the line text;
  and a `click`/`double` at a pixel whose point is on a control the role table says can
  be clicked, in a table the client can resolve, is refused with the number in the
  sentence (`the point (320, 20) is on button "Save", which is #2 in the table`). Four
  cases keep it honest: `move`/`drag`/`scroll` have no name form, a client that cannot
  act on elements is not asked to, a table with no id is not enough, and a pane, cell,
  document or terminal is not a control to name. No production number exists yet - the
  counter starts at the first run after this lands - and the repo's own fixtures are not
  reported as one.
- **The element path has a platform.** The session read a tree only when the client was
  on Windows, so `structure/atspi_linux.py` was written, tested, and called by nothing;
  and the Python client never sent `ax.elements`, so a brain that is not on the client's
  machine had no table at all. Now the session reads through `structure.reader` on
  Windows (UI Automation) and Linux (AT-SPI), the client pushes the table it reads beside
  its frames (at most once a second, `unchanged: true` when the tree is the same, nothing
  at all when the reader fails), and the two cases with no table say so where the planner
  reads it: a brain on another machine cannot read the client's tree, and a desktop with
  no reader has none - an empty table must not read as "this screen has no controls".
- **An element line says what changed, and is counted.** The accessibility seam reported
  how an element was acted on (`ax-press`, `ax-focus`, `ax-insert`) and nothing about
  whether it changed: a press that did nothing and one that opened a dialog read the same.
  Every element line now takes a reading of that element before and after - its value
  where the client can read one - carries the same three answers a coordinate line
  carries, and is counted in the same tally, once. The read cannot land on a password
  field: the element comes from the table this client built, which never lists one, and
  the Windows act path already refuses that read. The Windows `observe` itself is not in
  this commit because that file belongs to the capture and element-tree lane, so the
  Windows backend reports element lines as unobservable until it lands.
- **A run says how much of what it did it saw, and drive mode names its window.** The
  session's tally is printed when a run ends - attempted, posted, refused, and of the
  posted, how many with the effect observed, how many with nothing changed, how many
  unobservable - and "attempted" now means a line that wanted to post, so a refusal at
  the safety gate or for a missing frame mapping counts as refused instead of vanishing.
  Drive mode, which acts where the pointer is, resolves the window under the point before
  it posts, names it in the result ("notepad.exe (pid 4242)") and refuses only when no
  window is there at all; background mode names the window it posted to. Type-checked for
  Windows, tested on Linux, run on neither.
- **An action's result says what changed, not that a call returned.** The input path
  reported how a line was posted - `pid-events`, `hid-events` - and nothing about
  whether the click landed or the field took the text. Every posting line now takes a
  reading of the target before it posts and after (the focused window, the caret, and
  the focused field's text where a backend can read it without touching a password
  field), and the result carries one of three answers: what changed, named in a fixed
  order; nothing changed, which the brain decides about; or this backend cannot see the
  target, which is never counted as an effect. A per-session tally keeps attempted,
  posted, refused, observed, unchanged and unobservable apart, so a run can say how much
  of what it did it actually saw. Dry-run and guide attempt nothing at all, which is now
  two tests rather than a comment: the tally stays at zero and the fake desktop panics if
  a backend is reached. The Windows backend reads the focused window and caret from the
  target's UI thread; it does not read a field's text, because that read needs UI
  Automation and a password check the input path has not made. Type-checked for
  Windows and tested on Linux; nothing in it has run on a real Windows desktop.

- **A picture request gets a picture, or one sentence saying why not.** "generate an image
  of a donkey" was answered by the artifact lane with kind `png`, which `write_png`
  rendered as a text card: a file named `donkey.png` full of words, reported as "I made
  it". A poster is words laid out and stays the right answer to "make a poster", "a
  banner" and "a cover"; `image`, `picture` and `graphic` now go to
  `providers/image.py`, which asks an image service for the picture and decodes the reply
  before saving anything - a format this build can name, at least 64 pixels each way -
  and otherwise refuses in one sentence that names what went wrong: an empty reply, an
  HTML error page, a rate limit, a paid plan, an address that cannot be reached, or no
  address set at all. A save that fails leaves no `.part` file behind, and a reply that
  is not PNG is re-encoded once so the file's own name is true.

  Two shapes sit behind the same call, because two kinds of service draw: one GET with
  `{prompt}` in the address, and a posted job polled to completion (Stable Horde, the
  public anonymous key, open source, no account). `config.image_route` is the address
  and it is empty by default, so a picture request is a refusal until somebody names
  one: the free one-GET route stamps its own logo in the corner (measured with and
  without its `nologo` parameter - 5 to 7 percent near-white pixels in the bottom-right
  crop against 0 in the bottom-left) and allows one picture every 45 seconds per
  network, and the free queue route measured at queue position ~900 and a 30-minute
  estimate. A branded picture is not one this product made, and a thirty-minute wait is
  not a default. The sentence that comes back with a picture says which address drew it
  and, for the queue, how long it waited; `drishti disclosure` lists the service with
  every other destination that receives something a person typed. Its 402 for the free
  tier's own limit is read from the body and reported as a wait, not as a paid plan.

- **The protocol document is written in our words.** 47 descriptions - the document's
  own and every payload and property that had one - were upstream's prose. They are
  rewritten against what the code does, and three of them were false: `started` on a
  command result said "the brain's spoken-turn clock stops here" and no brain code reads
  it (the client sends it now, and the turn is still timed from the acknowledgement);
  `ax.query` said an answer without a target holds "the frontmost app's elements" and
  neither client in this tree does that (the Rust one answers empty, the Python one does
  not answer at all); and `AnswerInsert` named an error code, `insert`, that the document
  never defines, though the brain does send it. Two `x-draw` sentences said "TODO: not
  implemented" and "this Mac"; they say what the Windows and Linux clients do instead.
  `AXElement.help`, `.ancestor` and `.dialog` now say they are carried and left empty by
  the readers we have, so the record does not claim a field we never populate.

- **The protocol document is generated now, and it says two events it used to leave
  out.** `protocol/drishti-protocol.v1.json` was upstream's text under our name: 48
  payload definitions, every one of them hand-maintained beside a Rust crate that
  carried a different subset. It is built from `clients/protocol/src/spec.rs` by
  `cargo run -p drishti-protocol --bin schema`, and `clients/protocol/tests/spec.rs`
  fails if the file and the table disagree by a byte, if a payload in it has no type,
  or if a property of one is missing from the other. Generating it fixed a defect the
  hand-written document had: the envelope's `type` listed 38 event names while `$defs`
  defined payloads for 40, so `consent.reply` and `consent.request` - two events the
  brain and the client already send - were not in the enumeration a validator reads.
  The envelope's 35 hand-grouped branches are one branch per event now, 40 of them,
  derived from the same registry the crate dispatches on. Nothing the old document said
  was dropped: every payload, property, example, `x-` block and Swift type name is
  still there, checked definition by definition before the file replaced it.

- **The wire contract is ours: one type per payload, and the fields that used to go
  missing.** `clients/protocol` was upstream's crate of event-name constants and two
  half-definitions of each payload - the client's side a subset, the brain's side the
  rest - and its own spec test failed on main: the document had gained `started` on a
  command result and `is_password`, `native_focus` and `native_focus_id` on a client's
  focused field, and the client's types refused them. It is `drishti-protocol` now, one
  type per payload of `protocol/drishti-protocol.v1.json` used by both ends, and it
  carries the parts of a contract that were missing from it: the event registry (40
  names in one table, which the dispatchers and the document are both checked against);
  the media header and the frame limits (a text frame over 1 MiB or a media frame over
  8 MiB is refused before it is parsed, where the header used to live in a client's core
  with string errors and no limit); the endpoint and the version (a `v2` brain is refused
  by name instead of half-parsed, and two ends settle on the lower minor); the handshake
  (nothing but `session.create` and `session.created` before a session exists, and one
  session per socket); and a closed set of 16 refusal codes a peer can branch on, with
  the document's ten client error codes as a type. `clients/protocol/tests/spec.rs` holds
  the document and the crate together: 44 payload definitions, 182 properties, 50
  examples round-tripped, 40 events, and a property the document does not define refused
  on every payload. Upstream's crate carried 31 of those 182 properties nowhere - 21
  missing from a type that existed, and 10 in four payloads it had no type for at all.
  The client core follows: it now carries `started`, `unavailable`, `ax_focus`,
  `windows`, `help`, `ancestor`, `dialog` and the rest, and says in the element table
  which of them its readers cannot fill rather than dropping them in silence. 60 of the
  84 files under `clients/` are still byte for byte upstream's, and none of the crate's
  own files names the upstream project any more.

- **The vendored gate crate is deleted, and the gate the product runs is the Python
  one.** The vendored crate at clients/brain/gate was upstream's first Rust brain part: a
  port of the safety gate's deny and key-combination rules, eight files and 1,231 lines,
  most of it a 2.2 MB fixture of recorded Python verdicts. Nothing here built, imported or shipped it. No
  crate in `clients/` named it as a dependency, asking the workspace which packages depend
  on it named only the crate itself, and no workflow ran `cargo test`, so its parity test -
  the one thing that read it - never ran on a push. It was also already red at `main`:
  `deny_templates_match_python_on_every_swept_code_point` failed, so the mirror that
  existed to keep the two gates agreeing had stopped agreeing. It goes with its workspace
  member entry, its two workspace dependencies (`regex` and `fancy-regex`, whose only user
  it was) and the three `profile.dev.package` overrides that existed so its parity test
  could finish. The gate is `src/drishti/engine/safety.py` with `gate_rules.py`, and the
  tests that cover it pass unchanged (187 in the gate and safety files). `Cargo.lock` loses
  four packages and gains none.
- **Two endings that were about the wrong thing.** A run used to end after three refused
  lines anywhere in it, which punished a long task for one stray line; it now ends after
  three turns in a row where every line was refused, and the sentence says exactly that.
  And a task that opens an app now waits for that app: after an `open` line, the next turn
  is decided on a frame taken after the app the line named is the one in front, inside the
  same window (`app_response_timeout_s`, 1.5 s) the settle wait already used, with a line
  in the brain log when the window runs out. Nothing about input changed: the client still
  types into whatever has focus, and a link or a document is not waited for because neither
  names the app that will come up.
- **The first picture of the screen waits for a yes.** A capture is the one thing in a
  run a person cannot take back, and it used to happen on the first task with nobody
  asked: the page said "it looks at the screen" and that was the whole of it. The
  session now asks before the first frame, and the question is the disclosure itself -
  `disclosure.text`, line by line, naming every service that would receive the screen
  or the microphone - rather than a shorter sentence about it. The yes is kept per set
  of recipients in `consent.json` under the data folder, so naming a provider or moving
  the planner to another address asks again while running the same setup twice does
  not. A question that is never answered, a client with no panel to show it, and a no
  are all the same answer: the run does not look, and says so. A scripted planner is
  not asked (it never reads the screen, which is what the fixtures and CI run),
  `DRISHTI_CONSENT=yes` or `no` answers for a bench, and the panel carries the question
  on a card above everything else, because closing the page is not an answer. The
  installed client builds the page on every run now, not only the first, so the
  question always has a surface. Two protocol events carry it: `consent.request` and
  `consent.reply`. Nineteen tests in `tests/test_consent.py`; the card was rendered in
  Chrome at 980 by 1400 and read before this was written.
- **A Windows shell command is refused however it was launched.** The deny check read a
  command only where it looked like one: the start of the text, after a separator, or
  right after `cmd`, `powershell` or `pwsh`. `%COMSPEC% /c del x`, `$env:ComSpec /c rd
  /s /q x`, `cmd /e:on /c del x`, `cmd,/c del x`, `powershell -w hidden -enc AAAA`,
  `powershell -w hidden -Command Remove-Item x`, `set x=del&& call %x% x`, `d^el x`,
  `d"e"l x` and `& ("Remove"+"-Item") x` were each typed into the gate and allowed.
  `engine/windows_shell.py` adds the two things every one of them needs and nothing
  else: the readings a shell would actually run (a caret or a backtick dropped, quotes
  inside a word taken out, a built name put back together, a variable inside a word
  taken out) and the command positions the pattern does not know about (after a shell
  word or `call`/`do`/`then`/`else`/`start`, past the switches that carry a value, and
  after a `set` assignment). Each position is handed back to the same pattern as a line
  that begins `cmd /c `, so the list of what is dangerous stays in one place, and every
  reading is an addition: the raw text is still read, so nothing refused before is
  allowed now. The pattern's word end also takes `&`, `|` and `,`, which cmd splits
  words at, so `del&&x` is read as `del`. The twelve cases in
  `tests/test_windows_shell_deny.py` fail on the tree before this change. The vendored
  Rust gate that mirrored the Python pattern took the same word end; the launch scan was
  never ported to it, and that crate is deleted in the entry at the top of this section.

## 0.1.9 - 2026-12-19

- **Music is the daily case, so it is driven the way he actually talks.** "play
  kesariya" with no app named now plays it on the player that is already playing, or
  on YouTube, instead of falling to a sentence about an unnamed player; "play
  something telugu" and "telugu paata vey" become one playlist search rather than a
  search for the words themselves; a play that starts a different player pauses the
  one that is playing first, because opening a second player does not stop the first;
  a play with an app named and no song opens that app before pressing play, so it does
  not toggle whatever was playing; volume is a step of five presses, two for
  "konchem", because one press moves the system volume 2% and reads as nothing; a stop
  the player ignores is paused and then reported as still playing; and a play with
  nothing playing is a refusal rather than a tick. A query written in Telugu or Hindi
  script now confirms against a Latin title through the romaniser, so the right song
  is not reported as unconfirmed - and a resolved YouTube play is confirmed against the
  title of the video it opened, so the confirmation does not depend on transliteration
  at all and cannot tell the user "I could not tell if it started" about a video it
  demonstrably opened. The Tenglish and Hindi phrasings he actually uses
  ("kesariya vey", "paata maru", "venakki paata", "konchem penchu") are in the fixed
  set, now 53 rows, and `tests/test_media_daily.py` runs the eight daily requests end
  to end in all four ways he says them. `drishti media --keys` builds the same router
  the session does, so the check exercises the fast path rather than the old callback
  route. **Unexecuted on the machine this was built on:** every syscall - the media
  keys, the SMTC read, `os.startfile` - and what two real players do when one is
  paused for the other. Method and limits: `docs/MEDIA.md`.
- **A watch is a condition, not a clock.** "Tell me when this appears" is now
  `drishti watch "download complete" --window Chrome`, `--title` for a window opening,
  or `--file ~/Downloads` for a download finishing. A sighting has to survive to be
  spoken: two independent reads at least two seconds apart, absent from the baseline
  read, and for a file, a size that has stopped changing. Words match whole, in English
  and Telugu, so "error" does not fire on "errors". Every read is passive - window
  list, accessibility walk, folder listing - and a test checks the module's imports
  rather than its docstring, because the promise is that it never takes the screen.
  **Unexecuted on the machine this was built on:** the Win32 window list and the UI
  Automation text read, which are exercised by the Windows live test rather than here.
  Method and limits: `docs/WATCH-AND-HANDOFF.md`.
- **A stopped task can be handed back.** When a run stops without finishing and
  something went out, `handoff.json` keeps the task, the ending, the lines that ran
  (sent apart from verified) and a reading of the desktop. "Continue" then resumes it:
  nothing moved means the task runs from the screen as it is with the verified lines
  dropped rather than repeated, anything moved means the remaining plan is dropped and
  the planner decides again, and a journal that does not follow refuses instead of
  guessing. `drishti handoff` shows what is waiting and what changed since.
  **Unexecuted on the machine this was built on:** the window list and the focused
  field read, which need a Windows desktop. Method and limits:
  `docs/WATCH-AND-HANDOFF.md`.
- **The action journal can be asked a question.** "where did I put that file", "ninna
  em chesanu", "నిన్న ఏం చేశావ్", "when did I last open chrome", "which files did I change
  on Tuesday" - `drishti recall` answers from the journal's own lines, with no model and
  no screen, and `drishti do` answers the same questions through the instruction lane. A
  day, a weekday and an explicit date are read in English, Tenglish and Telugu script,
  and the connective sentences answer in the language the question was asked in. Three
  rules decide what an answer may say: it is in the record or it is not an answer; a path
  is checked against the disk and printed as gone when it is gone; a dry run is reported
  as planned rather than as things that happened. What the journal cannot say - the file
  a `type` went into, an app opened by hand, a save - is said as a gap rather than filled
  in from the nearest line. The six questions, the three languages and the refusals:
  `docs/HISTORY.md`. **Unexecuted on the machine this was built on:** a live Windows
  session's journal. The loop, the reader and the command are tested end to end with a
  scripted screen; there is no desktop or client on the build machine.
- **Skills reach the planner, and the machine learns from its own failed lines.**
  Two things make the second attempt at a job better than the first, and neither is the
  model. A skill that covers the task now has its steps put in front of the plan, in
  both prompt builders, with a stricter match than `skills.match()`: a trigger phrase has
  to be in the request whole, or every content word of one has to be - loose overlap put
  the form-reading skill on "what is the weather". And every failed line is written to
  `<data_dir>/lessons.json` (per app, verb and error code, capped, atomic, owner-only),
  with one line saying what to do instead; a line that fails and succeeds on the retry
  records that, because the retry is the only evidence about what actually fixes that
  code. Only the error code is kept, never the client's sentence, which can carry what
  was typed. `drishti lessons` prints them and `--forget <app>` drops them;
  `drishti skills` reads every root (the user's folder first, then the ones the build
  ships) and an import lands in the user's folder so an update does not replace it.
  The skills are also bundled into the brain exe, which they were not: a frozen build had
  no `skills/` beside it, so "built-in skills" was a claim only a source checkout could
  keep. **Not proven here:** a desktop run. The store, the matching, both prompt
  sections and the session's recording are tested on Linux; no test touches a window.
  Method and limits: `docs/SKILLS-AND-LEARNING.md`.
- **Closing is in the same lane as opening, and asks first.** "close chrome",
  "notpad close chey", "క్లోజ్ చెయ్", "बंद करो" - no model and no plan, but nothing is
  closed until he says yes, because open can be undone and close cannot. An app with
  several windows says how many and asks rather than choosing; a force close has its
  own question and is never the fallback for a close that did not work; and the app's
  own "save changes?" dialog is his answer to give, so the close stops there and says
  so rather than pressing a button. `drishti open --selftest` now covers the close
  phrasings too. **Unexecuted on the machine this was built on:** `EnumWindows`,
  `PostMessage(WM_CLOSE)` and `TerminateProcess`. Method and limits: `docs/CLOSING.md`.
- **Opening things is a fast path, not a plan.** `src/drishti/opening.py` resolves a
  spoken name to the program, the site, the Windows settings page or the folder it is,
  and the instant lane writes that one line: no model, no screenshot, no click. It
  answers the way he talks - "crome", "notpad", "yutub", "settigs", in Telugu script
  and Hindi script as well as English - because the match is on the consonants, which
  is what survives an accent. A wrong launch is worse than a refusal, so the fuzzy
  match is bounded: a name must be exact, clearly the best, or a close misspelling of
  exactly one thing, and anything else is a question or a sentence. The installed-app
  list is scanned once a day and cached. `drishti open "crome"` resolves without
  opening; `drishti open --selftest` runs 40 real phrasings against this machine and
  names the ones that did not resolve. **Unexecuted on the machine this was built on:**
  `os.startfile` and the scan of a real Windows Start Menu, App Paths and install roots.
  The tables, the matching, the sentences and the caching are tested; the two syscalls
  are not. Method and limits: `docs/OPENING.md`.
- **Music and video are a lane of their own.** A media command no longer goes to the
  planner: the media keys change playback with nothing focused, and a named song on
  YouTube is the top result's `watch?v=` URL, read from YouTube's own search page and
  opened, so the player starts it. Spotify and YouTube Music open their own search,
  and Spotify's confirm key is pressed only when Spotify owns the focus. Every path
  ends at the system media session, so a track it cannot see is reported as the search
  it opened rather than claimed. `drishti media --selftest [--keys]` runs 38 spoken
  commands in four languages and prints the route, the cost and the outcome of each.
  Measured on the build box: the YouTube search page in 621-886 ms with the right top
  result, including a Telugu-script and a Hindi-script query. **Unexecuted on the machine
  this was built on:** `SendInput` for the media keys, the SMTC read, the foreground
  check and `os.startfile`. The routing, the arithmetic and the sentences are tested;
  those four syscalls are not. Method and limits: `docs/MEDIA.md`.
- **Practice**: a first-run canvas with no model key, no network and no permission, so
  the first thing a person meets is the product working rather than five steps of setup.
  Three lessons - hold the keys, say what you want, watch it press the control you named -
  resolved by the same resolver the product clicks with, over boxes the page measured
  itself. It writes `practice.json` with the number that matters, install to first
  completed task, and what that number was anchored to. `--practice` runs it; the
  installer now records when the install finished. Method and limits: `docs/PRACTICE.md`.
- `drishti journal`: the action journal read back in order, as text or as one
  self-contained page, with the hash chain checked line by line and every line that
  carries no frame evidence saying so. Read-only: it sends no input, calls no model,
  looks at no screen, and writes nothing but the page it was asked for.
- `drishti undo [--last N]`: the last action the agent took, or the last few, taken back through the same
  executor a live run uses. A typed line is reversed exactly - one backspace per character, the field read before
  the first press and after every one - and the reversal is written into the same hash-chained journal as its own
  line. A click, a key press, a drag, a scroll and an open cannot be taken back by this program, and each says so
  with its reason; a click that changed nothing is passed over, so the last thing still on the machine is the one
  before it.
- The action journal is kept for every served session, not only when `log_sessions` is on: it is the record of
  what the agent did and the file undo reads back. `log_sessions` still turns on its own per-session timing log.
- `docs/SCORECARD.md`: the 45 rows this project is measured on, each with the
  command, file, URL or run id behind it, and seven rows marked unmeasured
  rather than counted as passes.
- A `Makefile`, because `pyproject.toml`, `clients/rustfmt.toml` and
  `clients/deny.toml` all name a make target and the file did not exist.
- `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, issue templates and a
  pull request template, so GitHub's community profile reads 100 instead of 42.
- CodeQL over python and rust, and Dependabot alerts without Dependabot pull
  requests: the repository's Contributors page has to show one name.
- `windows-zip.yml` builds one download that runs by itself and keeps it as an
  artifact, without publishing it.

## 0.1.0 - 2026-12-17

First Windows client build that passed the check.

- A frame is masked before it is encoded, and a password field it cannot rule
  out is not sent (226e1b7).
- The client stamps the frame's capture time, not its send time (8d119dd), so a
  stale frame delivered late is no longer evidence that the screen changed.
- The check can require the line the instruction asked for, so a transcript is
  not mistaken for the work (268845c).
- Disclosure covers every service that receives a screen, a word or a voice
  (9aef418).
- A cancelled task is recorded as stopped, not as done (96b00bb).
