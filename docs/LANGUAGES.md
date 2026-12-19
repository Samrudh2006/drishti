# The languages the instant lane answers, counted

Two lanes answer a command without a model call, and both are counted from the code that
does the answering. `drishti languages` prints the same numbers; this page and that
command are kept in step by a test (`tests/test_languages_published.py`), so the figure
quoted anywhere else has one source.

**The claim this page supports: 6 languages of whole-phrase commands, 177 phrases, plus
3 verb-final languages rewritten word by word (Telugu, Hindi, Tamil). Eight languages in
total. No other language is claimed, and no phrase is counted that a native speaker did
not write down.**

## Whole-phrase tables

A phrase table is a list of complete commands, each mapped to an English phrase the local
grammar already answers, so a distance, a key or a browser rule is decided in one place.
A sentence that is not one of these phrases goes to the planner untouched. Every phrase
below carries the person who wrote it, and the same rows live in
`tests/corpus/instant_phrases.json`, where a phrase with no source cannot ship.

| Code | Language | Phrases | Written by |
| --- | --- | --- | --- |
| zh | Simplified Chinese | 36 | upstream#929, charlie-chen-plus |
| ur | Urdu | 11 | upstream#952, Atiqumer |
| bn | Bangla | 20 | upstream#1063, AbuSufian777 |
| pt | Brazilian Portuguese | 28 | upstream#1150, theobarros22 and tiagovilasboas |
| ko | Korean | 45 | upstream#951, atukunare |
| ta | Tamil and Tanglish | 37 | upstream#999, tusharravindran |

## Verb-final rewriting

Telugu, Hindi and Tamil put the verb last, so a sentence in one of them is rewritten word
by word instead of matched whole: the light verb ("chey", "karo", "pannu") is recognised,
the words in front of it are tagged, and the tags spell an English phrase the same grammar
answers. A sentence this rewrite cannot read goes to the planner, never to the English
families - "type pannu" must not type the word "pannu".

| Language | Said as | Verb-last examples that run locally |
| --- | --- | --- |
| Telugu | Telugu script, Tenglish | "kindha scroll chey", "chrome open chey", "enter kottu" |
| Hindi | Devanagari, Roman Hindi | "neeche scroll karo", "chrome kholo", "ctrl c dabao" |
| Tamil | Tamil script, Tanglish | "keela scroll pannu", "chrome open pannu", "enter press pannu", "cmd+s அமுக்கு" |

Tamil's words come from the same speaker's list as its phrase table (upstream#999); the
forms that issue shows with an arbitrary name or key are composed by the grammar, which is
why "chrome open pannu" and "Safari-a thira" are not also listed as phrases. A Tamil
sentence that names something the grammar cannot read - "escape key azhuthu", where "key"
is spoken but is not part of a chord - goes to the planner rather than being guessed at.

## What is not claimed

- No language is claimed because a competitor claims it. A language appears here when a
  phrase table ships for it, or when the verb-final rewrite reads it.
- A phrase is not translated by this project. Every row names the speaker who wrote it.
- Coverage is not fluency: 45 Korean phrases are 45 commands, not a Korean interface. The
  planner answers everything outside them, in whatever language the request was made.
