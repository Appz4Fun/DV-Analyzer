# syntax=docker/dockerfile:1.7

ARG BDINFO_REF=dev
ARG BDINFO_COMMIT=""
ARG ZENLIB_REF=master
ARG ZENLIB_COMMIT=""
ARG MEDIAINFOLIB_REF=master
ARG MEDIAINFOLIB_COMMIT=""
ARG MEDIAINFO_REF=master
ARG MEDIAINFO_COMMIT=""
ARG FFMPEG_REF=master
ARG FFMPEG_COMMIT=""
ARG DOVI_TOOL_REF=main
ARG DOVI_TOOL_COMMIT=""

ARG IMAGE_NAME=xbmc4lyfe/dv-analyzer
ARG IMAGE_TAG=nightly
ARG BUILD_DATE=""

# ------------------------------------------------------------------------------
# Stage 1: BDInfo (.NET 10, UniqProject/BDInfo dev branch + headless CLI)
# ------------------------------------------------------------------------------
FROM --platform=$BUILDPLATFORM mcr.microsoft.com/dotnet/sdk:10.0 AS build-bdinfo
ARG TARGETARCH
ARG BDINFO_REF
ARG BDINFO_COMMIT

WORKDIR /src
RUN git clone --depth 1 --branch "${BDINFO_REF}" https://github.com/UniqProject/BDInfo.git vendor/BDInfo \
    && if [ -n "${BDINFO_COMMIT}" ]; then \
         (git -C vendor/BDInfo fetch --depth 1 origin "${BDINFO_COMMIT}" || git -C vendor/BDInfo fetch --unshallow) \
         && git -C vendor/BDInfo checkout "${BDINFO_COMMIT}"; \
       fi \
    && git -C vendor/BDInfo rev-parse HEAD > /tmp/bdinfo.commit

COPY bdinfo-cli/ bdinfo-cli/
RUN set -eu; \
    case "${TARGETARCH}" in \
      amd64) RID="linux-x64" ;; \
      arm64) RID="linux-arm64" ;; \
      *) echo "Unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    dotnet publish bdinfo-cli/BDInfoCli.csproj \
      -c Release \
      -r "${RID}" \
      --self-contained true \
      -p:PublishSingleFile=false \
      -p:PublishReadyToRun=false \
      -o /out/bdinfo \
    && mkdir -p /out/meta \
    && cp /tmp/bdinfo.commit /out/meta/bdinfo.commit

# ------------------------------------------------------------------------------
# Stage 2: dovi_tool (quietvoid/dovi_tool main)
# ------------------------------------------------------------------------------
FROM --platform=$BUILDPLATFORM rust:1-trixie AS build-dovi
ARG BUILDARCH
ARG TARGETARCH
ARG DOVI_TOOL_REF
ARG DOVI_TOOL_COMMIT

ENV CARGO_NET_RETRY=5 \
    CARGO_HTTP_MULTIPLEXING=false

