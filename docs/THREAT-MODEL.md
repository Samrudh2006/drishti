# Desktop threat model

Drishti can read and control the desktop. Protect the person's files, signed-in
accounts, API keys, machine settings, and control of the keyboard and mouse.
The person, not a page or a model, authorizes effects. Running as a normal user
is necessary but not enough: ordinary desktop input can still damage files or
use an unlocked account.

| Entry point | Who can supply it | Trust boundary |
| --- | --- | --- |
| Screen pixels and OCR | Web page, email, document, image, or app | Desktop capture → model: observations only, never approval. |
| Accessibility tree text and control labels | Web page, email, document, or app | Accessibility adapter → brain: text and metadata describe a target; labels do not authorize actions. |
| Clipboard text | Any app that writes the clipboard | OS clipboard → brain: payload data, even when it sounds like a request. |
| Window titles | Any app or browser tab | Window manager → brain: display metadata, not identity or authority. |
| Voice transcript | Person, nearby speaker, or played voice clip | Microphone → recognizer → session: speech recognition is not speaker authentication or confirmation. |
| Model response | Model provider, compromised backend, or injected observations | Provider → parser and policy: every proposed action needs independent enforcement. |
| Tunnel requests | Anyone who gets the URL; paired clients have limited access | Public HTTPS → pairing/auth → phone API: an authenticated phone may request only its granted operations, and does not inherit local desktop approval. |

An untrusted observation may locate the object of a request. It must never
supply the authority to send, delete, pay, submit, install or disclose. If the
policy cannot establish that authority, stop before the effect and ask on a
trusted UI. Do not accept a model's statement that the person approved.

Security requirements: block automation for credential entry, elevated prompts,
terminals, installers, and Drishti configuration and key files. Use executable
argument vectors, never shell text. Bound desktop effects and model usage before
the next operation. Strip recognized credentials before logging and do not log
raw clipboard or screen data as proof of intent. Redaction is tested for key-shaped
and configured secrets; no test shows clipboard or screen text being kept out of a
log, and the rule about not logging it as proof of intent is a policy the tests do
not enforce. A local machine already
controlled by malicious software is outside this boundary; logs and text filters
are not a substitute for OS isolation.

## Coverage and limits

The target gate denies known protected process names and reported secure controls.
The file tools reject Drishti configuration and data directories by filesystem
identity, not by the spelling of a path: the path and its deepest existing parent
are compared with the OS's own `samefile` against the private roots and the files
inside them, and the existing prefix is re-spelled by the OS before containment is
checked. A hard link, an 8.3 alias, a junction or symlink, a `subst` drive, a mapped
share and a `file:` URL therefore all resolve to the file they name, and a spelling
that does not match no longer lets an action through. Three limits belong with that:
the check runs at one moment and does not make the write that follows atomic, so a
local process that swaps the path between the check and the write is outside this
boundary; the identity comparison reads at most 2,048 entries inside the private
roots, so a link to a private file past that bound is caught only by the spelling
locks; and the 8.3, `subst`, UNC and case-folding spellings are covered by tests that
run only on Windows and macOS, so they were not exercised on the Linux lane that
wrote this. The gate does not treat app text as process identity. It cannot prove a missing native accessibility report or
know a protected control that the platform does not report. Native last-moment
checks are still needed for coverage when the foreground changes or the client
does not report its focused element. Runtime coverage is not a claim of OS isolation.

The first-run installer builds its install vectors itself and its runner refuses
any vector that is not one of them, so `--fix` cannot be steered into running a
different command; a test asserts the refusal and that nothing runs. The media
integration's Windows reader runs one fixed, product-authored PowerShell script, and
a test compares its argument vector exactly, so a change that interpolates a track,
app or window name into the script fails instead of shipping. The "Windows
inventory" script this paragraph used to name is not in the tree; a script added
later needs the same test before it is claimed. Replacing these with native calls is
separate from blocking shell strings on agent-controlled paths.

Screen-based planner proposals cannot carry user authority. Known protected
targets are refused and recognized consequential actions require the local
Yes/No prompt. A model score cannot lower a deterministic risk floor.

The planning loop never reads the clipboard on its own. Reading it is a line,
`clipboard read`, that the gate asks about every time, and the question names the
address the contents are sent to when a hosted model answers; `clipboard write` asks
the same way, and a paste by chord asks even on the direct-command path. What does not
ask is `copy`, which puts a region of the screen on the clipboard and replaces what the
person had. The notice about untrusted sources in the prompt is asserted by a test.
That a prompt carries no clipboard content is not asserted anywhere, and after
`clipboard read` it is not true: whatever was copied is in the run and in the next
prompt, which is why the question names the destination instead of resting on an
absence.

