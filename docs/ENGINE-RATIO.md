# How much of the engine is ours

Counted from the files on disk by `scripts/engine_ratio.py`: Python and Rust
source, blank lines and whole-line comments excluded. Do not edit these numbers
by hand - run the script with `--write`.

| | files | lines |
|---|---|---|
| ours: drishti (python) | 105 | 19001 |
| vendored: upstream brain (python) | 74 | 15336 |
| vendored: upstream clients (rust) | 59 | 13273 |

ours 19001 lines, vendored 28609 lines, 39.9% ours

The vendored engine is the upstream Python brain plus its Rust clients. Both have to
be replaced for the engine to be ours, so both are in the denominator. The ratio
only moves when a vendored module is replaced by ours, and the commit that does it
deletes the vendored file in the same change.
