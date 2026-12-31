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

# Rattle as Anthropic published it, without this project's changes.
FROM tools AS published
COPY . /work
RUN cd /work && git apply -R --whitespace=nowarn upstream/perch.patch && rm -rf upstream evm LICENSE NOTICE CHANGES.md

# AnTT can only build the published compiler: the proofs of the small backend that it uses for this don't know the
# integers of 256 bits that the changes add. So the published compiler builds the changed one.
# Docker keeps the first and longest step when only the changes differ.
FROM tools
COPY --from=published /work /work
WORKDIR /work/rattle
ARG JOBS=4
RUN JOBS=$JOBS ./bootstrap.sh && rm -rf build/stage*
COPY LICENSE NOTICE CHANGES.md upstream/perch.patch /work/
RUN (cd /work && git apply --whitespace=nowarn perch.patch) && ./bootstrap.sh build/rattle && rm -rf build/stage*
# evm/compiler/mir.sh uses the compiler and the libraries' interfaces from here.
RUN bazel build --jobs=$JOBS //:bootstrapped \
    && bazel build --jobs=$JOBS --output_groups=code //library/core //library/std \
    && cd bazel-out/k8-fastbuild/bin && ls rattle library/core/core.rti library/core/core.rtc library/std/std.rti library/std/std.rtc
CMD ["sleep", "infinity"]
