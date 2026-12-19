"""A picture from a service that draws, checked before it is saved.

`deliver.write_png` is not this. It lays the words of a request out on a card, which is
the right answer to "make a poster" and a lie to "generate an image of a donkey": a
text card named `.png` that the product then reports as a picture. So a picture comes
from something that draws one, and this module is the one place that asks for it.

The rules are `base.py`'s, applied to bytes:

* it verifies, or it refuses. The reply is decoded and measured before anything is
  written: a format this build can name, and at least `MIN_SIDE` pixels each way. An
  HTML error page, an empty body, a 1x1 tracker and a JSON error all get the same
  answer, a refusal that says which one it was;
* it names what failed, in one sentence, with the thing it could not find.

Nothing is written until the picture has been decoded, and what is written is what was
decoded: a PNG is saved as the bytes that arrived, and anything else is re-encoded once
as PNG so the file's own name is true.

Where the words go is the address in `config.image_route`, and that field is in the
disclosure for the reason every other address is: it receives something a person typed.
The sentence that comes back with a picture says so, every time, rather than only on a
settings page.
"""

from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from PIL import Image

from .base import Answer

NAME = "image-gen"

# The picture this build accepts. A reply in a format Pillow can open but a person
# cannot paste into a document is not a picture this product made; a reply smaller than
# this is a tracker, a favicon or an error placeholder, and calling it the picture that
# was asked for is the same lie as the text card.
FORMATS = ("PNG", "JPEG", "WEBP")
MIN_SIDE = 64

# A reply larger than this is not a picture this build will hold in memory or save.
MAX_BYTES = 16 * 1024 * 1024

# The words a picture is drawn from: long enough for a real description, short enough
# to stay a URL.
MAX_PROMPT = 800

TIMEOUT_S = 120.0

# Stable Horde: a crowd of volunteered GPUs, open source, and the anonymous key below
# needs no account, no card and no sign-up. It draws in a queue, so a picture arrives
# after a wait rather than at once, and the sentence that comes back says how long.
HORDE_BASE = "https://stablehorde.net"
HORDE_KEY = "0000000000"
HORDE_TIMEOUT_S = 420.0
HORDE_POLL_S = 4.0
HORDE_AGENT = "drishti:0.1:(none)"

# Cloudflare Workers AI: free 10,000 Neurons a day on the Workers Free plan, FLUX.1
# schnell at 4.80 neurons a tile plus 9.60 a step (about 230 pictures a day at 512),
# Cloudflare-hosted with zero data retention and no mark on the picture. It needs the
# account id and an API token, and neither is in this tree: the id is config, the token
# is the environment.
CLOUDFLARE_HOST = "api.cloudflare.com"
CLOUDFLARE_TOKEN_ENVS = ("CLOUDFLARE_API_TOKEN", "CF_API_TOKEN")

USER_AGENT = "drishti-image/1.0"

# The request's own words, taken off the front so the service is asked for the subject
# and not for the instruction. "generate an image of a donkey" asks for "a donkey".
_LEAD = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:make|create|generate|draw|paint|produce|design|give|show|get)\s+"
    r"(?:me\s+)?(?:(?:an|a|the|some)\s+)?"
    r"(?:new\s+|real\s+|high[- ]quality\s+|detailed\s+)?"
    r"(?:image|images|picture|pictures|graphic|graphics|photo|photos|illustration|illustrations|drawing|artwork|art)?"
    r"\s*(?:of|showing|with|for|about)?\s*",
    re.IGNORECASE,
)
_TAIL = re.compile(
    r"\s*(?:,?\s*(?:as|in)\s+(?:a\s+|an\s+)?(?:png|jpe?g|image|picture|file|format)\b.*"
    r"|,?\s*please)\s*$",
    re.IGNORECASE,
)

_WIDE = re.compile(r"\b(wide|landscape|horizontal|banner|panorama)\b", re.IGNORECASE)
_TALL = re.compile(r"\b(tall|portrait|vertical|upright)\b", re.IGNORECASE)


# The sentences a person reads, defined once. The capability registry quotes the product
# rather than paraphrasing it, so it imports these instead of carrying a second copy: two
# copies of a sentence a person reads is how they drift apart. The refusals that name a
# host, a status or a queue position are built where the fact is known, because a constant
# cannot hold the number.
REFUSAL = (
    "I cannot make a picture: no image service is set on this machine, and drawing one here "
    "would only lay the words out on a poster, not draw what you asked for"
)
NOTHING_TO_DRAW = "there was nothing in that request to draw a picture of"
NO_TOKEN = (
    "I cannot make a picture: no Cloudflare token is set on this machine (CLOUDFLARE_API_TOKEN), "
    "and the image service needs one"
)


