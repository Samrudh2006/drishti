# Which refusal answers first

More than one rule can refuse the same line, and until now nothing said which one answers.
Every new rule landed wherever it was written and silently took precedence over whatever ran
before it: the naming rule fired on a credential field and replaced "this is a credential
field" with "name it #3 instead", which invited the model to press it by number. Nothing
unsafe happened, and that is the problem - the protection held by luck of ordering.

This file is the order. It is a rule about the code, not a description of it: a new refusal
goes where the list says, and if it cannot, the list is wrong and gets changed first.

## The order

1. **The stop.** Nothing runs after a stop, at any layer, whatever else is true of the line.
   A person who has stopped the program has said the only thing that needs to be heard.

2. **The credential rule.** Never type into, or press, a field the platform or the name
   says is a credential field. It outranks everything below because the harm is a secret
   leaving the person's machine, it is irreversible in a way a wrong click is not, and the
   signal is the most specific one we have: the platform's own password flag.

3. **A person's yes.** A commitment-class line - a send, a delete, a purchase, a payment -
   does not reach `allow` without an answer from a person, and the answer is a token the
   plan cannot mint for itself. It outranks the tiers because it is narrower: it is about
   one class of line, and it is the person's authority rather than a policy about them.

4. **The tiers and the protected targets.** Elevation windows, drive-mode restrictions and
   the app's own level. Among protections the narrower and more specific beats the general,
   and this is the general one: it answers after the three above it.

5. **Freshness.** A line aimed at a screen that has changed since it was read is not sent.
   This is a correctness refusal rather than a protection: nothing is at risk, the line is
   simply aimed at a picture that no longer exists. It outranks the ones below because a
   line that would be wrong is worse than a line that would be right but badly aimed.

6. **The mode.** Guide and dry run say what the mode does not do. It is a statement about
   the program's setting rather than about this line.

7. **The naming hint, which no longer refuses.** A pixel click that lands on a control the
   table already numbers is now carried out as a press on that control, and the answer says
   so. It was the only refusal on the list that helped the model rather than protecting the
   person, and refusing cost the person a turn to defend a distinction they cannot see: the
   same control, reached two ways. Two things keep it honest. The line that runs is judged
   at the stricter of the two tiers, never the named press's own, so the substitution can
   only raise the bar - a pixel click an app set to read-only would have refused is not
   allowed through because the control under it has a name. And a coordinate click on
   something unnamed still goes to the pixel, because a canvas has no name to press.

## What this changes in the code

One thing, tonight: `_nameable_under` returns None for a control the credential check names,
so the line reaches the sink and the credential refusal answers. `tests/test_protected_targets_wire.py`
already asserted the credential sentence; it caught the ordering and it pins it.

## What it does not change

Nothing else. The layers stay where they are. A rule that turns out to be in the wrong place
moves to the right place when it is next touched, with a test that says which ordering it is
protecting, rather than as a refactor for its own sake.
