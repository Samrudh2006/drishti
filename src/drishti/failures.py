"""Every named failure state, with the sentence a person reads for it.

A failure must not be reported as a value. That is the one rule this table exists to
hold, and each row in it is here because some state used to be reported as an answer:
an empty string for a read that refused, "posted" for a click nothing acted on, a name
for a handle that was already gone, "Save" for a screen nobody read. Each of those is a
plausible answer standing where the truth was "I do not know", and the person reading it
has no way to tell the difference.

So every row has the same four parts:

* a **title** that names the thing that did not happen;
* **one sentence** that says what is still true - what was not sent, what was not
  touched, what was not lost - and never what we guess happened;
* the **fix**, which is the right-hand button: the shortest real way past it;
* the **safe exit**, which is the left-hand one: the promise that leaving it alone
  costs nothing. A person who takes it must not have to wonder afterwards whether
  something half-ran.

`raised_at` names where the state is raised in this tree today, as `path:text`. It is
part of the row on purpose: a sentence written for a state nothing raises is a sentence
for a failure that cannot happen, so `tests/test_failure_sentences.py` checks every
entry against the tree and fails when one goes away. A state on the list with no raise
site is reported rather than given words.

`endings.py` stays the owner of the next action for a coded refusal or a run status the
engine produces. Where a row's fix is one of those sentences it is imported from there
rather than retyped, so a change to an ending cannot leave two different pieces of
advice for one failure. The rows with no code yet carry their own words.

The loudest neighbour is the property this build has and the others do not: the steps
are on the pill before any of them runs (`pill/feed.py:plan_shown`), and a failure that
hides which step was refused gives that away. Every row here says what the person would
have seen.
"""

from __future__ import annotations

from dataclasses import dataclass

from .endings import CODE_FIXES, STATUS_FIXES

__all__ = ["KEYS", "TABLE", "Failure", "row", "say"]


@dataclass(frozen=True)
class Failure:
    """One named state: what happened, what is still true, and the two ways out."""

    key: str
    title: str
    sentence: str
    fix: str
    safe_exit: str
    raised_at: tuple[str, ...]

    def message(self, **values: str) -> str:
        """The whole row as a person reads it: the cause, then both ways out."""
        return "\n".join((self.title, self.ending(**values), self.safe_exit))

    def ending(self, **values: str) -> str:
        """The sentence and its fix on one line, for a surface that carries an ending.

        A run's detail and the pill's failure line are one sentence plus the action
        after it - no title, no promise - so this is the shape they take.
        """
        return f"{_rendered(self.sentence, values)} {_rendered(self.fix, values)}"


