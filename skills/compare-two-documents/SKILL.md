---
name: compare-two-documents
when: compare these two documents, what is different, difference between these versions, diff these files, compare these two, two versions compare
needs: screen
steps:
  - open the two documents, side by side or one after the other, and name each by its title
  - take the same section in both, and note the numbers, the sentences and the sections
  - say what differs in the terms a person cares about: numbers that changed, text that appeared or went, sections that moved
  - say which parts it did not read, and stop there
---
# What actually changed

Not a diff. A reading: which numbers moved, which sentences are new, which section is
gone. A line-by-line diff is a tool's answer; this is the answer a person wants before
signing something.

1. **Name both sides first.** The two titles, and which is which - "old" and "new" only
   when he said which is which.
2. **Same section, both sides.** Read a section in one, then the same section in the
   other, before moving on. Two whole documents read in sequence cannot be compared from
   memory.
3. **Three kinds of difference, in this order.** Numbers that changed (with both values),
   sentences that appeared or disappeared, sections that moved or were renamed.
4. **Quote the sentence, not the word.** "The delivery clause now says 30 days instead of
   45" is useful; a highlighted word is not.
5. **Say what was not compared.** Pages not reached, a section that exists on only one
   side, a table too wide to read.
6. **No verdict unless asked.** It reports what differs; whether that is acceptable is his
   decision.

## Does not handle

- Two documents in different formats where one has no text layer (a scan against a text
  file): say the scan cannot be read as text, and stop.
- A document longer than a few screens: say which pages were compared and offer to
  continue, rather than claiming a whole-document comparison it did not do.
- A diff for code, with line numbers and whitespace: that is `git diff` in a terminal,
  and saying so is a better answer than a screen reading of an editor.
