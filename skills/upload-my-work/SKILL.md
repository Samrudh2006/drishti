---
name: upload-my-work
when: upload my assignment, submit my work, upload this file to the portal, attach my file to the form, assignment upload
needs: browser
steps:
  - open the portal page he named
  - the upload control opens the Open dialog, and the full path of the file is typed there
  - check the page now shows the file's name, and fill the note field when one is asked for
  - say what was attached, and stop before Submit
---
# The file, attached, unsent

A submission is the one click that cannot be taken back, so this skill ends with the file
attached and the page waiting.

1. **The right file.** The path he gave, and the name the page shows afterwards has to match
   it. A wrong file uploaded is worse than a failed upload, because it looks like success.
2. **The picker, not the page.** Pressing the upload control opens the system Open dialog;
   type the full path there and press Enter. If no dialog appears, say the upload did not
   happen.
3. **The evidence.** The page must show the file's name and size after the picker closes.
   "Uploaded" with nothing listed is not uploaded, and the skill says which it saw.
4. **The note, if one is asked for.** The text he gave; a gap he has not filled stays
   visible, exactly like a reply.
5. **Stop before Submit.** The button is his. A coursework portal that accepts the wrong
   file twice is a worse outcome than a form left open.

## Does not handle

- A portal that needs a sign-in, an OTP or a CAPTCHA: stop, and say which one it is.
- A file that is not on this machine, or a folder instead of a file: say which, and stop.
- A size or type limit the page prints: say the limit and the file's size, and stop before
  trying, rather than letting the page reject it.
- A second file, or a second page of the form: this skill attaches one file to one page.
