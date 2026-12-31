# SPDX-License-Identifier: Apache-2.0
# Rattle's compiler, built from this repository. The build takes hours. See evm/export/image.sh.
FROM ubuntu:24.04@sha256:008173c23f95b170204355c12626cb5a965d779a7e1283b09e9cffbb1bf33ca3 AS tools
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -qq -y --no-install-recommends \
      ca-certificates curl gcc g++ libc6-dev git unzip python3 \
    && rm -rf /var/lib/apt/lists/*
ARG BAZEL=9.3.1
ARG BAZEL_SHA256=7f775b54bbec487efaf0f49ccda1d2ed02cd34f582edfdd6aeeec76e39ef585c
RUN curl -fsSL -o /usr/local/bin/bazel \
      "https://github.com/bazelbuild/bazel/releases/download/$BAZEL/bazel-$BAZEL-linux-x86_64" \
    && echo "$BAZEL_SHA256  /usr/local/bin/bazel" | sha256sum -c \
    && chmod +x /usr/local/bin/bazel
ENV PATH=/root/.cargo/bin:$PATH
RUN curl -fsS https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain none
COPY antt/rust-toolchain.toml /work/antt/
WORKDIR /work/antt
RUN rustup toolchain install --profile minimal && rustup target add x86_64-unknown-linux-musl

FROM tools
COPY . /work
WORKDIR /work/rattle
ARG JOBS=4
RUN JOBS=$JOBS ./bootstrap.sh
CMD ["sleep", "infinity"]