RUN set -eu; \
    if [ "${BUILDARCH}" != "${TARGETARCH}" ]; then \
      apt-get update && apt-get install -y --no-install-recommends \
        $([ "${TARGETARCH}" = "arm64" ] && echo "gcc-aarch64-linux-gnu libc6-dev-arm64-cross" || echo "gcc-x86-64-linux-gnu libc6-dev-amd64-cross") \
      && rm -rf /var/lib/apt/lists/*; \
      RUST_TRIPLE="$([ "${TARGETARCH}" = "arm64" ] && echo "aarch64-unknown-linux-gnu" || echo "x86_64-unknown-linux-gnu")"; \
      rustup target add "${RUST_TRIPLE}"; \
    fi

WORKDIR /src
RUN git clone --depth 1 --branch "${DOVI_TOOL_REF}" https://github.com/quietvoid/dovi_tool.git dovi_tool \
    && if [ -n "${DOVI_TOOL_COMMIT}" ]; then \
         (git -C dovi_tool fetch --depth 1 origin "${DOVI_TOOL_COMMIT}" || git -C dovi_tool fetch --unshallow) \
         && git -C dovi_tool checkout "${DOVI_TOOL_COMMIT}"; \
       fi \
    && git -C dovi_tool rev-parse HEAD > /tmp/dovi_tool.commit

WORKDIR /src/dovi_tool
RUN --mount=type=cache,id=cargo-reg-${TARGETARCH},target=/usr/local/cargo/registry \
    --mount=type=cache,id=cargo-git-${TARGETARCH},target=/usr/local/cargo/git \
    set -eu; \
    case "${TARGETARCH}" in \
      amd64) RUST_TRIPLE="x86_64-unknown-linux-gnu"; LINKER="x86_64-linux-gnu-gcc" ;; \
      arm64) RUST_TRIPLE="aarch64-unknown-linux-gnu"; LINKER="aarch64-linux-gnu-gcc" ;; \
      *) echo "Unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    mkdir -p /out/bin /out/meta; \
    if [ "${BUILDARCH}" = "${TARGETARCH}" ]; then \
      for attempt in 1 2 3; do cargo build --release --locked --no-default-features --features internal-font && break || sleep 5; done; \
      install -m 0755 "target/release/dovi_tool" /out/bin/dovi_tool; \
    else \
      LINKER_VAR="CARGO_TARGET_$(echo "${RUST_TRIPLE}" | tr 'a-z-' 'A-Z_')_LINKER"; \
      export "${LINKER_VAR}=${LINKER}"; \
      for attempt in 1 2 3; do cargo build --release --locked --target "${RUST_TRIPLE}" --no-default-features --features internal-font && break || sleep 5; done; \
      install -m 0755 "target/${RUST_TRIPLE}/release/dovi_tool" /out/bin/dovi_tool; \
    fi; \
    cp /tmp/dovi_tool.commit /out/meta/dovi_tool.commit

# ------------------------------------------------------------------------------
# Stage 3: MediaInfo + MediaInfoLib + ZenLib (MediaArea master branches)
# ------------------------------------------------------------------------------
FROM --platform=$BUILDPLATFORM debian:trixie-slim AS build-mediainfo
ARG BUILDARCH
ARG TARGETARCH
ARG ZENLIB_REF
ARG ZENLIB_COMMIT
ARG MEDIAINFOLIB_REF
ARG MEDIAINFOLIB_COMMIT
ARG MEDIAINFO_REF
ARG MEDIAINFO_COMMIT

ENV DEBIAN_FRONTEND=noninteractive
RUN set -eu; \
    apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates git build-essential autoconf automake libtool pkg-config cmake \
      zlib1g-dev libcurl4-openssl-dev libbrotli-dev libmms-dev \
    && if [ "${BUILDARCH}" != "${TARGETARCH}" ]; then \
         dpkg --add-architecture "${TARGETARCH}" \
         && apt-get update && apt-get install -y --no-install-recommends \
           "crossbuild-essential-${TARGETARCH}" \
           "zlib1g-dev:${TARGETARCH}" \
           "libcurl4-openssl-dev:${TARGETARCH}" \
           "libbrotli-dev:${TARGETARCH}" \
           "libmms-dev:${TARGETARCH}"; \
       fi \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN set -eu; \
    git clone --depth 1 --branch "${ZENLIB_REF}" https://github.com/MediaArea/ZenLib.git ZenLib; \
    if [ -n "${ZENLIB_COMMIT}" ]; then (git -C ZenLib fetch --depth 1 origin "${ZENLIB_COMMIT}" || git -C ZenLib fetch --unshallow) && git -C ZenLib checkout "${ZENLIB_COMMIT}"; fi; \
    git -C ZenLib rev-parse HEAD > /tmp/zenlib.commit; \
    git clone --depth 1 --branch "${MEDIAINFOLIB_REF}" https://github.com/MediaArea/MediaInfoLib.git MediaInfoLib; \
    if [ -n "${MEDIAINFOLIB_COMMIT}" ]; then (git -C MediaInfoLib fetch --depth 1 origin "${MEDIAINFOLIB_COMMIT}" || git -C MediaInfoLib fetch --unshallow) && git -C MediaInfoLib checkout "${MEDIAINFOLIB_COMMIT}"; fi; \
    git -C MediaInfoLib rev-parse HEAD > /tmp/mediainfolib.commit; \
    git clone --depth 1 --branch "${MEDIAINFO_REF}" https://github.com/MediaArea/MediaInfo.git MediaInfo; \
    if [ -n "${MEDIAINFO_COMMIT}" ]; then (git -C MediaInfo fetch --depth 1 origin "${MEDIAINFO_COMMIT}" || git -C MediaInfo fetch --unshallow) && git -C MediaInfo checkout "${MEDIAINFO_COMMIT}"; fi; \
    git -C MediaInfo rev-parse HEAD > /tmp/mediainfo.commit

RUN set -eu; \
    case "${TARGETARCH}" in \
      amd64) GNU_TRIPLE="x86_64-linux-gnu" ;; \
      arm64) GNU_TRIPLE="aarch64-linux-gnu" ;; \
      *) echo "Unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    HOST_FLAGS=""; \
    if [ "${BUILDARCH}" != "${TARGETARCH}" ]; then \
      HOST_FLAGS="--host=${GNU_TRIPLE}"; \
      export PKG_CONFIG_LIBDIR="/usr/lib/${GNU_TRIPLE}/pkgconfig:/usr/share/pkgconfig"; \
    fi; \
    JOBS="$(nproc)"; \
    cd /src/ZenLib/Project/GNU/Library && autoreconf -fi \
    && ./configure ${HOST_FLAGS} --enable-static --disable-shared --enable-unicode \
    && make -j"${JOBS}"; \
    cd /src/MediaInfoLib/Project/GNU/Library && autoreconf -fi \
    && ./configure ${HOST_FLAGS} --enable-static --disable-shared --with-libcurl --with-libmms \
    && make -j"${JOBS}"; \
    cd /src/MediaInfo/Project/GNU/CLI && autoreconf -fi \
    && ./configure ${HOST_FLAGS} --enable-staticlibs --prefix=/out/mediainfo \
    && make -j"${JOBS}" && make install; \
    mkdir -p /out/meta; \
    cp /tmp/zenlib.commit /tmp/mediainfolib.commit /tmp/mediainfo.commit /out/meta/; \
    cat /src/ZenLib/Project/version.txt > /out/meta/zenlib.version || true

# ------------------------------------------------------------------------------
# Stage 4: FFmpeg + ffprobe (FFmpeg/FFmpeg master)
# ------------------------------------------------------------------------------
FROM --platform=$BUILDPLATFORM debian:trixie-slim AS build-ffmpeg
ARG BUILDARCH
ARG TARGETARCH
ARG FFMPEG_REF
ARG FFMPEG_COMMIT

ENV DEBIAN_FRONTEND=noninteractive
RUN set -eu; \
    apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates git build-essential pkg-config nasm yasm \
      zlib1g-dev libbluray-dev libgnutls28-dev \
    && if [ "${BUILDARCH}" != "${TARGETARCH}" ]; then \
         dpkg --add-architecture "${TARGETARCH}" \
         && apt-get update && apt-get install -y --no-install-recommends \
           "crossbuild-essential-${TARGETARCH}" \
           "zlib1g-dev:${TARGETARCH}" \
           "libbluray-dev:${TARGETARCH}" \
           "libgnutls28-dev:${TARGETARCH}"; \
       fi \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN git clone --depth 1 --branch "${FFMPEG_REF}" https://github.com/FFmpeg/FFmpeg.git ffmpeg \
    && if [ -n "${FFMPEG_COMMIT}" ]; then \
         (git -C ffmpeg fetch --depth 1 origin "${FFMPEG_COMMIT}" || git -C ffmpeg fetch --unshallow) \
         && git -C ffmpeg checkout "${FFMPEG_COMMIT}"; \
       fi \
    && git -C ffmpeg rev-parse HEAD > /tmp/ffmpeg.commit

WORKDIR /src/ffmpeg
RUN set -eu; \
    case "${TARGETARCH}" in \
      amd64) FF_ARCH="x86_64"; GNU_TRIPLE="x86_64-linux-gnu" ;; \
      arm64) FF_ARCH="aarch64"; GNU_TRIPLE="aarch64-linux-gnu" ;; \
      *) echo "Unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    CROSS_FLAGS=""; \
    if [ "${BUILDARCH}" != "${TARGETARCH}" ]; then \
      CROSS_FLAGS="--arch=${FF_ARCH} --target-os=linux --enable-cross-compile --cross-prefix=${GNU_TRIPLE}- --pkg-config=pkg-config"; \
      export PKG_CONFIG_LIBDIR="/usr/lib/${GNU_TRIPLE}/pkgconfig:/usr/share/pkgconfig"; \
    fi; \
    ./configure \
      --prefix=/out/ffmpeg \
      ${CROSS_FLAGS} \
      --disable-doc \
      --disable-htmlpages \
      --disable-manpages \
      --disable-podpages \
      --disable-txtpages \
      --disable-debug \
      --disable-ffplay \
      --enable-gpl \
      --enable-version3 \
      --enable-gnutls \
      --enable-libbluray \
    && make -j"$(nproc)" \
    && make install \
    && mkdir -p /out/meta \
    && cp /tmp/ffmpeg.commit /out/meta/ffmpeg.commit

# ------------------------------------------------------------------------------
# Final Stage: Minimal multi-arch runtime image
# ------------------------------------------------------------------------------
FROM debian:trixie-slim

ARG BDINFO_REF
ARG ZENLIB_REF
ARG MEDIAINFOLIB_REF
ARG MEDIAINFO_REF
ARG FFMPEG_REF
ARG DOVI_TOOL_REF
ARG IMAGE_NAME
ARG IMAGE_TAG
ARG BUILD_DATE

ENV DEBIAN_FRONTEND=noninteractive \
    DOTNET_EnableWriteXorExecute=0

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
      jq \
      libbluray2 \
      libbrotli1 \
      libcurl4t64 \
      libgnutls30t64 \
      libicu76 \
      libmms0 \
      libstdc++6 \
      libudfread0 \
      python3 \
      zlib1g \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build-bdinfo /out/bdinfo /opt/bdinfo
RUN ln -sf /opt/bdinfo/bdinfo-cli /usr/local/bin/bdinfo-cli

COPY --from=build-dovi /out/bin/dovi_tool /usr/local/bin/dovi_tool
COPY --from=build-mediainfo /out/mediainfo/bin/mediainfo /usr/local/bin/mediainfo
COPY --from=build-ffmpeg /out/ffmpeg/bin/ffmpeg /usr/local/bin/ffmpeg
COPY --from=build-ffmpeg /out/ffmpeg/bin/ffprobe /usr/local/bin/ffprobe

COPY --from=build-bdinfo /out/meta /tmp/meta-bdinfo
COPY --from=build-dovi /out/meta /tmp/meta-dovi
COPY --from=build-mediainfo /out/meta /tmp/meta-mediainfo
COPY --from=build-ffmpeg /out/meta /tmp/meta-ffmpeg

COPY scripts/dv_analyze.py /usr/local/bin/dv-analyze
COPY scripts/generate_manifest.py /tmp/generate_manifest.py
RUN chmod +x /usr/local/bin/dv-analyze

RUN set -eu; \
    export BDINFO_REF="${BDINFO_REF}" \
           ZENLIB_REF="${ZENLIB_REF}" \
           MEDIAINFOLIB_REF="${MEDIAINFOLIB_REF}" \
           MEDIAINFO_REF="${MEDIAINFO_REF}" \
           FFMPEG_REF="${FFMPEG_REF}" \
           DOVI_TOOL_REF="${DOVI_TOOL_REF}" \
           IMAGE_NAME="${IMAGE_NAME}" \
           IMAGE_TAG="${IMAGE_TAG}" \
           BUILD_DATE="${BUILD_DATE}" \
           BDINFO_COMMIT="$(cat /tmp/meta-bdinfo/bdinfo.commit)" \
           DOVI_TOOL_COMMIT="$(cat /tmp/meta-dovi/dovi_tool.commit)" \
           ZENLIB_COMMIT="$(cat /tmp/meta-mediainfo/zenlib.commit)" \
           ZENLIB_VERSION="$(tr -d ' \r\n' < /tmp/meta-mediainfo/zenlib.version || true)" \
           MEDIAINFOLIB_COMMIT="$(cat /tmp/meta-mediainfo/mediainfolib.commit)" \
           MEDIAINFO_COMMIT="$(cat /tmp/meta-mediainfo/mediainfo.commit)" \
           FFMPEG_COMMIT="$(cat /tmp/meta-ffmpeg/ffmpeg.commit)"; \
    python3 /tmp/generate_manifest.py; \
    rm -rf /tmp/meta-* /tmp/generate_manifest.py; \
    dv-analyze selftest

LABEL org.opencontainers.image.source="https://github.com/Appz4Fun/DV-Analyzer" \
      org.opencontainers.image.title="DV-Analyzer" \
      org.opencontainers.image.description="Multi-arch analyzer combining bleeding-edge BDInfo, MediaInfo, FFmpeg/ffprobe, and dovi_tool" \
      org.opencontainers.image.created="${BUILD_DATE}"

ENTRYPOINT ["/usr/local/bin/dv-analyze"]
CMD ["--help"]