class NotAPicture(ValueError):
    """What came back cannot be shown as a picture. The message is the reason."""


def prompt_from(instruction: str) -> str:
    """The subject of a picture request, with the request's own words taken off."""
    text = str(instruction or "").strip()
    text = _LEAD.sub("", text)
    text = _TAIL.sub("", text)
    text = text.strip(" \t\"'.")
    return text[:MAX_PROMPT].strip()


def size_for(instruction: str, default: tuple[int, int] = (1024, 1024)) -> tuple[int, int]:
    """The shape a request asked for, when it named one."""
    text = str(instruction or "")
    if _WIDE.search(text):
        return (1280, 720)
    if _TALL.search(text):
        return (720, 1280)
    return default


def verify(data: bytes) -> tuple[str, int, int]:
    """The picture's format and size, or `NotAPicture` naming why it is not one."""
    if not data:
        raise NotAPicture("the reply was empty")
    if len(data) > MAX_BYTES:
        raise NotAPicture(f"the reply was {len(data)} bytes, larger than this build will save")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = (probe.format or "").upper()
            width, height = probe.size
            probe.load()  # a truncated file opens and then fails here, which is the point
    except Exception as exc:  # a reply that is not an image at all lands here
        raise NotAPicture(f"the reply is not an image file ({exc})") from exc
    if fmt not in FORMATS:
        raise NotAPicture(f"the reply is {fmt or 'an unnamed format'}, which is not a picture this build shows")
    if width < MIN_SIDE or height < MIN_SIDE:
        raise NotAPicture(f"the reply is {width}x{height}, too small to be the picture that was asked for")
    return fmt, width, height


