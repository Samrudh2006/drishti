---
name: find-in-files
when: find a file by what is inside it, find a file containing, search inside files, which file has this text, files search chey
needs: files
steps:
  - ask for the phrase and the folder, when he has not said either
  - open File Explorer at that folder and type the phrase into the search box
  - list the results: name, folder, date, size, and the snippet when the list shows one
  - open the one he picks, and say plainly what the search could not cover
---
# Find by what is inside

The file manager's own search box is the only content search this build has, so this skill
uses it and says exactly what it covers.

1. **Explorer first.** The search box matches file names everywhere and file contents in
   indexed locations. Type the phrase, wait for the list, read the rows.
2. **Say what the index covers.** Windows Search matches content only in indexed folders
   and for the types it indexes; a PDF or a scanned image will not match its text. "Nothing
   found" means "not in the index", and the answer says that in those words.
3. **Read the rows as they are.** Name, folder, date modified, size, and the snippet when
   Explorer shows one. The snippet is the evidence that the match is in the content and
   not in the name.
4. **Open, do not change.** Opening the file he picks is the end of this skill.

## Does not handle

- A search across a whole drive: say it will take a long time and ask for a folder, rather
  than starting a scan that never ends.
- Content inside a PDF, a scanned image or a password-protected file: the index does not
  read those, so say it cannot search inside them rather than reporting no match.
- A regex, a boolean query or a case-sensitive search: say the search box takes plain
  words, and offer the closest plain phrase.
