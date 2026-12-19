---
name: fix-its-mistakes
when: try again, it went wrong, fix that, that is not what I meant, correct it, it typed in the wrong window, undo that, do it properly, tappu, correct chey, sariga chey, malli chey, adi tappu
needs: screen
steps:
  - the error from the failed step is read, and the part that failed is named
  - retry the same line once when the failure is transient, and check the screen after it
  - verify the retry before saying anything
  - if the retry did not work, say which step failed and what the error said
---
# Fix its own mistakes

The worst outcome is not failing; it is failing quietly and making him say it all
again. So: one verified retry, then a plain failure that names the step and the
error.

1. A step failed. Read the error and say which part failed: the target was not
there, it went stale, focus was elsewhere, the screen was slow, a permission
refused, or the client does not support it.
2. Retry the same line once, and only when the failure is transient. That is what
the engine actually does: `engine/recover.py` judges the error and retries once on
a retryable code, then stops. It does not walk a ladder of routes, so do not
promise a second route to the same outcome.
3. Verify before speaking. A line that reports success and a screen that did not
change is a failure, not a success: the done check refuses that claim.
4. If it already did the wrong thing, undo it before doing the right one. This is
not implemented in the engine today - do not claim a correction you cannot make;
say what went wrong and what you would undo.
5. A permission refusal is not a retry problem: say it needs rights this session
does not have and ask, instead of retrying something that cannot work.
6. When nothing works, say it in this shape: which step, what the error actually
said, and that nothing else was changed. Never silence, and never a success that
did not happen.

## Does not handle

- An undo of something already done: this build has no undo for a click or a typed field,
  so say what went wrong and what would need undoing, rather than claiming a correction
  it cannot make.
- A refusal from the gate or a permission: that is not a transient failure, so it is said
  once and not retried.