def _save(data: bytes, fmt: str, out: Path) -> int:
    """Write the picture where it was asked for, and answer how many bytes landed.

    A PNG is written as it arrived. Anything else is re-encoded once as PNG, because
    the file the artifact lane names ends in `.png` and a JPEG's bytes under a PNG name
    is the kind of small lie this whole module exists to stop.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "PNG":
        payload = data
    else:
        with Image.open(io.BytesIO(data)) as picture:
            buffer = io.BytesIO()
            picture.convert("RGBA" if picture.mode in ("P", "LA", "RGBA") else "RGB").save(buffer, "PNG")
            payload = buffer.getvalue()
    temporary = out.with_name(out.name + ".part")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, out)
    finally:
        # A save that failed half way leaves nothing behind, least of all a `.part`
        # beside the picture that a person would have to work out for themselves.
        temporary.unlink(missing_ok=True)
    return len(payload)


def _service_said(response: Any) -> str:
    """The service's own reason, when it sent one, as one short clause.

    A status alone is not the reason. This service answers 402 both for a paid plan and
    for its free tier's one-picture-every-45-seconds limit, and telling a person they
    need to pay when they only need to wait is the kind of small lie this lane exists to
    stop. The body says which; this reads it, and the status stays the fallback.
    """
    try:
        body = response.json()
    except Exception:
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return ""
    code = str(error.get("code") or "")
    message = str(error.get("message") or "")
    lowered = message.lower()
    if code == "FREE_LIMIT" or "free limit" in lowered:
        wait = re.search(r"retry after (\d+)\s*s", message, re.IGNORECASE)
        seconds = f"{wait.group(1)} seconds" if wait else "45 seconds"
        return f"the free tier allows one picture every {seconds} and this request is inside that window"
    if code == "SERVICE_UNAVAILABLE" or "at its limit" in lowered:
        return "the service is at its limit right now"
    return ""


def _refusal_for_status(response: Any, host: str) -> str:
    """One sentence for a service that answered with a status instead of a picture."""
    status = response.status_code
    said = _service_said(response)
    if said:
        return f"{said}, so nothing was drawn"
    if status == 429:
        return (
            "the free image service is rate limited right now (HTTP 429), so nothing was drawn; try again in a minute"
        )
    if status in (401, 402, 403):
        return (
            f"the image service at {host} wants an account or a paid plan (HTTP {status}), and this build "
            "does not sign up or spend, so nothing was drawn"
        )
    return f"the image service at {host} answered HTTP {status} instead of a picture, so nothing was drawn"


def _horde(
    instruction: str,
    out: Path,
    route: str,
    size: tuple[int, int],
    transport: Any,
    timeout_s: float,
    poll_s: float = HORDE_POLL_S,
) -> Answer:
    """Ask Stable Horde for the picture, wait for its queue, and verify what arrives.

    A different shape from the one GET: this is a job posted, polled and collected. It
    is behind the same `generate` because the caller should not have to know which kind
    of service it is talking to, and because both end in the same rule - a picture that
    decoded, or one sentence saying why there is none.
    """
    import base64
    import time as clock

    import httpx

    prompt = prompt_from(instruction)
    width, height = size
    base = str(route).rstrip("/") or HORDE_BASE
    host = urlsplit(base).hostname or "stablehorde.net"
    headers = {"apikey": HORDE_KEY, "Client-Agent": HORDE_AGENT}
    started = clock.monotonic()
    try:
        with httpx.Client(
            timeout=httpx.Timeout(60.0),
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            headers={**headers, "accept": "application/json"},
        ) as client:
            posted = client.post(
                f"{base}/api/v2/generate/async",
                json={
                    "prompt": prompt,
                    "params": {"width": width, "height": height, "steps": 20, "n": 1},
                    "nsfw": False,
                },
            )
            if posted.status_code not in (200, 202):
                return Answer.refused(_refusal_for_status(posted, host))
            job = posted.json().get("id")
            if not job:
                return Answer.refused(f"the image service at {host} accepted the request and returned no job id")
            waited = 0
            while True:
                checked = client.get(f"{base}/api/v2/generate/check/{job}")
                if checked.status_code != 200:
                    return Answer.refused(_refusal_for_status(checked, host))
                state = checked.json()
                if state.get("done"):
                    break
                waited = int(clock.monotonic() - started)
                if waited >= timeout_s:
                    return Answer.refused(
                        f"the picture was still queued at {host} after {waited} seconds "
                        f"(queue position {state.get('queue_position')}), so it was not waited for"
                    )
                clock.sleep(poll_s)
            done = client.get(f"{base}/api/v2/generate/status/{job}")
            if done.status_code != 200:
                return Answer.refused(_refusal_for_status(done, host))
            generations = done.json().get("generations") or []
            if not generations:
                return Answer.refused(f"the image service at {host} finished the job with no picture in it")
            data = base64.b64decode(generations[0].get("img") or "")
    except Exception as exc:  # a service that will not answer is a sentence, not a crash
        return Answer.refused(f"the image service at {host} could not be reached ({exc}), so nothing was drawn")

    try:
        fmt, drawn_w, drawn_h = verify(data)
    except NotAPicture as exc:
        return Answer.refused(f"the image service at {host} sent back something that is not a picture: {exc}")
    written = _save(data, fmt, out)
    waited = int(clock.monotonic() - started)
    return Answer(
        True,
        f"made {drawn_w}x{drawn_h} picture at {out}, drawn by the image service at {host} from the words "
        f'"{prompt}" after waiting {waited} seconds',
        {
            "path": str(out),
            "bytes": written,
            "width": drawn_w,
            "height": drawn_h,
            "format": "PNG",
            "drawn_by": host,
            "prompt": prompt,
            "waited_s": waited,
        },
    )


def _cloudflare(
    instruction: str,
    out: Path,
    route: str,
    size: tuple[int, int],
    transport: Any,
    timeout_s: float,
) -> Answer:
    """Ask Cloudflare Workers AI for the picture: one POST, a base64 image back.

    The token is read from the environment, never from the tree, and a build with no
    token refuses in its own words rather than sending an unauthenticated request.
    """
    import base64

    import httpx

    prompt = prompt_from(instruction)
    token = next((os.environ.get(name, "") for name in CLOUDFLARE_TOKEN_ENVS if os.environ.get(name)), "")
    if not token:
        return Answer.refused(NO_TOKEN)
    host = urlsplit(route).hostname or CLOUDFLARE_HOST
    # The model's own parameter list is `prompt` and `steps` and nothing else: it draws
    # at its own size and hands back `image` in base64, so a width or a height sent here
    # would be an invented field. What arrives is measured, and the sentence says the
    # size that actually came back.
    body = {"prompt": prompt, "steps": 4}
    try:
        with httpx.Client(
            timeout=httpx.Timeout(timeout_s),
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            headers={
                "authorization": f"Bearer {token}",
                "content-type": "application/json",
                "accept": "application/json",
                "user-agent": USER_AGENT,
            },
        ) as client:
            response = client.post(route, json=body)
    except Exception as exc:  # a service that will not answer is a sentence, not a crash
        return Answer.refused(f"the image service at {host} could not be reached ({exc}), so nothing was drawn")

    if response.status_code == 401 or response.status_code == 403:
        return Answer.refused(
            f"the image service at {host} refused the token on this machine (HTTP {response.status_code}), "
            "so nothing was drawn"
        )
    if response.status_code != 200:
        return Answer.refused(_refusal_for_status(response, host))

    try:
        payload = response.json()
    except Exception:
        return Answer.refused(f"the image service at {host} answered with something that is not JSON")
    if isinstance(payload, dict) and payload.get("success") is False:
        errors = payload.get("errors") or []
        first = errors[0] if errors and isinstance(errors[0], dict) else {}
        reason = str(first.get("message") or "no reason given")
        return Answer.refused(f"the image service at {host} refused the request: {reason}")
    result = payload.get("result") if isinstance(payload, dict) else None
    encoded = result.get("image") if isinstance(result, dict) else None
    if not encoded:
        return Answer.refused(f"the image service at {host} answered without a picture in it")
    try:
        data = base64.b64decode(encoded)
    except Exception:
        return Answer.refused(f"the image service at {host} sent a picture field that is not base64")

    try:
        fmt, drawn_w, drawn_h = verify(data)
    except NotAPicture as exc:
        return Answer.refused(f"the image service at {host} sent back something that is not a picture: {exc}")
    written = _save(data, fmt, out)
    return Answer(
        True,
        f'made {drawn_w}x{drawn_h} picture at {out}, drawn by the image service at {host} from the words "{prompt}"',
        {
            "path": str(out),
            "bytes": written,
            "width": drawn_w,
            "height": drawn_h,
            "format": "PNG",
            "drawn_by": host,
            "prompt": prompt,
        },
    )


def generate(
    instruction: str,
    out: str | Path,
    *,
    route: str = "",
    size: tuple[int, int] | None = None,
    transport: Any = None,
    timeout_s: float = TIMEOUT_S,
    poll_s: float = HORDE_POLL_S,
) -> Answer:
    """Ask the image service for the picture the instruction describes, and verify it.

    `route` is `config.image_route`: either a URL with `{prompt}` (and optionally
    `{width}` and `{height}`), which this fills in and asks with one GET, or the address
    of a service that draws from a queue, which this posts a job to and collects. An
    empty route is not an error to work around - it means nobody has said where the
    words may go, and the answer says that.
    """
    prompt = prompt_from(instruction)
    if not prompt:
        return Answer.refused(NOTHING_TO_DRAW)
    if not str(route).strip():
        return Answer.refused(REFUSAL)
    from ..config import check_base_url

    try:
        check_base_url("image", str(route))
    except ValueError as exc:
        return Answer.refused(f"the image service address is not one this build will send words to: {exc}")

    width, height = size or size_for(instruction)
    if CLOUDFLARE_HOST in str(route):
        return _cloudflare(instruction, Path(out), str(route), (width, height), transport, timeout_s)
    if "{prompt}" not in str(route):
        # No {prompt} in the address means the queue shape, not the one-GET shape: the
        # address is a service, and the service decides how a picture is asked for.
        return _horde(instruction, Path(out), str(route), (width, height), transport, timeout_s, poll_s)
    url = (
        str(route)
        .replace("{prompt}", quote(prompt, safe=""))
        .replace("{width}", str(width))
        .replace("{height}", str(height))
    )
    host = urlsplit(url).hostname or "the image service"

    import httpx

    try:
        with httpx.Client(
            timeout=httpx.Timeout(timeout_s),
            transport=transport,
            # A redirect is a different host, and the words are in the address that
            # would be re-sent to it. The service configured is the service asked.
            follow_redirects=False,
            trust_env=False,
            headers={"user-agent": USER_AGENT, "accept": "image/*"},
        ) as client:
            response = client.get(url)
    except Exception as exc:  # a service that will not answer is a sentence, not a crash
        return Answer.refused(f"the image service at {host} could not be reached ({exc}), so nothing was drawn")

    if response.status_code != 200:
        return Answer.refused(_refusal_for_status(response, host))

    data = response.content
    try:
        fmt, drawn_w, drawn_h = verify(data)
    except NotAPicture as exc:
        return Answer.refused(f"the image service at {host} sent back something that is not a picture: {exc}")

    path = Path(out)
    written = _save(data, fmt, path)
    return Answer(
        True,
        f'made {drawn_w}x{drawn_h} picture at {path}, drawn by the image service at {host} from the words "{prompt}"',
        {
            "path": str(path),
            "bytes": written,
            "width": drawn_w,
            "height": drawn_h,
            "format": "PNG",
            "drawn_by": host,
            "prompt": prompt,
        },
    )


@dataclass
class ImageGen:
    """The provider shape, for a caller that routes through `providers.base.Provider`."""

    route: str = ""
    name: str = NAME
    timeout_s: float = TIMEOUT_S

    def serve(self, request: dict[str, Any]) -> Answer:
        return generate(
            str(request.get("instruction") or request.get("prompt") or ""),
            Path(str(request.get("out") or "")),
            route=str(request.get("route", self.route) or ""),
            size=request.get("size"),
            transport=request.get("transport"),
            timeout_s=self.timeout_s,
        )
