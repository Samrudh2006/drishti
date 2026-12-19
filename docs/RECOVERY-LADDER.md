# The element recovery ladder

A person says "click Save" and the control is called "Save changes", carries an
ampersand mnemonic, is upper-cased, or has no name at all with the word sitting beside
it. Until this landed, that was a refusal or a click at a coordinate. Neither is good
enough, and a click at a coordinate is the worst thing this product can do.

`src/drishti/structure/ladder.py` resolves a name through a fixed sequence of
recoveries. Each rung is weaker evidence than the one before, the first rung that can
answer does, and a rung that finds more than one control stops the ladder and asks.

## The five rungs, in order

| rung | what it accepts | why it is here |
|---|---|---|
| `exact` | the control's name, trimmed, is the name the person used | nothing was added, removed or re-spelled: this is the app's own word for the control |
| `variant` | the same name after NFKC, case folding, collapsed whitespace, a leading `&` mnemonic, a trailing colon, ellipsis or accelerator like `(Ctrl+S)` | the difference is invisible on screen or added by the platform, so it is still the same name |
| `contained` | one name carries the other on word boundaries: asked "Save", the control is "Save changes"; asked "Save changes", the control is "Save" | the app added a qualifier or the person did. The first rung that infers intent rather than spelling, so it comes third |
| `beside` | the control has no name of its own and the word is a text label in the same row or directly above or below it, or the group around it is named the word | reads geometry instead of the tree's own word, so it is the weakest name rung. A control with a word of its own is never given a neighbour's label |
| `reread` | the frame is read again once, and rungs 1-4 run on the fresh list | a control that appeared after the read (a dialog opened, a list rendered) is found here, and a stale list is never trusted: an exact match on a three-second-old table is an old answer, not an exact one |

The order is the design: name identical, then name identical after invisible
normalisation, then a name with words added or removed, then the layout, then the frame
itself. A later rung is not evidence about an earlier ambiguity, which is why an
ambiguous rung asks instead of continuing.

## The two rules

* **It finds, it never guesses.** Two or more candidates on a rung stop the ladder and
  return `ask` with every candidate named. There is no score, no closest match, no
  ranking that always returns something. A caller that cannot ask a person treats `ask`
  as "do not act".
* **It never decides what an action costs.** A recovered control goes through the same
  gate and the same tiers as a typed one. A recovered "Delete" or "Close" is
  irreversible and asks at every permission level; an unnamed recovered control is still
  a `changing` click. A label found beside an unnamed control is written onto it only
  when it makes the action cost more, never to make a control look named - recovery may
  raise what a line costs and never lower it.

A greyed-out control is found and reported, not skipped: a rung that finds the only
"Save" disabled stops with `ask` rather than letting a later rung route around it to
some other control.

## Where it is used

* `client/byname.py` - the product's click-by-name. A tie is no longer broken by
  scoring: it is a question, and `click_by_name` exits 12 without clicking.
* `engine/routines.py` - routine replay. The recorded role is kept, a renamed control is
  recovered, and a dialog or greyed-out target is still refused.

The live planner path still picks `#N` from the table the model is shown; holding that
pick to the ladder's answer is the next step and is not in this change.

## What the tests prove

| claim | test |
|---|---|
| each rung recovers the control it is aimed at | `tests/test_engine_ladder.py` (one test per rung, both directions) |
| two candidates are a question, never a pick | `test_two_controls_that_both_carry_the_name_are_a_question_not_a_pick`, `test_a_label_beside_two_unnamed_controls_is_a_question` |
| a stale list is never trusted | `test_a_stale_list_is_never_trusted_even_when_it_matches_exactly` |
| a recovered irreversible control asks at every level | `test_a_recovered_delete_is_irreversible_and_asks_at_every_level`, `test_a_recovered_close_is_a_close_and_asks_like_one` |
| recovery never lowers a tier | `test_a_label_that_says_nothing_risky_leaves_an_unnamed_control_changing` |
| no wrong recovery on the corpus | `tests/test_engine_ladder_corpus.py` (measured by `scripts/measure_element_ladder.py`) |

## The measurement

`scripts/record_element_tables.py` records the element tables the test suite itself
builds into `tests/corpus/element_tables.json`. `tests/ladder_corpus.py` perturbs each
control the way a real app renames one - a suffix, a mnemonic prefix, a case change,
extra whitespace, a label moved onto a neighbour - and asks the ladder for the name the
person would have said.

Measured on the corpus as recorded on 19 December 2026: 208 pairs, 206 recovered, 2
missed (one-letter names, which containment refuses on purpose), 0 wrong, 0 guessed;
by rung, exact 42, variant 84, contained 41, beside 39. A second control forced to carry
the same exact name produced 7 questions and 0 picks. `wrong` and `guessed` are asserted
zero in the test, so the number is enforced rather than reported.
