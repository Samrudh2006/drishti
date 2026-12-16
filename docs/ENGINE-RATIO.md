# How much of the engine is ours

Counted from the files on disk by `scripts/engine_ratio.py`: Python and Rust
source, blank lines and whole-line comments excluded. Do not edit these numbers
by hand - run the script with `--write`.

| | files | lines |
|---|---|---|
| ours: drishti (python) | 127 | 24506 |
| vendored: upstream brain (python) | 57 | 11630 |
| vendored: upstream clients (rust) | 59 | 13273 |

ours 24506 lines, vendored 24903 lines, 49.6% ours

The vendored engine is the upstream Python brain plus its Rust clients. Both have to
be replaced for the engine to be ours, so both are in the denominator. The ratio
only moves when a vendored module is replaced by ours, and the commit that does it
deletes the vendored file in the same change.
