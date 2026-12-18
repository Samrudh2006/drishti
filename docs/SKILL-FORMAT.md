# The skill format, and importing a skill from outside

A skill is a folder with a `SKILL.md` and, optionally, scripts and a recorded
replay. Nothing in the format belongs to Drishti, which is the point: a skill
written for another assistant can be dropped in, and a skill written here can be
read by a person in five minutes.

## The folder

```
my-skill/
  SKILL.md          required: the name, the trigger phrases, the steps
  replay.json       optional: a recorded sequence of element steps
  scripts/          optional: anything the steps call
```

## SKILL.md

```markdown
---
name: check-a-deploy        # lower case, digits and dashes, matches the folder
when: is it deployed, check the deploy, deploy status
needs: browser              # capabilities the skill requires, comma separated
steps:
  - tool: browser.open https://example.com/deploys
  - find the newest deploy row and read its status
  - say the status and the time, or say that the page did not load
---
Anything below the front matter is guidance for the model, not executed.
```

Only two keys are required: `name` and `steps`. `when` phrases are what make a
skill findable - a skill with no `when` can never be matched, and the loader says so
in its warnings rather than refusing the folder.

## Steps

A step is one of:

| Form | Meaning |
|---|---|
| `tool: <integration>.<action> <args>` | call an integration's action |
| `python: scripts/do.py <args>` | run a script that sits in the skill folder |
| `shell: <command>` | run a command on this machine |
| `http: <method> <url>` | one request, nothing else |
| free text | guidance for the model, in the user's own words |

A free-text step is not a failure: most of what a skill does is judgement, and
pretending otherwise would produce brittle scripts. The tool forms exist so the
parts that must be exact are exact.

## Capabilities

`needs:` names what must exist for the skill to run. This build declares `screen`,
`camera`, `gmail`, `ffmpeg`, `browser`, `media`, `files` and `none`. A skill that
needs something else still loads, with a warning, because an outside skill may need
a tool this build does not have and saying so is better than refusing the folder.

## Importing one

```
drishti skills --import-from path/to/my-skill
```

With no `--root`, the import lands in the user's own folder, `<data_dir>/skills`, which an
update does not replace, and `drishti skills` then reads it ahead of the skills that
shipped with the build - so an imported skill of the same name replaces the shipped one.

The import validates first and copies second, so a skill that cannot be loaded is
never half-copied. An existing skill of the same name is not replaced unless
`--overwrite` is passed. After the copy, `drishti skills` lists it
with any warnings, and `drishti skills "<a request>"` shows whether it matches.

## Drafts

A skill that was recorded from one run, or drafted by inspecting an app, has not
earned unattended running. It says so:

```markdown
draft: true
```

While that line is there (or while a `DRAFT` file sits in the folder), the skill
runs in **review**: every step is shown before it happens and only happens after a
yes, a no stops the run rather than asking on, and a failed step ends the review.
One full run with every step accepted removes the draft (`drishti.drafts.accept`).
A draft cannot be accepted without that run.

## What a skill must never do

- **Send anything in the user's name without their yes.** A skill that touches mail
  ends with a draft and a question, never with a send.
- **Guess a number that matters.** A dose, a price, a date, a duration: ask.
- **Claim a result it did not verify.** A step that reports success and changed
  nothing is a failure, and the skill says so.

## Drafting a skill from an app's structure

`drishti draft --url <page> --name <name> --when "<phrases>"` reads the structure the
page or app already publishes and writes a draft skill from it:

1. it lists the controls it found, with their roles and names;
2. it picks the likely entry points for a job - the search field and the button that
   submits it, or the fields of a form in order;
3. it writes `SKILL.md` (with `draft: true`) and a `replay.json` whose steps name
   elements rather than points, with the values left as `{gaps}`;
4. it marks the folder as a draft, so it runs in review until it is accepted once.

The draft records what the structure showed and what it could not work out, so the
parts that need a person are visible rather than guessed. A page with a search field
and no submit button says exactly that instead of inventing a step.

What this is not: an understanding of arbitrary software. It is a reviewable draft
built from what the accessibility layer and the DOM actually expose. When the
structure is thin, the draft is thin, and it says so.

## Running a skill as a script

A skill that worked once can leave a runnable file behind:

```
drishti script --skill skills/check-deploys
```

That writes `run.py` beside the `SKILL.md`, built from the skill's `replay.json`:

```
python run.py --url <page> --set search_deploys_value="hello deploys"
```

Why this matters: the second run of a repeatable job should be a program, not
another sequence of model decisions. A program is faster, costs nothing per step,
can be read and edited, and fails loudly. The generated script:

- names elements, never coordinates, so a moved button does not break it;
- takes the values as `--set gap=value`, so nothing personal is written into the file;
- stops with a clear message when an element is missing or a value was not supplied,
  instead of clicking whatever is nearest - which is the failure this is meant to
  avoid.

A skill whose steps are judgement rather than actions has nothing to script, and
`drishti script` says so instead of writing a file that silently skips half the job.
The generated script is ordinary Python that imports the same modules the agent uses.
