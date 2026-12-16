# How much of the engine is ours

Counted from the files on disk by `scripts/engine_ratio.py`: Python and Rust
source, blank lines and whole-line comments excluded. Do not edit these numbers
by hand - run the script with `--write`.

| | files | lines |
|---|---|---|
| ours: drishti (python) | 82 | 12497 |
| vendored: freefall brain (python) | 94 | 19525 |
| vendored: freefall clients (rust) | 59 | 13273 |

ours 12497 lines, vendored 32798 lines, 27.6% ours

The vendored engine is freefall's Python brain plus its Rust clients. Both have to
be replaced for the engine to be ours, so both are in the denominator. The ratio
only moves when a vendored module is replaced by ours, and the commit that does it
deletes the vendored file in the same change.
