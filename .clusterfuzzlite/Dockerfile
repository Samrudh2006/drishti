FROM gcr.io/oss-fuzz-base/base-builder-python

# The tree is copied in from the build context, not cloned: a clone would fetch
# the default branch, so a run on any other branch would build a tree that does
# not contain the harness it is meant to build.
COPY . $SRC/drishti

WORKDIR $SRC/drishti

COPY .clusterfuzzlite/build.sh $SRC/
