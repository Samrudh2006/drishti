#!/bin/bash -eu
# ClusterFuzzLite build. It runs from $SRC, not from the checkout, so the first
# thing it does is move into the tree: every path below is relative to the
# repository, the same way it is when a person runs the harness by hand.
cd "$SRC/drishti"

pip3 install .
pip3 install atheris

# The harness has to arrive in $OUT executable: that directory is scanned for
# runnable fuzz targets, and a readable-but-not-executable file is invisible to
# the scan ("No fuzz targets found in out dir").
cp fuzz/*.py "$OUT/"
chmod +x "$OUT"/*.py
