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
raw clipboard or screen data as proof of intent. A local machine already
controlled by malicious software is outside this boundary; logs and text filters
are not a substitute for OS isolation.

## Coverage and limits

The target gate denies known protected process names and reported secure controls.
The file tools reject Drishti configuration and data directories, checking the
resolved destination as well as the name given. The gate does not treat app text
as process identity. It cannot prove a missing native accessibility report or
know a protected control that the platform does not report. Native last-moment
checks are still needed for coverage when the foreground changes or the client
does not report its focused element. Runtime coverage is not a claim of OS isolation.

The first-run installer uses only fixed argument vectors. The Windows inventory
and media integrations still use fixed, product-authored PowerShell scripts;
these do not accept model output as code. Replacing them with native calls is
separate from blocking shell strings on agent-controlled paths.

Screen-based planner proposals cannot carry user authority. Known protected
targets are refused and recognized consequential actions require the local
Yes/No prompt. A model score cannot lower a deterministic risk floor. The
regular planning loop does not read raw clipboard text; pasting it asks even on
the direct-command path.

An arbitrary app can label a committing button innocuously, so a trusted label
is not proof of intent. Until per-operation authorization exists, only the
deterministic protected-target rules and the risk class are load-bearing.

The desktop sinks allow at most 40 counted actions per rolling minute in one
session. Cleanup can release inputs even after the cap. The planner shares a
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
