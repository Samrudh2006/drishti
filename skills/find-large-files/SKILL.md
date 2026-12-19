---
name: find-large-files
when: find duplicate files, what is taking up space, largest files, what is eating my disk, duplicate photos, space check chey
needs: files
steps:
  - ask which folder or drive, when he has not said
  - one read-only command prints the largest folders and the identical files
  - report the sizes, and the space the duplicates would free
  - stop before deleting anything
---
# What is eating the disk, and what is the same twice

A read. The delete is his, and it is the most expensive click in this library.

1. **One folder, named.** A whole drive is a long scan, so it takes a folder or a drive he
   names and says how long it will take.
2. **One read-only command.** `run` a command that lists the folders by size, then groups
   files by content hash and prints each group with its total size. It prints; it does not
   delete, move or rename.
3. **Duplicates are identical bytes.** Same size and same hash. A group of one is not a
   duplicate, and two files with the same name in different folders are not either.
4. **The numbers he asked for.** The largest ten folders with their sizes, the duplicate
   groups with what they would free, and the total.
5. **The delete is his.** This skill ends with the list. Deleting a duplicate is a separate
   instruction with its own question, and it is never implied by this one.

## Does not handle

- A scan of a network drive or an external disk that is not connected: say which one is not
  there, and stop.
- A file it cannot read (permission denied, in use): say how many it skipped and why,
  rather than reporting a total that quietly excludes them.
- Deleting, moving or "cleaning up": that is a different instruction, and a wrong delete
  costs a file he cannot get back.
