"""A question about the screen, answered by a model on this machine.

A person can already tell Drishti to act. Until this module, a question about what is
in front of them got one sentence - "that sounded like a question, so I have not done
anything with it" - which is honest and useless. The other half of a screen agent is
the answer: "what is this error", "what does this window say", "which app is that",
"what is this page asking for". That is what this module is.

Three rules, enforced here rather than trusted to a caller:

* **The picture does not leave the machine.** The answer comes from a model running
  on this computer, and a provider that is not one of the local vendors is refused
  *before* a frame is captured, whatever the config names. There is deliberately no
  hosted fallback on this path: a fallback would be a screenshot sent to a company
  because the local model was missing, which is the one thing this feature must not
  do. The frame is held in memory for one request and dropped; nothing here writes it
  to disk.
* **A field that may be a password is not looked at.** The question is
  `capture.mask.secret_focus`, the same one both capture paths already ask, so a frame
  is withheld on exactly the conditions that withhold it everywhere else instead of a
  second rule that could drift from the first.
* **When there is no model it says so and names the command.** `local_llm.probe`
  already tells "not running" from "not pulled", and the sentence carries the exact
  `ollama pull ...` line for this machine. It never invents an answer, and it never
  reaches for a hosted model to fill the gap.

The answer itself is a vision model's reading of one picture. It is not a plan and it
cannot act: nothing in this module posts input, and a model that answers "click OK"
is only saying words on the pill.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from drishti.capture.mask import secret_focus
from drishti.engine import local_llm
from drishti.engine.provider.base import LOCAL_MODEL_VENDORS, sees_images
from drishti.engine.types import Frame, Message

# The states an answer can come back in. A state is what the caller branches on; the
# text is what a person reads, and every state has one.
ANSWERED = "answered"
NOT_A_SCREEN_QUESTION = "not a screen question"
NOT_LOCAL = "not a local model"
CANNOT_SEE = "cannot see"
NO_MODEL = "no model"
NO_FRAME = "no frame"
PRIVATE = "private"
NO_ANSWER = "no answer"

# Words that make a question a question about the screen, in the ways this user
# talks. "screen" is the one every language he speaks borrows; the rest are the
# ordinary nouns for the thing in front of him. A word is matched whole, so
# "screenshot" is not "screen" and "screening" is not either.
SCREEN_WORDS: tuple[str, ...] = (
    "screen",
    "skreen",
    "monitor",
    "window",
    "display",
    "స్క్రీన్",
    "మానిటర్",
    "स्क्रीन",
    "मॉनिटर",
    "स्क्रीनशॉट",
)

# Whole phrases that are about the screen without naming it. Deliberately few: a
# question this module cannot recognise falls back to the refusal that was always
# there, which is a sentence a person can act on, not a wrong answer.
SCREEN_PHRASES: tuple[str, ...] = (
    "what am i looking at",
    "what am i seeing",
    "what is on my screen",
    "what's on my screen",
    "what does it say",
    "what is this error",
    "what's this error",
    "idi emiti",
    "em kanipistundi",
    "emi kanipistundi",
)

# What the model is told. One picture, one question, no plan: an answer that reads as
# instructions is how a person learns to trust the wrong half of the product.
SYSTEM = (
    "You answer one question about the screen in the picture. Answer only from what "
    "the picture shows. If the picture does not show the answer, say that plainly. "
    "Two short sentences at most. Do not suggest actions, do not guess, and do not "
    "describe anything you cannot see."
)

_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def _words(text: str) -> list[str]:
    return [word.casefold() for word in _WORD.findall(text or "")]


def asks_about_screen(text: str) -> bool:
    """Whether this sentence is a question about what is on the screen.

    A word from `SCREEN_WORDS`, or one of the whole phrases above. Nothing cleverer:
    a question about the screen that this misses gets the honest refusal, and a
    question that is not about the screen never reaches a vision model that would
    answer it from the picture anyway.

    A Latin word is matched whole, so "screenshot" and "screening" are not "screen".
    Telugu and Hindi words are matched as substrings of the sentence: a vowel sign is a
    combining mark, not a word character, so a word-splitter turns స్క్రీన్ into four
    pieces and would never match it.
    """
    lowered = (text or "").casefold()
    if any(phrase in lowered for phrase in SCREEN_PHRASES):
        return True
    words = set(_words(text))
    for word in SCREEN_WORDS:
        if word.isascii():
            if word.casefold() in words:
                return True
        elif word.casefold() in lowered:
            return True
    return False


@dataclass(frozen=True)
class Answer:
    """What a person is told, and why it is that.

    `state` is for the caller; `text` is for the person. `frame_sent` is the fact the
    privacy rule is about, kept on the answer so a test can assert the picture did not
    go anywhere rather than infer it from a sentence.
    """

    state: str
    text: str
    model: str = ""
    frame_sent: bool = False

    @property
    def answered(self) -> bool:
        return self.state == ANSWERED


class ScreenAnswerer:
    """One question, one frame, one local model.

    Everything is injected - the provider, the capture, the focus report - so the
    whole path runs in a test without a screen, a model or a network. `provider` is
    None when this machine has no local vision model; `missing` then holds the
    sentence, which is why the "not installed" behaviour is a state rather than an
    exception.
    """

    def __init__(
        self,
        *,
        provider: Any = None,
        capture: Callable[[], Frame | None] | None = None,
        privacy: Callable[[], Mapping[str, Any] | None] | None = None,
        shared_app: str = "",
        missing: str = "",
        timeout_s: float = 25.0,
        max_chars: int = 400,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.provider = provider
        self.capture = capture
        self.privacy = privacy
        self.shared_app = shared_app
        self.missing = missing
        self.timeout_s = timeout_s
        self.max_chars = max_chars
        self.clock = clock

    # -- what this machine can do ------------------------------------------
    def local(self) -> bool:
        """Whether the model behind this answerer runs on this machine.

        The vendor of the spec decides, not a flag: a hosted provider named in config
        is a screenshot on its way to a company, and the rule is about the picture, so
        it is read from the thing that would carry it.
        """
        name = str(getattr(self.provider, "name", "") or "")
        vendor = name.partition(":")[0].strip().lower()
        return vendor in LOCAL_MODEL_VENDORS

    # -- the answer --------------------------------------------------------
    async def answer(self, question: str) -> Answer:
        """The answer to one question about the screen, or the reason there is none."""
        if not asks_about_screen(question):
            return Answer(
                NOT_A_SCREEN_QUESTION,
                "that is not a question about the screen, so I did not look at it",
            )
        if self.provider is None:
            return Answer(NO_MODEL, self.missing or "there is no local vision model on this machine")
        if not self.local():
            # Before the frame is taken: the picture is what the rule protects.
            return Answer(
                NOT_LOCAL,
                "a question about the screen is answered by a model on this machine, and the "
                "configured model is not one, so I did not look",
                model=str(getattr(self.provider, "name", "")),
            )
        if not sees_images(self.provider):
            return Answer(
                CANNOT_SEE,
                "the local model cannot read a picture, so it would be guessing at your screen "
                "instead of reading it. Set a vision model in config (local_llm) and ask again",
                model=str(getattr(self.provider, "name", "")),
            )
        try:
            report = self.privacy() if self.privacy is not None else None
        except Exception:  # noqa: BLE001 - a report that cannot be read is a report withheld
            return Answer(PRIVATE, "I cannot tell what has focus, so I did not look at the screen")
        withhold, why = secret_focus(report, shared_app=self.shared_app)
        if withhold:
            return Answer(PRIVATE, f"{why}, so I did not look at it")
        try:
            frame = self.capture() if self.capture is not None else None
        except Exception:  # noqa: BLE001 - a capture that fails is no frame, not a traceback
            frame = None
        if frame is None:
            return Answer(NO_FRAME, "there is no screen to look at right now, so there is nothing to answer from")
        try:
            text = await asyncio.wait_for(self._read(question, frame), timeout=self.timeout_s)
        except asyncio.TimeoutError:
            return Answer(
                NO_ANSWER,
                f"the local model did not answer within {self.timeout_s:.0f} seconds, so I have nothing to tell you",
                model=str(getattr(self.provider, "name", "")),
                frame_sent=True,
            )
        except Exception as exc:  # noqa: BLE001 - a failure is a sentence, not a traceback
            sentence = str(getattr(exc, "sentence", "") or "") or f"{type(exc).__name__}"
            return Answer(
                NO_ANSWER,
                f"the local model could not answer ({sentence}), so the screen was not read",
                model=str(getattr(self.provider, "name", "")),
                frame_sent=True,
            )
        said = " ".join((text or "").split())[: self.max_chars]
        if not said:
            return Answer(
                NO_ANSWER,
                "the local model gave no answer, so there is nothing to tell you",
                model=str(getattr(self.provider, "name", "")),
                frame_sent=True,
            )
        return Answer(ANSWERED, said, model=str(getattr(self.provider, "name", "")), frame_sent=True)

    async def _read(self, question: str, frame: Frame) -> str:
        """One streamed reply from the local model, joined into one sentence-block."""
        assert self.provider is not None  # the caller checked
        messages = [
            Message("system", SYSTEM),
            Message("user", question.strip()[:500]),
        ]
        parts: list[str] = []
        async for delta in self.provider.stream(messages, images=[frame], max_tokens=220):
            parts.append(delta)
        return "".join(parts)


def answer_now(answerer: ScreenAnswerer, question: str) -> str:
    """`answer()` for a caller that is not running an event loop, such as the pill loop.

    The voice loop is synchronous: the key hook and the pill are, and a question has
    to be answered inside it. With no loop here this is one `asyncio.run`. With a loop
    running - a test, or a future async caller - the work goes to a thread with its
    own loop, because running a loop inside a loop is the one thing that cannot work.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(answerer.answer(question)).text
    with concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="screen-answer") as pool:
        return pool.submit(lambda: asyncio.run(answerer.answer(question))).result().text


