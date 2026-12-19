---
name: read-the-error
when: read this error, what is this error, what does this error mean, stack trace, traceback, exception on screen, why did this fail, error code, error log, ee error enti
needs: screen
steps:
  - take one look at the window: the dialog, the console, the red text, and the element table
  - find the first line that names the failure, and the nearest frame in his own code
  - say what it means in one sentence, and name the most likely cause
  - say the one thing to check first, and stop there
---
# Which line matters

A trace is read from the first exception, not from the last line, and the frame that
matters is the one in his code, not the one in a library. Reading only; nothing here fixes
anything.

1. **One look.** The window's title, the dialog text or the console text, and the element
   table. `drishti.expert.Screen` is that look, and `drishti.expert.explain` answers first
   from a catalogue of known errors. `has_traceback` says whether this is a trace at all.
2. **The first exception is the error.** Everything after it is the path that got there.
   The last line is usually the least informative one on the screen.
3. **His frame, not theirs.** In a Python traceback, the bottom-most frame inside his own
   files is where to look; a line in `site-packages` is a consequence. Name the file and
   line if the screen shows them.
4. **One sentence of meaning, one likely cause.** "The file it opened is not valid JSON,
   so the parser stopped on line 3" - not a lecture on parsers.
5. **One thing to check first.** A specific place or value, not "check your code".
6. **Nothing secret.** A trace can carry a token, a path with his name in it, a connection
   string. Quote the shape, not the secret.

## Does not handle

- Text too small or cut off to read: say which part is unreadable and ask him to widen the
  window or zoom, rather than filling the gap with a plausible error.
- An error that is only a colour and a code with no message (a dialog with a number): say
  the message is not on screen, and give the code's usual meaning only if the catalogue
  knows it, naming it as the catalogue's answer.
- Fixing it: this skill reads. A fix is a separate instruction, with its own confirmation.
