# How much of the engine is ours

Counted from the files on disk by `scripts/engine_ratio.py`: Python and Rust
source, blank lines and whole-line comments excluded. Do not edit these numbers
by hand - run the script with `--write`.

| | files | lines |
|---|---|---|
| ours: drishti (python) | 193 | 41549 |
| vendored, imported by the product: upstream brain (python) | 0 | 0 |
| reference, never built or shipped: upstream clients (rust) | 59 | 13273 |

ours 41549 lines; vendored code the product imports 0 lines; reference 13273 lines

Three numbers, kept apart on purpose. `ours` is the product's own code.
`vendored, imported by the product` is upstream code the product still imports: that
is the number that has to reach zero, and it has. `reference` is the upstream Rust
clients, which are not built, not imported and not shipped - they are kept to read,
so counting them as product code would say the product is less ours than it is.
