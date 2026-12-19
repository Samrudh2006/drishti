---
name: tidy-a-folder
when: organise my downloads, tidy my downloads, sort my files, clean up my desktop, organise this folder, downloads sort chey, files arrange chey
needs: files
steps:
  - open the folder he named, Downloads by default, and count what is in it
  - plan the sort: which folders by type, which by month, and the count that goes in each
  - say the plan and the counts, and wait for his yes
  - one command moves the files and prints every move
  - report from the command's own output: what moved, what was skipped and why
---
# Sort the folder, and report the moves

There is no move verb in this build, so the work is one `run` command - which the gate
asks about, correctly, because it changes the disk. One question for the whole job beats a
hundred clicks, and the command's own output is the report.

1. **Look before planning.** The file count, the extensions, and the newest and oldest
   dates. A folder with 4 files does not need month folders; a folder with 300 does.
2. **Plan in two dimensions.** By type (Documents, Images, Installers, Archives, Video,
   Audio, Other) and, when there are months of files, a year-month folder inside each type.
   The plan is a table of folder to count, and he sees it before anything moves.
3. **Never overwrite and never delete.** A name that already exists in the target folder is
   skipped and named, not replaced. Nothing is deleted, ever: "Other" is where the odd ones
   go, not the bin.
4. **One command, printed.** A single `run` that walks the folder, moves each file, and
   prints one line per move. It prints the count it moved and the count it skipped.
5. **Report from the output, not the plan.** The command's stdout is the evidence. If it
   exited non-zero, say so with the message, and say which files it had already moved
   before it stopped.
6. **Say where things went.** One line per folder with its count, and the skipped list.

## Does not handle

- A folder that is not there, or a path that is a drive root: say so and stop.
- A file that is open in another program (the move fails): name it, and leave it where it
  is rather than retrying until it works.
- A sort that would move more than a few hundred files: plan by month only, say why, and
  ask again before running.
- Undoing the sort: this build has no undo for a move, so say that plainly instead of
  promising to put it back.
