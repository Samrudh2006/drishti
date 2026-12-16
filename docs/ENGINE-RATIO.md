# How much of the engine is ours

Counted from the files on disk by `scripts/engine_ratio.py`: Python and Rust
source, blank lines and whole-line comments excluded. Do not edit these numbers
by hand - run the script with `--write`.

| | files | lines |
|---|---|---|
<<<<<<< HEAD
| ours: drishti (python) | 96 | 16568 |
| vendored: upstream brain (python) | 89 | 18232 |
| vendored: upstream clients (rust) | 59 | 13273 |

ours 16568 lines, vendored 31505 lines, 34.5% ours
=======
| ours: drishti (python) | 99 | 17542 |
| vendored: upstream brain (python) | 79 | 16716 |
| vendored: upstream clients (rust) | 59 | 13273 |

ours 17542 lines, vendored 29989 lines, 36.9% ours
>>>>>>> engine: the model is handed the prompt and the context it needs

The vendored engine is the upstream Python brain plus its Rust clients. Both have to
be replaced for the engine to be ours, so both are in the denominator. The ratio
only moves when a vendored module is replaced by ours, and the commit that does it
deletes the vendored file in the same change.
