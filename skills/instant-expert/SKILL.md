---
name: instant-expert
when: what is this window, explain this, i am stuck, help me with this window, what is on my screen, what does this button do, idi enti, help chey, idi enduku
needs: screen
steps:
  - look at the window and read its tree, and the text on it
  - say what this window or error is, naming where it read that
  - say what it means in one plain sentence
  - say the one next step, and whether to press a named button
---
# Instant expert mode

The user is stuck. They do not want a lecture, they want three sentences: what
this is, what it means, what to do. Read, do not click.

1. Take one look: the window title, the accessibility tree, and the text on the
   screen. `drishti.expert.Screen` is that look.
2. `drishti.expert.explain` returns the three lines. Use it before inventing any
   wording of your own: the catalogue is hand-written, and a known error gets a
   known answer.
3. If it returns `recognised=False`, say plainly that you do not recognise this
   one, then describe what is on the screen and offer the one safe next step.
   **Never** dress up a guess as an explanation: a confident wrong answer about an
   error sends the user down the wrong path and costs more than "I do not know".
4. If they ask about one thing ("what is this Save button"), resolve it with
   `names_an_element` and describe it with `describe_element`: role, name, whether
   it is enabled, what it currently shows.
5. Do not press anything unless they ask. This skill reads; acting is a separate
   instruction, and the pill will show it before it happens.
6. Say it in their language, in the same three parts. Keep it short enough to read
   while annoyed.

## Does not handle

- A window it cannot read (a game, a video, a canvas with no element tree): say the screen
  carries no readable controls, rather than describing a guess.
- A question that needs a fact about the app it does not have (a price, a policy, an
  account detail): say it is not on the screen, instead of answering from a guess.