def current_frame(*, max_edge: int = 1280, quality: int = 70) -> Frame | None:
    """One picture of the main display, or None when this machine cannot take one.

    A plain read, not the session's change-gated capturer: the person asked about the
    screen as it is now, and a frame dropped because it matched the last one would be
    an answer about a screen that no longer exists. The picture is encoded and handed
    back in memory - nothing is written anywhere.
    """
    try:
        from drishti.capture.backends import make_backend
        from drishti.capture.displays import pick_display
        from drishti.capture.gate import encode_jpeg

        from drishti.capture import vault

        backend = make_backend("auto")
        display = pick_display(0)
        image = backend.grab(display, max_edge)
        # This picture goes to a model, so a password manager's window is blacked out
        # first, the same way the session's capturer does it.
        image, _note = vault.black_out_frame(image, display)
        return Frame(
            jpeg=encode_jpeg(image, quality),
            width=image.width,
            height=image.height,
            t=time.monotonic(),
            display=display,
            meta={"backend": getattr(backend, "name", "")},
        )
    except Exception:  # noqa: BLE001 - no screen, no permissions, no backend: all None
        return None


def for_this_machine(
    config: Any = None,
    *,
    capture: Callable[[], Frame | None] | None = None,
    privacy: Callable[[], Mapping[str, Any] | None] | None = None,
    shared_app: str = "",
) -> ScreenAnswerer:
    """The answerer this machine can actually run, with its own sentence when it cannot.

    The local model is the person's own choice when config names one and the tier's
    suggestion otherwise (`local_llm.suggest`). A model that is not pulled and a
    server that is not running are different sentences with the same rule: nothing is
    downloaded, nothing is started, and nothing is sent anywhere else.
    """
    from drishti.config import Config
    from drishti.failures import row as failure_row

    config = config or Config()
    suggestion = local_llm.suggest(config)
    spec = suggestion.spec
    model = spec.partition(":")[2] or spec
    try:
        state = local_llm.probe(spec, config)
    except Exception:  # noqa: BLE001 - an unreadable local state is "no model"
        return ScreenAnswerer(capture=capture, privacy=privacy, shared_app=shared_app, missing=suggestion.line())
    if state.server != "ready" or not state.has(model):
        # Two states, two rows: a server that is not running and a model that was never
        # pulled have different ways back, and the table is where both are written.
        key = "local_model_not_running" if state.server != "ready" else "model_not_downloaded"
        sentence = (
            f"{failure_row(key).ending(model=spec)} "
            "A question about the screen is answered on this machine only, so I did not look. "
            f"{suggestion.line()}"
        )
        return ScreenAnswerer(capture=capture, privacy=privacy, shared_app=shared_app, missing=sentence)
    from drishti.engine.provider import get_provider

    try:
        provider = get_provider(spec, config)
    except Exception:  # noqa: BLE001 - a spec this build cannot build is no model
        return ScreenAnswerer(capture=capture, privacy=privacy, shared_app=shared_app, missing=suggestion.line())
    return ScreenAnswerer(
        provider=provider,
        capture=capture or current_frame,
        privacy=privacy,
        shared_app=shared_app,
    )
