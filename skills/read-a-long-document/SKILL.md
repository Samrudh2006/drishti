---
name: read-a-long-document
when: read this pdf, summarise this document, what does this pdf say, answer from this document, read this report, document chudu
needs: screen
steps:
  - open the document he named, or take the one in front
  - note the page number the reader shows, then the text on that page
  - keep the page number with what it read, one page at a time
  - answer the question in one paragraph, with the page number each fact came from
---
# Read it, and say which page

The answer is only useful if he can check it, so every fact carries the page it came from
and every page number is the one the reader printed, not a count of scrolls.

1. **One look first.** The document's title, the page number control, and the text on the
   page. If the reader does not show a page number, say so and stop rather than numbering
   pages yourself.
2. **Page by page.** Read the visible text, note the number, scroll, repeat. A PDF viewer
   that reflows (a phone layout, a zoomed text column) breaks the page-to-screen mapping,
   so read at fit-page.
3. **Keep the page with the fact.** Every line in the answer ends with "(p. 12)". A number
   without a page is a number he has to go looking for.
4. **Say what was not read.** Pages skipped to find the answer, text in an image that did
   not come through, a table too wide for the frame: name them. `drishti.screenanswer`
   reads one frame at a time and says what it saw; it is not an index of the file.
5. **One paragraph, then the page list.** The answer first, then the pages it used.

## Does not handle

- A scanned document with no text layer and pages too small to read on screen: say the
  page is not readable at this zoom, and ask him to zoom in rather than guessing at the
  words.
- A question that needs a page it has not scrolled to: say which pages it read, and offer
  to continue from there.
- A number that would have to be calculated from a table it cannot see whole: say the
  table is wider than the frame, and stop.
