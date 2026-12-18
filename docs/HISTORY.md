# Asking the record: what happened, in the language he asked it in

**A log is not an answer.** The journal already holds one line per action - what was
sent, what the screen said before and after it, whether anything verified it. `drishti
journal` prints those lines in order. Nobody wants the order: they want one fact out of
it, and they ask for it the way they think - "where did I put that file", "ninna nenu em
chesanu", "నిన్న ఏం చేశావ్", "when did I last open chrome".

`src/drishti/history.py` is the journal's reader with a question in front of it.
`drishti recall "..."` asks it, and `drishti do "..."` answers the same questions when
they arrive through the instruction lane. No model is called, no screen is looked at and
nothing is sent: the answer is arithmetic on lines that are already on disk.

## The three rules an answer keeps

| rule | what it means | where it is held |
|---|---|---|
| the answer is in the record, or it is not an answer | a name the journal never wrote is answered with "nothing", never with the nearest line that looks like it | `test_a_name_the_record_never_wrote_is_not_answered_with_the_nearest_line` |
| a path is checked against the disk | a recorded path that is gone is printed as gone; a name that is not a path is printed as a name | `test_a_file_that_is_gone_is_printed_as_gone` |
| a dry run is not things that happened | planned lines are counted and named as planned, and a window with only planned lines says nothing was sent | `test_a_dry_run_is_not_reported_as_things_that_happened` |

The gaps are said rather than filled. A `type` line does not record which file it went
into, so "which files did I change" answers with the files that were opened and says in
the same breath that saves are not in the record. An app opened by hand is not an `open`
line, so "when did I last open chrome" says the journal only knows what Drishti opened
itself.

## The six questions, in three languages

| question | example | answered from |
|---|---|---|
| what happened on a day | "what did I do yesterday", "ninna em chesanu", "నిన్న ఏం చేశావ్" | every line in that day, grouped by verb, with the refusals kept |
| where a file went | "where did I put the invoice", "invoice ekkada pettanu" | the `open` lines that named it |
| when something was last opened | "when did I last open chrome", "chrome eppudu open chesanu" | the last `open` line that named it |
| which files were opened on a day | "which files did I change on Tuesday", "మంగళవారం ఏ ఫైల్స్ మార్చాను" | the `open` lines that named a path |
| how many actions | "how many actions yesterday", "enni panulu ninna" | the count, by verb |
| the last action | "what was the last thing you did", "chivari pani enti" | the last line that reached the client |

A day is read from "today", "yesterday", "monna", the Telugu and Tenglish words for
them, a weekday name in either language, and an explicit date. A day word said by ear
("ninnna") is matched at 0.85 similarity, which is above the 0.8 that separates "monna"
from "ninna" - two words that mean two different days.

The connective sentences are in the language the question was asked in. The evidence
under them is the record's own words, in every language: a translated file path would be
a second place for the truth to drift.

## What it deliberately cannot answer

The journal keeps what a line said. It does not keep the window a click landed in, the
name a document was saved under, the file a `type` went into, or anything that happened
outside Drishti. Each of those is answered as a gap. The alternative - answering from the
nearest line that mentions the name - reads better and is wrong, which is the failure
this module exists to avoid.

A question that is not one of the six is refused with the six it can answer, rather than
being answered as the closest one it knows. The gate's own corpus of screen questions
("why all this OBS?", "Settings lo privacy ekkada undi") is checked against this: none of
them is answered from the record.

## What is proven, and where

| Piece | How it is proven | Status |
|---|---|---|
| The six questions, in English, Tenglish and Telugu script | `tests/test_history.py` | passing |
| A name the record never wrote, a file that is gone, a dry run, typing with no open | `tests/test_history.py` | passing |
| The 40 real phrasings in `evals/tenglish_questions.json` are not answered from the record | `test_the_questions_the_product_already_answers_are_left_alone` | passing |
| The module imports nothing that can act, and answering writes nothing | `test_the_reader_reaches_nothing_that_can_act`, `test_answering_writes_nothing` | passing |
| The real loop writes a journal and the reader answers from it | `test_a_real_run_of_the_loop_can_be_asked_what_it_did` | passing |
| `drishti recall` exit codes, `--json`, and the `drishti do` hook | `test_the_command_answers_and_says_when_it_could_not` | passing |
| A live Windows session's journal | needs a desktop and a client | **unexecuted** |

The loop test runs the shipped `EngineLoop` with a scripted screen and a list of lines,
and answers from the journal that run wrote - the pipeline end to end, with the decider
scripted because there is no desktop in the build environment.

## Run it

```
drishti recall "where did I put the invoice"
drishti recall "ninna em chesanu" --json
drishti do "which files did I change on Tuesday"
```

Exit 0 is an answer; exit 1 is a sentence saying why there is none - no journal, or a
question the record cannot answer - so a script can tell the two apart.
