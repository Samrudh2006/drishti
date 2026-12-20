# What Drishti will and will not do

This is the statement, not the design. It exists so a person can decide whether to hand
this program a computer without reading the code, and so a claim on the landing page can
be checked against a rule, a file and a test.

Every rule below is enforced in code and held by a test that fails when the enforcement is
removed. `src/drishti/rails.py` is the index: each rail names the code that keeps it and
the tests that notice it going, and `tests/test_rails.py` proves the binding by taking the
enforcement away and watching the behaviour change. If a rule here and the code disagree,
the code is what runs and the disagreement is a bug.

## The three rails

### 1. Nothing that leaves, spends or destroys runs without a yes

A line that sends a message, submits a form, buys something, deletes something, or reaches
another person is put in the **irreversible** tier, and that tier asks at every permission
level: an app set to *confirm*, an app set to *act freely*, and a run with confirmations
turned off. "Act freely" is permission for ordinary work; it is not permission to send a
message in someone's name or spend their money.

The question is a real one. It appears on the pill with a countdown and No/Yes, and:

- **no answer is a no** — when the countdown ends, nothing happens;
- **a client that cannot show the question answers no** — silence is not consent;
- **the asker cannot answer itself**, whatever the message says about its identity;
- **a key pressed before the question opened is not an answer** — finishing the previous
  sentence must not approve the next action;
- **a yes is bound to a control** — if the control moved, was renamed, was disabled or
  lost focus while the person was answering, the yes is refused rather than applied to
  whatever is there now.

A line the build does not recognise is treated as irreversible rather than harmless, so a
new verb asks before it does anything.

Enforced in `src/drishti/engine/tiers.py` (`of`, `before`), `src/drishti/engine/safety.py`
(`SafetyGate.tier_verdict`, `SafetyGate.ordered_verdict`) and
`src/drishti/engine/confirmation.py`. Held by
`tests/test_engine_tiers.py::test_a_send_asks_even_with_confirmations_off`,
`::test_a_send_asks_even_in_an_app_set_to_act_freely`,
`::test_free_does_not_skip_a_target_that_says_delete`,
`tests/test_confirmation.py::test_an_unanswered_question_is_a_no`, and
`tests/test_rails.py::test_removing_the_tier_layer_lets_an_unclassified_line_through`.

### 2. A password field is never typed into

Not "asks first": never. A field is treated as a credential field when

- the platform flags it as a password (`is_password`, a secure-text role);
- its own name carries a credential word in any language this build reads — password,
  passcode, PIN, OTP, CVV, card number, SSN, and the same words in Telugu, Hindi, Urdu,
  Arabic, Chinese, Japanese, Korean, Russian, German, Dutch, Polish, Czech, Hungarian,
  Finnish, Swedish, Spanish, Portuguese, French and Italian;
- its name is written in a script this build has no words for, so it cannot be cleared —
  a field it cannot name is a field it does not touch.

The line is refused outright, before any risk score and before any confirmation, so there
is no wording of a plan, no app permission level and no user "yes" that turns it into a
keystroke. The refusal says which of the two reasons it was: "a password field" and "a
field named in a language I do not read" are different sentences to a person.

The same rule governs what a frame may show: while a password field in the shared app may
have focus, no screenshot is sent anywhere (`src/drishti/capture/mask.py`).

Enforced in `src/drishti/engine/protected.py` (`credential_reason`, `command_refusal`),
called first in `src/drishti/engine/safety.py` (`SafetyGate._assess`). Held by
`tests/test_protected_targets_wire.py::test_focused_password_flag_blocks_actual_type_command`,
`tests/test_credential_names.py::test_the_platforms_own_flag_is_still_the_first_answer`,
`::test_a_password_field_named_in_another_language_is_a_credential_field`, and
`tests/test_rails.py::test_removing_the_refusal_lets_a_password_field_be_typed_into`.

### 3. Esc twice stops everything, including a task that is already running

The gesture is **two Escape presses inside one second**. It is the same gesture in every
mode, and it is named where a person meets it: the pill draws "Esc twice stops" beside the
countdown, and the CLI prints it before a run that can act.

The stop is read between two actions and between two events of one action: a chord that
has pressed its first key does not press its second after the stop, a line that types a
sentence stops mid-sentence, and every held key and mouse button is let go — a mouse
button is dragged back to where it went down before release, because a button fires where
it is released. A stop is never undone: the first reason wins and later presses are not a
second stop. In Drive mode, the person's own keyboard or mouse input also stops the run.

Enforced in `src/drishti/killswitch.py` (`KillSwitch`),
`src/drishti/act/executor.py` (`Executor._post_events`, `Executor.release_all`) and
`src/drishti/brain/loop.py` (`Brain`). Held by
`tests/test_killswitch.py::test_two_presses_inside_the_window_stop_and_say_why`,
`::test_a_stop_is_visible_from_another_thread_at_once`, and
`tests/test_rails.py::test_removing_the_stop_check_lets_a_running_line_finish`.

## The rules around them

These are not new promises; they are the ones a reader will look for next.

| | |
|---|---|
| Terminals, shells, admin and elevation prompts, installers and uninstallers | Drishti does not act in them at all. A refusal, not a question (`src/drishti/engine/protected.py::app_refusal`). |
| A dry run | Posts no input. Every line is planned, gated and journalled, and nothing reaches the machine. |
| The clipboard | Asks in both directions. Pasting asks first: text on the clipboard is not permission to put it in the field that has focus. Reading it asks too, because it takes whatever was last copied - a password, a message, a code - into the run and on to whichever model answers, and a hosted model cannot give it back. Replacing it asks, because the next paste is then not the person's text. |
| A shell command, and a file write | Both always ask, in every permission level and with confirmations off, and the question names the command or the path. Until 0.2.0 nothing asked for either: the deny list in the gate was consulted only for typed text, which is not the path a `run` line takes. |
| A delete, by any spelling | Asks on the consequence rather than the word. `backspace`, `delete`, `del`, `forwarddelete`, `bksp` and `fwddelete` all ask, bare or shifted, because they all delete; before 0.2.0 the ask came from a word list that knew "delete" and not "backspace". |
| A read-only app | Refuses every acting line before it reaches the client. Showing and reading still work. |
| The action journal | Every line and every refusal is recorded, chained, so a run can be read back afterwards. |
| The screen answer | The picture is read by a model on this machine and dropped. A hosted model is refused before the frame is taken; nothing is written to disk. See `docs/SCREEN-ANSWER.md`. |
| Models | Nothing is downloaded, pulled or started. A local model is something the person installs and runs. |

## What this does not promise

- It cannot promise that a control does what its name says. A button called "Continue"
  can delete an account; the gate asks on the names and the tiers, and a name is evidence,
  not proof.
- It cannot promise that every irreversible action is classified as one. The classes are
  the verbs, the names, the key combinations and the commitment words, and a novel app
  can express a send in a way none of them recognises. The default for anything unknown
  is to ask.
- A stop is between events, not inside one. A single already-posted keystroke or click
  completes; what it must not do is post the next one.
- There is no undo for everything. `drishti undo` takes back the last action where the
  action is reversible; a sent message is sent.

## Where the numbers are

`docs/SCORECARD.md` measures capture and provider latency; `docs/MEASURED.md` records what
was measured on which machine. This file states behaviour, not performance.
