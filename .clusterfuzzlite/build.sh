#!/bin/bash -eu
# ClusterFuzzLite build: install the package the parser lives in, then hand the
# harnesses to $OUT where the fuzzing image picks them up.
pip3 install .
pip3 install atheris
cp fuzz/*.py $OUT/