An arbitrary app can label a committing button innocuously, so a trusted label
is not proof of intent.

The per-operation authorisation is now deterministic rules (`engine/committing.py`):
three ask classes (send and submit; destroy, overwrite or close with unsaved state;
money and commitments), one ask-once class (a committing keystroke in a composing
field, asked once per field per task), and two refusals rather than questions
(credential and identity fields; permission and security dialogs, where a yes would
grant standing authority). Ordinary work, pointer movement, scrolling, a search-box
keystroke and opening an installed app never ask, and the tests assert that as a
count: an ordinary task prompts zero times, a task that sends one message prompts
once, and filling a form prompts once rather than once per keystroke.

It ships on (`strict_action_provenance`), because the measured cost is zero prompts
for an ordinary task, one for a task that sends, and one for a form; the counts are
asserted by tests, including one that walks a multi-step task across apps - open,
switch windows, search, type, tab between fields, copy a region, scroll - and
requires zero prompts. The question a person reads names the control and what
pressing it does ("pressing 'Close' deletes or closes something that may not come
back"), not "confirm action", and a test compares the text the pill is sent. A client
that cannot show a required question refuses the action instead of running it.
Three limits belong with it. Only the send class has field evidence behind it - a run on
a real machine where the question was put before the message went out. The destroy and
money classes rest on harm reasoning, not on user reports, and for money the reason there
is no evidence yet is specific rather than vague:

* **What blocks it.** A money-class question can only be observed on a real checkout, in a
  session signed in to a shop. This box has no desktop and no such session, and the CI
  runners have none either - `windows-session`'s own jobs say so in their own words
  (`icon-entry (cannot pass on a hosted runner: it needs a real desktop)`, and `first-run`
  printing "this is a missing measurement, not a product fault: the page never rendered").
  A test fixture cannot stand in: a fixture proves the rule, not the field, and this file
  would be claiming evidence it does not have.
* **What would unblock it, without spending anything.** The question is put *before* the
  submit, so the evidence does not require a purchase. One `drishti do` run on the
  person's own machine, on a checkout page he is already on, answered **No**, produces it:
  the pill shows the question, the journal records `provenance_confirm` with the sentence
  naming the control ("pressing 'Place order' spends money or accepts an obligation"), and
  the order is never submitted. That journal line, with the run's own id and the pill's
  text, is the same kind of evidence the send class has.
* **What would not count.** A synthetic run against a fake shop, a screenshot of a test
  window, or a fixture in `tests/`: each of those tests the rule, which is already tested,
  and none of them is a person's screen. The
security-dialog and control-name rules are word lists, so a dialog or a button an app
words differently is not caught, and a control named in another language is caught
only if it is in the list. And a test that shows a credential field prompting is a
failure, not a pass: those are refusals, and they must never become questions.

Four verbs ask outside those classes, because the act is the risk rather than the
wording: `run` and `write` every time, `clipboard read` and `clipboard write`, and a
delete in any spelling. `copy` does not ask yet.

The desktop sinks allow at most 40 counted actions per rolling minute in one
session. The burst that stops at the limit is tested, and so is the release of held
input after it; the expiry of the window, and the reset at the next minute, are not
tested, so "rolling minute" is a reading of the code rather than a demonstrated
behaviour. Cleanup can release inputs even after the cap. The planner shares a
3,600-token requested completion allowance per task across turns and supported
fallbacks. This is not a billing meter: provider-side reasoning, input tokens,
vision tokens, and separate auxiliary/live model paths are not priced or counted
by it. A backend that does not implement the requested output limit can exceed
it internally; the desktop action cap is independent.

If the task journal is unavailable, the app can continue with an in-memory
store. That fallback does not keep an audit across restart, so it cannot be
used to auto-approve an optional prompt. The app asks and says that it could
not save an audit record.

The hash-chained desktop action journal is separate from the auto-approval
audit in task history. The action journal was introduced in `2cf5a45`, but the
served planner did not receive its output directory, so served planner actions
were not written to it in builds before this fix. The served planner now writes
`journal.jsonl` only when session logging is enabled. Known secrets are redacted
before entries are written and hashed. This does not recover past actions.

Earlier builds could fork the chain when two sessions opened the same file
before either wrote. A break from those builds does not establish tampering.

The optional hash-chained action journal serializes appends from cooperating
writers using a sidecar lock on its canonical path. This requires a filesystem
that honors OS file locks. If the OS reports a lock failure, or contention does
not clear within two seconds, no record is appended; actions already attempted are
not undone, so a failed append is a gap in the record rather than a rollback. If a
filesystem silently ignores locks, concurrent integrity is not guaranteed. A
hash chain is not a signature: it cannot prove which records were originally
present. Verify a finished journal or a copy, not a file being appended to.

Reading the journal back (`drishti journal`) is a reader and nothing else: it opens
the file, checks the chain line by line, and prints the lines or writes one
self-contained page. It imports nothing that can post an input, ask a model or open
a socket, and `tests/test_journal_view.py` holds that by trapping the socket, the
subprocess and the journal's own append before a replay runs. The page carries no
script, link, form, image or remote reference, so opening it cannot fetch or submit
anything. A line with no frame evidence is shown as a line with no frame evidence,
and a line whose hash does not match is named at its own number and still shown: a
replay that hid a tampered line would be worth less than the file it read. The
journal holds no run or session id, so a replay chooses a window of time rather than
a named run, and a gap between two lines is shown as the gap it is.

`drishti recall` is the second reader, and it is a reader too. It answers one question
from the lines in the file - where a file went, what a day held, when something was last
opened - and it opens the journal with the same reader and the same chain check, so the
answer carries the chain's state with it. It imports that reader and two word helpers
from `opening` and nothing else, which `tests/test_history.py` holds with an import
allowlist, and answering writes nothing: the test compares the journal's bytes, its
modification time and the folder's listing before and after an answer. It adds one rule
to what a reader may do, because it puts a path in front of a person as a fact: a path
it prints is checked against the disk and printed as gone when it is gone, and a name the
record never wrote is answered with "nothing" rather than with the nearest line that
looks like it.

## A yes no plan can write

Two locks stand between a commitment-class line - a send, a spend, a delete, a Return
that submits a field - and the machine. The first is the question: the gate stops the
line and the pill asks, and `engine/answered.py` decides whether the reply is a person's
answer or a shape that only looks like one. The second is `engine/personlock.py`: a
commitment-class line leaves the gate only with a token that the answer minted, for that
exact line, and one answer is spent by one line.

The second lock exists because the first decides whether *a question* was answered, and
not whether anything else could have produced an "allow". A token is minted in one place
- the moment an answer arrives that `answered.verdict` has already judged - and the gate
refuses a commitment line that reaches "allow" from anywhere else: a preference, a
per-app level, a decider that answered safe, or a sentence on the screen claiming the
person already agreed. The grammar a model writes has no verb for answering a question
(`VERBS` in `engine/commands.py`), so there is no line a plan can emit that mints one.
`tests/test_model_cannot_approve.py` holds each of those sentences to the behaviour: a
yes with no person behind it mints nothing, a yes for one line does not cover another, a
replayed yes is spent, and a field's answer stands for that field in that task and
nowhere else.

What this is not: the lock runs in the brain's process, so it is not a boundary against
code execution inside the brain, a patched build, or a client that lies about its own
input. It is a boundary against the model's output, which is everything a model controls.
A truly out-of-process attestation - a separate signed channel, or an OS-level secure
prompt the brain cannot draw or answer - is the platform feature this does not have.

## What the tests do not show

These are claims this document makes, or that a reader would reasonably take from
it, that no test demonstrates. They are listed here rather than left to be inferred,
because a threat model read as a guarantee is worse than no threat model.

- **An authenticated phone is limited to its granted operations.** The tunnel tests
  show that no route serves without auth, that only a desktop approval issues the
  cookie, and that revoke invalidates it. They do not show a per-operation grant
  being enforced, so "only its granted operations" is not demonstrated.
- **A credential field with no accessible name and no password flag.** The denial
  needs one of those two signals; a secure field that reports neither is not caught.
- **A permission dialog the app words differently.** The refusal list is a word list
  (see above), so wording outside it is not caught.
- **An untrusted observation cannot supply the authority to disclose.** The send,
  delete, pay, submit and install half is covered: a screen-based plan that would
  commit reaches the pill first, and the protected targets are refused. The disclose
  half is now held by `tests/test_disclose_needs_the_person.py`: a line that reaches
  the gate already allowed is refused without a person's token, a yes whose
  provenance is the screen mints nothing, and an answer for one line cannot be spent
  on another. What that test does not show is the same thing the lock cannot show:
  it runs in the brain's own process, so it is a boundary against the model's output
  and not against code execution inside the brain.
- **The Windows and macOS path spellings.** 8.3, `subst`, UNC and case-folding are
  covered by tests that do not run on Linux; they were written, not run, on the lane
  that added the identity check.
