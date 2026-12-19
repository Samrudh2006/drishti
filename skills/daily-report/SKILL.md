---
name: daily-report
when: daily report, today's report, what did i do today, standup notes, what changed today, daily update
needs: files
steps:
  - ask which repository or folder he means, when he has not said
  - run "git log --since=midnight --oneline" in "{folder}"
  - the output is read, and what moved is said: commits, files changed, and what is still uncommitted
  - save the report as a file and open it
---
# What actually changed today

"Write a report about today" has no source of truth, and a report without one is a report
that invents. The repository knows what happened, so the repository is what is read.

1. **The folder is named, never guessed.** The repo he says, or the one he is working in.
   When there is no name, ask once; a report about the wrong repository is worse than a
   question.
2. **Three commands, read-only.** `run "git log --since=midnight --oneline"`,
   `run "git status --short"`, and `run "git diff --stat"`. Each exits 0 or says why not;
   "not a git repository" is an answer, not a failure to hide.
3. **Say what moved, with the numbers.** Commits, files touched, lines added and removed,
   and the files still uncommitted by name. `run` reports the exit code and the output;
   both are quoted.
4. **No credit it did not earn.** A day with no commits says "no commits today, three
   files uncommitted". It does not fill the page.
5. **One page, then the file.** What got done, what is blocked, what is next - each a
   short list - saved as a file and opened.

## Does not handle

- A folder that is not a git repository, or a machine without git: say which, and stop.
  There is no other source of truth for this skill, and a guess is not one.
- Work that is not in a repository (meetings, reading, a lab): say the report only covers
  what the repository records, rather than inventing the rest.
- A push, a commit, a merge: this skill reads. Committing is his.
