---
name: translate-the-screen
when: translate this, translate this page, what does this say in telugu, translate to hindi, translate this text, anuvad chey, translate chey
needs: screen
steps:
  - take the visible text in its own order, and keep what each line is: heading, list item, button, paragraph
  - keep names, numbers, codes and links exactly as printed
  - say the translation in the language he asked for, in the same shape
  - name any line it could not read, and stop instead of guessing it
---
# The page in the other language

Telugu, Hindi and English, and the layout has to survive: a heading stays a heading, a list
item stays an item, a button keeps the word it would carry in that language.

1. **Read the shape first.** The element table gives the text per control - up to 80
   elements and 4,000 characters in one look - and the frame gives the rest. Headings,
   labels, list items and paragraphs are translated as what they are, in the order they
   appear.
2. **Small print is a real limit.** The frame is scaled to a 1,280-pixel long edge, so body
   text is readable and 6-point footnotes are not. When a line cannot be read, say which
   one and ask him to zoom; do not translate a blur into a sentence.
3. **Keep what must not change.** Names, numbers, codes, dates and URLs stay as printed. A
   translated error code is a wrong code.
4. **Say which language it went into**, and answer in the same one if he replies.
5. **One paragraph, same shape.** If the screen shows three paragraphs, the answer has
   three, in the same order.

## Does not handle

- A page whose text is inside an image (a screenshot of a document, a scanned page): say
  the text is not readable as text, and ask for the source file or a zoom.
- A page longer than the screen: translate what is visible, and say how much was on the
  screen when it read - it does not scroll a page it was not asked to read.
- A language other than Telugu, Hindi or English: say which languages this build is tuned
  for, and offer the nearest of the three rather than a poor translation in a fourth.
