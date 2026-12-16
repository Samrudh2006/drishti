---
name: inbox-on-autopilot
when: check my inbox, check my mail, any important emails, reply to my emails, summarise my inbox, inbox, unread mail, draft a reply, mail chudu, naa mail, emails check chey, inbox chudu, reply kavalsinavi, mail lo emi undi
needs: gmail
steps:
  - read the new messages
  - decide which ones actually need an answer, and say why
  - tell the user how many need him, and which
  - draft a reply to each one that needs it, in his own words
  - show each draft with its gaps and ask before sending anything
---
# Inbox on autopilot

The job is to take the inbox from "a wall of mail" to "three decisions", and to
stop there. **Drafting only. Never send.**

1. Read the new messages since the last run. If the user names a window ("today",
   "since Monday", "unread"), use it; otherwise take what is new.
2. Triage with `drishti.inbox.triage`. A newsletter, a receipt, an OTP, a
   shipping notice and a no-reply notification do not need an answer, and saying
   so is part of the work: an assistant that treats every message as work is noise.
3. Say the brief first, in the user's language: how many need an answer, which
   ones, and one line each. Urgent answers come first.
4. For each message that needs one, draft a reply with
   `drishti.inbox.draft_reply`, in his shape: short greeting, the one thing being
   answered, a closing. Where the answer needs his judgement - a price, a date, a
   yes or no he has not given - leave the gap visible instead of inventing it.
5. Show every draft with `Draft.render()`, which ends with the question. Then stop.
6. If he says yes to one, that is approval for that one message and nothing else.
   Send that one, report the message id, and go back to the next draft. A "yes"
   does not carry to the next message, and it never carries to a later run.

Never: send without a yes for that message, send a draft whose gaps are still
open, or invent a commitment (a price, a delivery date, a meeting time) that he
did not say. A wrong promise sent in his name is the worst outcome this skill has.
