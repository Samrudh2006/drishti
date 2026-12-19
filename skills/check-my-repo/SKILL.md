---
name: check-my-repo
when: check my repo, github checks, is my build passing, failing checks, open pull requests, new issues, repo status, ci status
needs: browser
steps:
  - open the repository page he named
  - say the check status in words, not in colour: passing, failing, queued
  - list the open pull requests with their title and age, and the issues opened since his last look
  - name what needs attention first, say why, and open that page
---
# What is red, in words

A status dot is not evidence. The element table carries a role, a name and a value, not a
colour, so this skill reads the words the page prints - "All checks have passed", "1
failing check", "Queued" - and refuses to guess at a colour it cannot see.

1. **Load first, read second.** A page with skeleton rows or "Loading" is not a page with
   no failures. Wait for the status text, then read it.
2. **The three pages, in order.** The repository's own page (the default branch's status),
   the Actions runs for that branch, and the pull request list. The first is the summary,
   the second is the evidence, the third is the queue.
3. **Name what is failing.** The workflow's name, the branch, and the step the log says
   failed when the page shows it. "CI is red" is not a report; "the windows job failed at
   the packaging step" is.
4. **The pull requests, with age.** Title, who opened it, and how long it has been open.
   A three-day-old review request is the thing a person forgets.
5. **Issues since his last look.** New issues, not every open one, and the count.
6. **One recommendation, and the link.** Which page to open first, and why that one.

## Does not handle

- A private repository whose page asks him to sign in: say so and stop. His session, his
  sign-in.
- A page that has not loaded, or a repository that does not exist under that name: say
  which, and stop. Do not report "no failures" from a page that never rendered.
- Actions on a fork, or a status from an app that reports only a colour with no text: say
  the status cannot be read as text, and name the app.
