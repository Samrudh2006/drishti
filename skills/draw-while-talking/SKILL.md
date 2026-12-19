---
name: draw-while-talking
when: draw on my screen, circle that, point at it, show me where, annotate this, arrow to it, highlight this on screen
needs: screen
steps:
  - resolve what the instruction names to an element on screen
  - draw the shape around or pointing at that element
  - say the explanation in one or two short lines
  - take the drawing down when the explanation ends
---
# Draw while you talk

An arrow at the right control is worth a paragraph, and the overlay already
exists: click-through, always on top, and excluded from screen capture, so the
drawing can never appear in our own screenshots and confuse the next look.

1. Resolve the instruction with `drishti.annotate.shapes_for`, against the element
   tree. Shapes follow the rectangle UI Automation reported, never guessed
   coordinates. If the thing is not on screen, there is no shape: say that instead
   of pointing at where it used to be.
2. Supported shapes: circle, box, arrow, underline, label. A two-part instruction
   ("circle the error and point at Retry") gives two shapes.
3. Show it with `Painter.draw` on the excluded overlay, and say the explanation in
   one or two short lines. Words first, then ink: the ink is an aid, not the answer.
4. Take it down with `Painter.clear` when the explanation ends, or after the
   annotation's own timeout. Nothing we drew should outlive the sentence it was
   drawn for.
5. Never draw over a password field, and never draw on a window that is not the one
   being explained.

## Does not handle

- A thing that is not on screen: say it is not there, rather than drawing at where it used
  to be.
- A window it has no element tree for (a game, a video, a canvas): say there is nothing to
  point at, instead of circling a guess.
