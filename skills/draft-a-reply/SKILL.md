---
name: draft-a-reply
when: draft a reply, reply to this mail, write a reply, reply to this thread, answer this email, reply draft, reply chey
needs: browser
steps:
  - open the thread he is looking at, or the one he named
  - scan the thread and name the one thing the reply has to answer
  - the reply box is focused by its number, and the draft is typed in his shape: a short greeting, the answer, a closing
  - show him the draft and stop before Send
---
# A reply, in his words, unsent

The draft is the work. Sending is his, and one yes covers one message and nothing else.

1. **Read the thread before writing.** The last message from the other person is the one
   being answered; the ones before it are context. Name the ask in one line before typing
   anything - "he wants the date of the demo".
2. **His shape, not a template.** `drishti.inbox.draft_reply` gives the skeleton - a short
   greeting, the one thing being answered, a closing - with the middle left as a visible
   gap. Fill the middle from what he told you in this session; leave it as a gap when he
   has not.
3. **A gap stays visible.** A price, a date, a yes or no he has not given: leave it as
   `[the date you want]` and say so. An invented commitment sent in his name is the worst
   outcome this skill has.
4. **Show the draft, then stop.** `Draft.render()` ends with the question. Sending is the
   gate's question and his answer, per message, never carried to the next one.

## Does not handle

- A thread whose reply box is not there (a no-reply sender, a mailing list, a locked
  thread): say the thread cannot be replied to, and stop.
- A thread in a language he has not written in before: draft in the language of the
  thread, and say which language it chose.
- More than one question in the message: answer the first, and name the others as
  unanswered rather than writing a reply that quietly ignores them.
