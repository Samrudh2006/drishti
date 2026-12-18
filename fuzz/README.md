# Fuzzing the command grammar

`fuzz_parse_line.py` fuzzes `drishti.engine.commands.parse_line` with
[Atheris](https://github.com/google/atheris). That function is the boundary
between words a model wrote and a command the client runs, so it is the place
where arbitrary input has to be survivable, not merely handled.

The harness asserts three properties, not one crash-free run:

1. `parse_line` never raises. Every string is a command, a `Rejected` with a
   reason, or `None` for prose.
2. A command it accepts formats back to text that parses to the same verb, so
   the client cannot be handed a line that means something else when re-read.
3. A `Rejected` always carries a non-empty reason, because that reason is what
   the person whose command was refused is shown.

## Running it

```bash
pip install atheris
python fuzz/fuzz_parse_line.py            # runs until you stop it
python fuzz/fuzz_parse_line.py -runs=100000
```

## Running it in CI

`.github/workflows/fuzz.yml` builds and runs the target with
[ClusterFuzzLite](https://github.com/google/clusterfuzzlite) when the parser,
the harness or the fuzzing configuration changes, and on demand from the
Actions tab. `.clusterfuzzlite/` is the build recipe CI uses.
