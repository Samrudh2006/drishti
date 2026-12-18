FROM gcr.io/oss-fuzz-base/base-builder-python

RUN git clone --depth 1 https://github.com/Samrudh2006/drishti.git $SRC/drishti

WORKDIR $SRC/drishti

COPY .clusterfuzzlite/build.sh $SRC/
