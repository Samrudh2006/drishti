---
name: mail-brief
when: check my mail, check my inbox, unread mail, summarise my inbox, any important emails, what needs a reply, mail chudu, naa mail chudu, inbox chudu, emails check chey
needs: browser
steps:
  - open "mail"
  - scan the unread rows and read the sender, the subject and the time of each
  - name the three that need a reply, and say why each one does
  - open the most urgent one and stop there
---
# The inbox in three decisions

The job is to take a wall of mail down to "three things need you", and to stop there.
Reading, naming and opening. No reply, no archive, no delete, no label.

1. **The window is the source.** Open mail, take one look at the list, and read the rows
   the page actually shows. If the list is still loading (empty rows, a spinner), wait for
   the first row's text rather than reading an empty list as an empty inbox.
2. **Say the size first.** How many unread, and over what window ("12 unread, the newest
   from 9:40".) A number he can check in one glance.
3. **Triage with the engine's own rules.** `drishti.inbox.triage` is the table: a
   newsletter, a receipt, an OTP, a shipping notice and a no-reply notification do not
   need an answer, and saying so is part of the work. Anything that asks a question,
   names a date or a deadline, or comes from a person he knows does.
4. **Name three, with the reason.** One line each: who, what they want, and why it is on
   the list - "asks for the marksheet by Friday". Urgent first, and urgent means a date
   in the next two days, not a word in the subject.
5. **Open the most urgent and stop.** Opening is the end of this skill; what happens in
   that thread is his, or another skill's.

## Does not handle

- A mailbox that needs a sign-in, or a second account he has not opened: say which one,
  and stop. Choosing an account is his.
- A list longer than the screen with no way to page: read what is visible, say it read the
  first screen only, and name the time the oldest row it saw was from.
- A thread with dozens of messages: say how many it saw rather than summarising a
  conversation it has not read.
