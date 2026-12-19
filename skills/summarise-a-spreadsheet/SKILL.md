---
name: summarise-a-spreadsheet
when: summarise this spreadsheet, what is in this sheet, read this csv, spreadsheet lo emi undi, sheet summary
needs: screen
steps:
  - open the file he named, and note how many rows and columns are visible
  - start at the header row, then the visible rows, keeping every number with its column
  - say the shape of it: rows, columns, and the range of each numeric column it saw
  - name anything obviously wrong, like a column that is empty or a total that does not match
  - answer his one question, and say which rows the answer came from
---
# What is in the sheet

The trap is a sum of the rows that happened to be on screen. This skill reports the range
it read, and never a total it could not see.

1. **The shape first.** Header names, how many rows are visible, how many columns. A
   sheet that starts at row 1 with a header is read as a header; one that starts mid-table
   is not.
2. **Numbers with their column.** A range per numeric column: "Amount: 1,200 to 48,000,
   twelve rows". The range is the honest summary; the sum is only right if every row is
   visible.
3. **Read the visible window, and say so.** "Rows 1 to 24 of a sheet that continues" is
   part of the answer, not a footnote.
4. **What is obviously wrong.** A column that is empty, a date column stored as text, a
   total row that does not equal the rows above it when both are visible, a duplicate row.
   Only things visible on the screen; not a guess about the file.
5. **One question, answered with its rows.** "The largest order is 48,000 in row 12."
6. **No editing.** Reading only: no sorting, no formulas, no fill.

## Does not handle

- A sheet wider than the frame: say which columns it could not see, and ask him to scroll
  or hide a column rather than guessing at the hidden ones.
- A formula bar value that differs from the cell's display (a rounded currency): say the
  display value is what was read.
- A question that needs every row of a long sheet: say the sheet is longer than the screen,
  name the range it read, and offer to read the next screen.