# The order is the todo's own list, so a missing row is easy to see. The keys are the
# vocabulary: a raise site names one of these rather than composing its own sentence.
TABLE: dict[str, Failure] = {
    "no_microphone": Failure(
        key="no_microphone",
        title="No microphone to listen with",
        sentence=(
            "I could not open a microphone on this computer ({why}), so nothing was "
            "recorded and nothing you said was sent anywhere."
        ),
        fix=("Plug one in or switch it on, or install the 'voice' extra, then hold the key and say it again."),
        safe_exit="Leave it: nothing was recorded, so there is nothing to undo.",
        raised_at=(
            "src/drishti/voice/mic.py:open_microphone",
            "src/drishti/talk.py:open_microphone",
            "src/drishti/readiness.py:microphone",
        ),
    ),
    "no_model": Failure(
        key="no_model",
        title="No model to think with",
        sentence=(
            "Nothing on this computer is set up to answer, so no instruction can be planned until a model is chosen."
        ),
        # The pill's own line ends with these words (`pill/face.py:NO_MODEL_LINE`), so
        # the icon and this row cannot tell a person two different things.
        fix="Open Drishti from Start to set one up.",
        safe_exit="Leave it: nothing is sent anywhere while no model is set up.",
        raised_at=(
            "src/drishti/pill/face.py:NO_MODEL",
            "src/drishti/client/setup.py:no model yet",
            "src/drishti/endings.py:Nothing can be planned until a model is set up",
        ),
    ),
    "model_not_downloaded": Failure(
        key="model_not_downloaded",
        title="The model is not downloaded yet",
        sentence=(
            "The model this computer is set to run ({model}) has not been downloaded, so "
            "there is nothing here that can answer yet."
        ),
        fix="Choose Download, or run the `ollama pull` line the setup page shows, once.",
        # The one place this build already promises a partial failure is not total:
        # practice needs no model, so the left button has something true to offer.
        safe_exit="Leave it: practice works without it, and nothing was sent anywhere.",
        raised_at=(
            'src/drishti/screenanswer.py:"model_not_downloaded"',
            "src/drishti/client/setup.py:Choose Download below",
            "src/drishti/engine/local_llm.py:is not there",
        ),
    ),
    "local_model_not_running": Failure(
        key="local_model_not_running",
        title="The local model is not running",
        sentence="Nothing is listening on this computer for the model ({model}), so the request was never sent.",
        fix="Start it (`ollama serve` for Ollama), then run this again.",
        safe_exit="Leave it: the request was never sent, so nothing was half-done.",
        raised_at=(
            "src/drishti/engine/provider/ollama.py:NOT_RUNNING",
            'src/drishti/screenanswer.py:"local_model_not_running"',
            "src/drishti/engine/local_llm.py:probe",
        ),
    ),
    "key_refused": Failure(
        key="key_refused",
        title="The model's key was refused",
        sentence=(
            "The model's server refused the key, so no answer was produced and asking "
            "again will not help until the key is fixed."
        ),
        fix="Set a working key in the variable the setup page names, then start Drishti again.",
        safe_exit="Leave it: nothing was planned, and the key was not sent anywhere else.",
        raised_at=(
            "src/drishti/engine/provider/errors.py:AUTH",
            "src/drishti/engine/provider/chatgpt.py:not signed in",
            "src/drishti/client/setup_page.py:it was not accepted",
        ),
    ),
    "model_unreachable": Failure(
        key="model_unreachable",
        title="The model's server could not be reached",
        sentence=(
            "The request never reached the model's server, so nothing was planned and nothing on the screen changed."
        ),
        fix="Check that this computer is online and the address is right, then run it again.",
        safe_exit="Leave it: nothing left this computer.",
        raised_at=(
            "src/drishti/engine/provider/errors.py:UNREACHABLE",
            "src/drishti/engine/provider/errors.py:socket_failure",
        ),
    ),
    "elevated_window": Failure(
        key="elevated_window",
        title="That window runs at a higher level",
        sentence=(
            "Windows refused my input because that window runs as administrator and "
            "Drishti does not, so the line was not carried out."
        ),
        fix="Run Drishti as administrator, or ask for that step in a window that does not.",
        safe_exit="Leave it: Drishti cannot act in that window, so it did not.",
        raised_at=(
            'src/drishti/act/win_post.py:failure_row("elevated_window")',
            "src/drishti/act/windows.py:UIPI",
            "src/drishti/engine/protected.py:_ELEVATION",
        ),
    ),
    "unreadable_window": Failure(
        key="unreadable_window",
        title="Could not read the screen",
        sentence="I could not read what was on the screen, so I stopped instead of guessing.",
        fix="Ask me again, or bring the window you want to the front first.",
        safe_exit="Leave it: no line was run against a screen I could not read.",
        raised_at=(
            "src/drishti/engine/unread_screen.py:for_unread",
            "src/drishti/structure/reader_process.py:ReaderDied",
        ),
    ),
    "action_refused": Failure(
        key="action_refused",
        title="The line was refused",
        sentence="The line was refused before it reached the screen, so it was never carried out.",
        # The gate's own words, imported: one piece of advice for one refusal.
        fix=CODE_FIXES["refused_by_gate"],
        safe_exit="Leave it: nothing was pressed, and nothing after that line ran.",
        raised_at=(
            "src/drishti/act/background.py:def refused",
            "src/drishti/engine/protected.py:command_refusal",
            "src/drishti/client/trouble.py:class Refused",
        ),
    ),
    "no_answer": Failure(
        key="no_answer",
        title="The model did not answer in time",
        sentence=(
            "The model did not answer in time ({which} within {limit} seconds), so this "
            "task stopped instead of waiting forever."
        ),
        # The same advice `engine/adapter.py` already puts in its timeout sentence.
        fix="Try again, or pick another model.",
        safe_exit="Leave it: nothing more will be tried.",
        raised_at=(
            "src/drishti/engine/adapter.py:ModelTimeout",
            "src/drishti/engine/loop.py:ModelTimeout",
        ),
    ),
    "no_change": Failure(
        key="no_change",
        title="The click did not change the screen",
        sentence="The input was sent and the screen looked the same afterwards, so I cannot say it worked.",
        # What the pill already says for an unverified ending, imported rather than
        # written a second time: the row and the ending are one piece of advice.
        fix=STATUS_FIXES["unverified"],
        safe_exit="Leave it: the screen stays as it is, and nothing else will be tried.",
        raised_at=(
            'src/drishti/engine/adapter.py:"unchanged"',
            'src/drishti/engine/session.py:failure_row("no_change")',
            "src/drishti/brain/loop.py:no visible change after the last action",
        ),
    ),
    "line_sent_no_answer": Failure(
        key="line_sent_no_answer",
        title="The line was sent and never acknowledged",
        sentence=(
            'The app was sent "{line}" and did not answer in time, so it may have run: the '
            "click may have landed and the text may be in the field."
        ),
        # The only honest next step is the person's own eyes. Repeating the line is the
        # one thing that turns an unknown click on Pay into a second purchase.
        fix="Look at the screen before asking again: running it twice is how one order becomes two.",
        safe_exit="Leave it: nothing more is sent, and the run stops here instead of repeating the line.",
        raised_at=(
            "src/drishti/server/dispatch.py:NO_ACKNOWLEDGEMENT",
            "src/drishti/brain/loop.py:NO_ACKNOWLEDGEMENT",
        ),
    ),
    "no_look_since_the_answer": Failure(
        key="no_look_since_the_answer",
        title="The screen was not looked at again",
        sentence=(
            "You answered, and the screen was not looked at again afterwards, so I did "
            "not send the line you approved: I would have been acting on a picture from "
            "before your answer."
        ),
        fix="Say it again with the window in view, so the next picture is of the screen the line will act on.",
        safe_exit="Leave it: nothing was sent, and the line you approved did not run.",
        raised_at=("src/drishti/server/dispatch.py:NO_LOOK_SINCE_THE_ANSWER",),
    ),
}

