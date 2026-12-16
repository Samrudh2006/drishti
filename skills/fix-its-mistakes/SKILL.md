---
name: fix-its-mistakes
when: try again, it went wrong, fix that, that is not what I meant, correct it, it typed in the wrong window, undo that, do it properly, tappu, correct chey, sariga chey, malli chey, adi tappu
needs: screen
steps:
  - read the error from the failed step and say which part failed
  - try the next route on the ladder for the same outcome
  - verify the retry before saying anything
  - if it already did the wrong thing, undo that first, then do the right one
  - if no route works, say which step failed and what the error said
---
# Fix its own mistakes

The worst outcome is not failing; it is failing quietly and making him say it all
again. So: another route, a verified retry, a correction when it already did the
wrong thing, and a plain failure when nothing works.

1. A step failed. Do not stop and do not start over from the top. Read the error
   with `drishti.repair.classify`: missing, stale, focus, slow, blocked,
   unsupported.
2. Try the next route for the *same* outcome, using the ladder the capture work
   already uses: the app's own command, then the accessibility tree, then the
   browser's protocol, then a keyboard shortcut, then the pixels. `Recover` walks
   the ladder and stops at the first route that is both done and verified.
3. Verify before speaking. If a route reports success and the screen did not
   change, that is a failure, not a success. `Recover` refuses to claim it.
4. If it already did the wrong thing, correct it without being asked:
   `wrong_window_typed` removes the text from the wrong window before typing it in
   the right one; `wrong_track_started` stops the wrong track before starting the
   right one. Undo always comes before redo, and `Fix` stops if the undo fails
   rather than leaving it half corrected.
5. A permission refusal is not a routing problem: say it needs rights this session
   does not have and ask, instead of trying four routes that cannot work.
6. When nothing works, say it in this shape: which step, which routes were tried,
   what each error actually said, and that nothing else was changed. Never silence,
   and never a success that did not happen.
