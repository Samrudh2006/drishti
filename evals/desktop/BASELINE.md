# The human baseline

The harness produces a number. On its own that number says nothing a reader can act on:
"31 of 40" is only good or bad against what the same forty tasks cost a person. So the
same forty tasks, in the same order, from the same starting state, with the same
checkers, done by hand.

This file is the procedure. It is short because the runner does the work: a human run is
the same program with `--human`, and it uses the same `check.py` that grades Drishti.

## Who

One person, the same person for all forty tasks.

- **english**: any adult who uses Windows daily.
- **tenglish** and **telugu**: a person who reads Telugu, because the style is the point.
  The product's own user is the right person for these two, and he is also the person the
  product is built for, which is stated here rather than hidden.

Run one person per style. Do not average two people, and do not let the English person's
time stand in for the Telugu styles: a comparison across styles is only valid when the
person reads the style.

## What the person is told

Only what the runner prints: the instruction, one at a time. Not the task list, not the
checker, not which task is next, and not what the previous person scored. A baseline taken
by someone who knows the answer is a rehearsal, not a baseline.

## What the person may use

Their own hands, their own machine, their own habits. Not Drishti: the client is not
started in a human run, and the reset kills the apps the tasks use, so nothing the product
did earlier is in the state.

## The clock

From the instruction appearing on screen to the Enter that ends the task. That includes
reading the instruction, thinking, and correcting a wrong turn inside the task. It is
deliberately the same span the machine's number covers (the instruction handed over to the
task finished), so the two are comparable.

Two rules that keep it honest:

- **No retries.** A task that was got wrong is recorded as a failure by the checker. The
  person may not undo and try again, and may not ask what went wrong.
- **No do-overs between runs.** If the person has already seen a task in an earlier
  repetition, say so in the results file. A second pass by the same person on the same
  tasks is a practice effect, not a baseline.

## How

```sh
# one style, the person at the keyboard, Enter ends each task
python -m evals.desktop.run --human --style english --out results/human-english.jsonl

# the two Telugu styles, the same person, after a break
python -m evals.desktop.run --human --style tenglish --out results/human-tenglish.jsonl
python -m evals.desktop.run --human --style telugu --out results/human-telugu.jsonl
```

Each run writes `results/summary.json` beside the rows and prints the table. The summary's
`driver` field says `a person`, so a human row can never be read as a product row.

The run takes about an hour per style for a careful person. That is the cost of a baseline
and it is paid once per release, not per commit.

## What the comparison means, and what it does not

It means: on these forty tasks, from these starting states, judged by these checkers, a
person who reads the language scored X and the shipped client scored Y, on the same
machine, in the same session order.

It does not mean:

- **That a person is the ceiling.** A person at a keyboard with their own habits is very
  good at this, and the machine's row is a machine's first attempt at each task. Losing to
  a person is the expected result and is not by itself a failure.
- **That the human was trying their hardest.** No time pressure was applied and none
  should be: a rushed person measures the clock, not the task.
- **That the tasks are representative of a workday.** They are forty tasks chosen because
  their outcome can be read off the machine afterwards, which is a different property.

## What to record with the numbers

The person's role (not their name), which style they read, whether they had seen the tasks
before, the machine, and the date. All of it goes in `RESULTS.md` beside the table, because
a human baseline without the person is a number with no meaning.