# The keys, in the table's own order, for anything that has to walk every state.
KEYS: tuple[str, ...] = tuple(TABLE)


def row(key: str) -> Failure:
    """The row for one state.

    An unknown key is a bug in the caller rather than a state a person can be in, so it
    raises with the names it does know instead of inventing a sentence for it.
    """
    found = TABLE.get(key)
    if found is None:
        raise KeyError(f"no failure row named {key!r}; the rows are: {', '.join(KEYS)}")
    return found


def _rendered(text: str, values: dict[str, str]) -> str:
    """`text` with the values its row asks for filled in.

    A row with a placeholder and no value is a bug in the raise site, not a state a
    person can be in, so it names the missing value instead of printing braces.
    """
    try:
        return text.format(**values)
    except KeyError as exc:
        raise KeyError(f"this failure row needs a value for {exc.args[0]!r}") from None


def say(key: str, *, left_alone: str = "", **values: str) -> str:
    """One row as the message a person reads, one line per part.

    `left_alone` is the line that was not run, named where the state refused one: a
    person needs to know nothing happened rather than wonder whether half of it did.
    Every other value fills the placeholder the row asks for.
    """
    found = row(key)
    parts = [_rendered(found.title, values), _rendered(found.sentence, values)]
    if left_alone:
        parts.append(f"I did not run: {left_alone}")
    parts.extend((_rendered(found.fix, values), _rendered(found.safe_exit, values)))
    return "\n".join(parts)
