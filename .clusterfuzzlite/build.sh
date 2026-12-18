#!/bin/bash -eu
# ClusterFuzzLite build. It runs from $SRC, not from the checkout, so the first
# thing it does is move into the tree: every path below is relative to the
# repository, the same way it is when a person runs the harness by hand.
cd "$SRC/drishti"

pip3 install .
pip3 install atheris

# `compile_python_fuzzer` is the base-builder-python helper that turns a
# `fuzz_*.py` into a runnable target in $OUT. Copying the file there by hand is
# not the same thing: the build check scans $OUT for targets and a plain script
# is not one ("No fuzz targets found in out dir").
for fuzzer in fuzz/fuzz_*.py; do
  compile_python_fuzzer "$fuzzer"
done
