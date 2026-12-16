# How much of the engine is ours

Counted from the files on disk by `scripts/engine_ratio.py`: Python and Rust
source, blank lines and whole-line comments excluded. Do not edit these numbers
by hand - run the script with `--write`.

| | files | lines |
|---|---|---|
<<<<<<< HEAD
| ours: drishti (python) | 146 | 28154 |
| vendored: upstream brain (python) | 36 | 7946 |
| vendored: upstream clients (rust) | 59 | 13273 |

ours 28154 lines, vendored 21219 lines, 57.0% ours
=======
| ours: drishti (python) | 131 | 27859 |
| vendored: upstream brain (python) | 52 | 8315 |
| vendored: upstream clients (rust) | 59 | 13273 |

ours 27859 lines, vendored 21588 lines, 56.3% ours
>>>>>>> server: the session is ours

The vendored engine is the upstream Python brain plus its Rust clients. Both have to
be replaced for the engine to be ours, so both are in the denominator. The ratio
only moves when a vendored module is replaced by ours, and the commit that does it
deletes the vendored file in the same change.
