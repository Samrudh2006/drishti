---
name: focus-session
when: start a focus session, help me focus, focus mode, i need to work, start studying, study session, chaduvukoval, focus chey
needs: screen
steps:
  - ask which document and how long, when he has not said
  - press win+d
  - open the document he named
  - say the one thing he is working on and the length, and offer three questions from the page when he says he is done
---
# Clear the desk, open the one thing

Starting is the friction, so this skill makes the desk empty and the document open in two
actions and then gets out of the way.

1. **Show the desktop, do not close anything.** `press win+d` minimises everything and
   loses nothing. Closing is in the engine's destroy class, it asks once per window, and a
   close on a document with unsaved work loses it - so a window is closed only when he
   names it, one question each.
2. **One document.** The one he named, opened by `open`. If he named a topic and not a
   file, say you need the file rather than picking something plausible.
3. **Say the length and the subject.** One line: "45 minutes on the DBMS unit 3 notes."
   There is no timer in this build - `wait` stops at ten seconds and a task cannot come
   back later - so do not promise one. Say the length as an agreement, not a countdown.
4. **The three questions, when he says he is done.** Read the page he studied and ask
   three questions from it, one at a time, marking his answers against what the page
   actually says. A question the page does not answer is not a fair question; drop it.

## Does not handle

- A document that is not on this machine (a link he has not opened): say the file was not
  found, and stop rather than opening a browser tab that may not be it.
- A request to close the distracting windows: name each window and ask, one at a time.
  A "yes" for one window is not a yes for the next.
- A timer, an alarm, or "tell me when 45 minutes are up": say plainly that this build
  cannot come back later, and stop. That is a capability this product does not have yet.
