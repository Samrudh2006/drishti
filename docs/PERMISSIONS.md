# Tiers, per-app permissions, and the plan's hash

Three rules that decide what happens before a line runs, in `src/drishti/engine/`:
`tiers.py`, `appperms.py` and `planbinding.py`. Each one is enforced twice - in the
gate, where a person is asked, and in the sink, which is the last place before a line
leaves for the client - so a caller that skips the gate does not skip the rule.

## What an action costs (`tiers.py`)

Every line is put in one of three tiers, from the line itself and never from a model's
opinion of it:

| tier | what it is | examples |
|---|---|---|
| local | reversible here, reaches nothing outside this machine | move, scroll, focus, a safe key, a plain line into an ordinary named field, an ordinary named button, opening an installed app |
| changing | it changes something and we cannot say it is undoable | a click at pixels, an unnamed control, a field we cannot name, an unknown chord |
| irreversible | it spends, sends, deletes or reaches another person | a control named Send, Delete, Pay or Submit, a delete or send chord, a Return in a composing field, text with a line break, a credential field, anything unrecognised |

Unrecognised is irreversible on purpose: a new verb asks rather than quietly going ahead.

## What may be done in an app (`appperms.py`)

The level is per app, in `app-data/app-permissions.json`, and there is no "all apps"
row: a level set for one app never reaches another, and an app nobody has set gets the
default.

| tier | read only | confirm (default) | free |
|---|---|---|---|
| local | allow | allow | allow |
| changing | refuse | allow, with the gate's own questions standing | allow, and those questions are skipped |
| irreversible | refuse | ask | ask |

`read only` is the app's level, not the tier's: a line that types or presses is refused
even when its target is an ordinary named field, because that is acting in an app the
person said to look at only. `free` skips only the gate's two soft questions (a risk
score below `HIGH_RISK`, and the unknown-focus floor); the name floor, provenance, a
clipboard paste, a commitment and every irreversible line still ask.

```
drishti permissions                      # every app with a level of its own
drishti permissions set Chrome read_only
drishti permissions set Notepad free
drishti permissions clear Chrome
```

A file that cannot be read answers the default for every app. It never reads as `free`.

### The unnamed-control floor

An action that may not come back, on a control with no name of its own, is asked about in
words that say so: "..., and the control it acts on had no name of its own, so I am asking
first". It is narrow on purpose. A reversible action on an unnamed control gets no ask,
because a person can see what happened and undo it. A control whose only name belongs to
an ancestor is unnamed for this purpose, because `button in "Settings"` does not say which
button.

The yes is remembered for that control and that task, and it is cleared when the next task
starts: state that outlived its task would be a promise nobody made. What identifies the
control is the app, its role, the nearest named ancestor and **its absolute place on the
screen** - so a control in a list that has been scrolled is a different place and asks
again. That is the safe direction (an extra question rather than none) and it is a known
gap: the identity should be the parent control and the ordinal among that parent's
children, which the element rows do not carry yet.
`tests/test_unnamed_control_floor.py` holds the rule, the lifetime and the moved control.

A target the recovery ladder had to infer (`structure/ladder.py`, rungs `contained` and
`beside`) carries the same tier as an exact one, and inference never lowers it: a
recovered "Delete" or "Close" is irreversible and asks at every level, and a label found
beside an unnamed control is written onto it only when it makes the action cost more.
`tests/test_engine_ladder.py::test_a_recovered_close_is_a_close_and_asks_like_one`.

## A yes is about the plan that was shown (`planbinding.py`)

The plan is hashed over its canonical steps, in order. The approval carries the hash,
and the run is held to the plan:

* an approval whose hash is not the hash of its own steps covers nothing;
* a line that is not one of the approved steps is refused (`plan_changed`), including a
  changed target (`click #3` against `click #4`) and a changed argument;
* a step runs no more times than the plan showed it.

The refusal is recorded in `plan_refusals`, so the task ends as a failure that names the
line rather than as done with the line never sent.

## What the tests prove

| claim | test |
|---|---|
| a read-only app cannot act | `tests/test_engine_tiers.py::test_a_read_only_app_refuses_every_acting_line` |
| a read-only app can still be read | `tests/test_engine_tiers.py::test_a_read_only_app_still_shows_and_reads` |
| one app's level does not reach another | `tests/test_engine_tiers.py::test_a_read_only_app_is_the_one_set_and_no_other`, `tests/test_engine_app_permissions.py::test_one_apps_level_does_not_reach_another` |
| the default is the safe one | `tests/test_engine_app_permissions.py::test_an_app_nobody_has_set_gets_the_safe_default` |
| a broken file is not "free" | `tests/test_engine_app_permissions.py::test_a_broken_file_answers_the_default_not_the_loosest_level` |
| a send asks even with confirmations off | `tests/test_engine_tiers.py::test_a_send_asks_even_with_confirmations_off` |
| a send asks even in a free app | `tests/test_engine_tiers.py::test_a_send_asks_even_in_an_app_set_to_act_freely` |
| free differs from confirm | `tests/test_engine_tiers.py::test_free_skips_the_unknown_focus_question_and_confirm_does_not` |
| the sink refuses a read-only line | `tests/test_engine_tiers.py::test_the_sink_refuses_a_read_only_apps_line_before_it_reaches_the_client` |
| a changed plan covers nothing | `tests/test_engine_plan_binding.py::test_a_plan_that_changed_after_the_go_covers_nothing` |
| a changed step, target or argument is refused | `tests/test_engine_plan_binding.py::test_a_changed_target_is_refused`, `test_a_changed_argument_is_refused`, `test_a_step_that_was_not_shown_is_refused` |
| the sink refuses a line outside the plan | `tests/test_engine_plan_binding.py::test_the_sink_refuses_a_line_the_plan_does_not_contain` |

## Known limits

* The preview path asks the model for the plan, then asks again for the run, so the run's
  lines are not automatically the plan's. With the binding on, a run that diverges is
  refused rather than executed. Executing the approved steps directly, instead of asking
  again, is the follow-on change and is not in this patch.
* `strict_action_provenance = False` still turns off the commitment questions, and an
  irreversible line still asks: the tier rule is not one that flag can waive.
* The tier of a line is read from its target's names, which are the app's own text. A
  control an app names in a way none of the words cover is classified by its tier's
  default, and the gate's risk score still answers for it.
