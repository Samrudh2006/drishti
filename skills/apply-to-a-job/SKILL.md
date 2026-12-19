---
name: apply-to-a-job
when: apply to this job, fill this application, job application, internship application, application form, fill this form for me, apply chey, job ki apply, application fill chey
needs: browser
steps:
  - open the posting or the application page he named
  - wait window "Apply"
  - open the facts file he owns, and stop when there is no file
  - scan the form and list every field it asks for, in the order the page shows them
  - fill only the fields whose answer is in the facts file, and leave every other field empty
  - say which fields were filled, which were left empty and why, and stop before Submit or Apply
---
# Apply to a job, and stop one step before the button

The expensive mistake is a wrong answer on an application, and it is expensive in a way
a failed application is not: a field left empty is a question he answers in ten seconds,
a field answered with a guess is a lie he finds out about later. So this skill fills what
it knows, names what it does not, and never presses the button.

1. **The facts file is the only source.** He keeps one file of application facts: name,
   phone, email, college, degree, graduation year, CGPA, GitHub, and the paths to his
   resume and marksheets. Open it by the path he gave. When there is no path and no file,
   stop and ask for one. Nothing else is a source - not his chat history, not an old
   email, not what a page says about him.
2. **Read the form before touching it.** Take one look at the element table and list every
   field, in page order, with the label the page prints. That list is what the report at
   the end is built from, so it uses the page's own words.
3. **Fill by name, never by position.** Focus the field by its number, then type the value
   copied out of the facts file. A dropdown is opened and the option that matches exactly
   is pressed; when no option matches, the field stays empty.
4. **A required field with no fact stays empty.** Name it in the report. Never invent a
   date of birth, a graduation year, a CGPA, a notice period, a salary expectation or an
   answer to "why do you want this role". "Not answered" is true; a guess is not.
5. **An upload is a file picker.** The resume is attached by pressing the upload control,
   typing the full path into the Open dialog and pressing Enter. If the picker does not
   appear, say the upload did not happen rather than typing a path into the page.
6. **Stop before the button.** Submit, Apply, Send application: the run ends with the
   list, not the press. "Apply" is already in the engine's send class, so the gate would
   ask anyway; this skill does not get that far.
7. **The report he reads**, in this shape: the role and the company; every field filled,
   with its value; every field left empty, with the question it asks and why it was
   skipped; the file attached; and the line "nothing was submitted".

## Does not handle

- A page that asks him to sign in, or a CAPTCHA: stop, say which one it is, and hand it
  back. Signing in is his, and a challenge is not something to work around.
- A form drawn in a canvas or a PDF viewer that publishes no field names: the table is
  empty, so say the page shows no fields to fill instead of clicking at guessed places.
- A form that continues on a second page: fill what is on the page in front of you, say
  the form continues, and stop.
- A field whose fact is in the file but in a shape the page rejects (a date format, a
  phone format): say which field and what the page wants, and leave it.
