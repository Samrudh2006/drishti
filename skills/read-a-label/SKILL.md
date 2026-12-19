---
name: read-a-label
when: read this label, what is this medicine, read the strip, what does this label say, medicine strip, expiry date
needs: camera
steps:
  - ask once, in the user's language, before the camera is turned on
  - turn the camera on
  - the label is held up to the camera
  - every line of text on it is read out
  - say what it is, the strength, and how often to take it
---
# Read a label or a medicine strip

1. Ask for the camera once, in the user's language, and wait for a yes. The lens
   is never opened without it.
2. Ask the user to hold the label steady and close enough to fill the frame.
3. Read the text as it is printed, then say, in the user's language:
   - what the medicine or product is
   - the strength on the pack
   - how often it says to take it, in the pack's own words
   - the expiry date, if it is printed
4. If a line is unreadable, say which line and ask for one more look. Never guess
   a dose: a wrong number here is worse than "I could not read that line".
5. Turn the camera off when the answer is given.

## Does not handle

- A strip with no strength or dose printed: say the pack does not print it, rather than
  inferring one from the name of the medicine.
- A label in a language it cannot read: say which language the label is in, and stop.
- Any advice beyond the pack: what the medicine is, its strength, how often the pack says
  to take it. A question about whether to take it is for his doctor, and the skill says so.
