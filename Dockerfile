# Pin OCI indexes so each build stage resolves its native Linux binary.
# See docs/base-images/production-pins.md and tests/test_base_image_pins.py.
ARG BUN_VERSION=1.4.5
ARG BUN_DIGEST=sha256:3aa040e5445efa09d75bb428a64ba50db13e2b3ac9b6b0c7f145615f62b2ee18
ARG BUN_IMAGE=oven/bun:${BUN_VERSION}
ARG CADDY_VERSION=2.11.9
ARG CADDY_DIGEST=sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
ARG CADDY_IMAGE=caddy:${CADDY_VERSION}-alpine
ARG DEBIAN_IMAGE=debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
ARG S6_OVERLAY_VERSION=3.2.1.0

#checkov:skip=CKV_DOCKER_7:base images are digest-pinned, not 'latest'
# Build the shared diagnostic CLI from reviewed immutable Fleet source.
FROM rust:1.97-bookworm@sha256:606f3248aa86ce49e0b98d9e0bbffde042adeb18982320f97bcc218615de1c99 AS aio-diagnostics
RUN mkdir -p /build && curl -fsSL --retry 3 -o /build/aio.rs https://raw.githubusercontent.com/wgross19/aio-fleet/16dedf7136b0679a5a3ab92052711e7d6119cb81/infra/runtime/aio.rs \
    && printf '%s  %s\n' '5c434350743d229d35ce5cb5e92088e82c26af661d520091e26cf7b75dde93cc' '/build/aio.rs' >/build/checksum \
    && sha256sum -c /build/checksum
RUN mkdir -p /build && curl -fsSL --retry 3 -o /build/backup.py https://raw.githubusercontent.com/wgross19/aio-fleet/ac0b37cd2a56e56858e422734503bcfbad1cc027/infra/runtime/backup.py \
    && printf '%s  %s\n' 'de0a7bbb4234d651d9d1aedbc7598605ca267572776ac2a5886dc43d32f215f4' '/build/backup.py' >/build/checksum \
    && sha256sum -c /build/checksum
RUN AIO_PROFILE=gbrain-aio rustc --edition=2021 -Dwarnings -O -Cstrip=symbols /build/aio.rs -o /build/aio

FROM ${BUN_IMAGE}@${BUN_DIGEST} AS bun
#checkov:skip=CKV_DOCKER_7:base images are digest-pinned, not 'latest'
FROM ${CADDY_IMAGE}@${CADDY_DIGEST} AS caddy

#checkov:skip=CKV_DOCKER_8:s6 is PID 1 and must start as root; it drops privileges to gbrain (99:100) for runtime services
FROM ${DEBIAN_IMAGE}

ARG GBRAIN_GIT_SHA=fbad92a1cdef8ee36ef45c6d168bfc9d08d18ab5
ARG GBRAIN_REPO=https://github.com/garrytan/gbrain.git
ARG S6_OVERLAY_VERSION=3.2.1.0
ARG POSTGRES_MAJOR=17
# Upstream GBrain release version. The fleet reads this ARG (via
# version_key: UPSTREAM_VERSION) to compute the release tag. The build stays
# pinned to GBRAIN_GIT_SHA; this is the discoverable release label only.
ARG UPSTREAM_VERSION=v0.60.784.0

LABEL org.opencontainers.image.title="gbrain-aio" \
      org.opencontainers.image.source="${GBRAIN_REPO}" \
      org.opencontainers.image.revision="${GBRAIN_GIT_SHA}" \
      com.gbrain-service.component="gbrain-aio"

ENV DEBIAN_FRONTEND=noninteractive \
    GBRAIN_HOME=/var/lib/gbrain \
    PATH="/usr/lib/postgresql/17/bin:/usr/local/bin:${PATH}" \
    S6_BEHAVIOUR_IF_STAGE2_FAILS=2 \
    S6_CMD_WAIT_FOR_SERVICES_MAXTIME=300000 \
    S6_SERVICES_GRACETIME=60000 \
    S6_KEEP_ENV=1

USER root
RUN apt-get update \
  && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    git \
    gnupg \
    openssl \
    xz-utils \
    python3 \
    gosu \
  && install -d -m 0755 /etc/apt/keyrings \
  && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /etc/apt/keyrings/postgresql.gpg \
  && echo "deb [signed-by=/etc/apt/keyrings/postgresql.gpg] http://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
  && apt-get update \
  && apt-get install -y --no-install-recommends \
    postgresql-${POSTGRES_MAJOR} \
    postgresql-${POSTGRES_MAJOR}-pgvector \
    postgresql-client-${POSTGRES_MAJOR} \
  && S6_ARCH="$(dpkg --print-architecture)" \
  && case "${S6_ARCH}" in amd64) S6_UNAME=x86_64; S6_HASH=8bcbc2cada58426f976b159dcc4e06cbb1454d5f39252b3bb0c778ccf71c9435 ;; arm64) S6_UNAME=aarch64; S6_HASH=c8fd6b1f0380d399422fc986a1e6799f6a287e2cfa24813ad0b6a4fb4fa755cc ;; *) echo >&2 "unsupported architecture: ${S6_ARCH}"; exit 1 ;; esac \
  && curl -fsSL "https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-noarch.tar.xz" -o /tmp/s6-noarch.tar.xz \
  && curl -fsSL "https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-${S6_UNAME}.tar.xz" -o /tmp/s6-arch.tar.xz \
  && echo "42e038a9a00fc0fef70bf0bc42f625a9c14f8ecdfe77d4ad93281edf717e10c5  /tmp/s6-noarch.tar.xz" | sha256sum -c - \
  && echo "${S6_HASH}  /tmp/s6-arch.tar.xz" | sha256sum -c - \
  && tar -C / -Jxpf /tmp/s6-noarch.tar.xz \
  && tar -C / -Jxpf /tmp/s6-arch.tar.xz \
  && rm -f /tmp/s6-noarch.tar.xz /tmp/s6-arch.tar.xz \
  && useradd --system --uid 99 --gid users --home-dir /var/lib/gbrain --create-home gbrain \
  && mkdir -p /opt/gbrain /var/lib/gbrain /data/postgres /run/postgresql /config/caddy/certs /data/aio \
  && chown -R gbrain:users /opt/gbrain /var/lib/gbrain \
  && chown -R postgres:postgres /data/postgres /run/postgresql \
  && rm -rf /var/lib/apt/lists/*

COPY --from=bun /usr/local/bin/bun /usr/local/bin/bun
COPY --from=caddy /usr/bin/caddy /usr/bin/caddy

WORKDIR /opt/gbrain
RUN git clone --filter=blob:none "${GBRAIN_REPO}" /tmp/gbrain-src \
  && git -C /tmp/gbrain-src checkout --detach "${GBRAIN_GIT_SHA}" \
  && test "$(git -C /tmp/gbrain-src rev-parse HEAD)" = "${GBRAIN_GIT_SHA}" \
  && test -f /tmp/gbrain-src/admin/dist/index.html \
  && cp -a /tmp/gbrain-src/. /opt/gbrain/ \
  && rm -rf /tmp/gbrain-src \
  && bun install --frozen-lockfile \
  && chown -R gbrain:users /opt/gbrain

COPY --from=aio-diagnostics /build/aio /usr/local/bin/aio
COPY --from=aio-diagnostics /build/backup.py /usr/local/lib/aio-backup.py
# Copy only application directories. A private checkout can have mode
# 0700 on its parents and 0600 on modules imported by the service account.
COPY rootfs/etc/cont-init.d/ /etc/cont-init.d/
COPY rootfs/etc/services.d/ /etc/services.d/
COPY rootfs/etc/caddy/ /etc/caddy/
COPY rootfs/usr/local/bin/ /usr/local/bin/
COPY rootfs/usr/local/lib/ /usr/local/lib/
RUN chmod 755 /etc/cont-init.d /etc/cont-init.d/* /etc/services.d /etc/services.d/* \
    /etc/services.d/*/run /etc/services.d/gbrain-http/finish /etc/caddy \
    /usr/local/bin/gbrain* /usr/local/lib/gbrain-aio-lib.sh \
  && chmod 644 /usr/local/lib/gbrain_*.py /etc/caddy/Caddyfile.template \
    /etc/services.d/postgres/down-signal

EXPOSE 3132
VOLUME ["/data/aio", "/var/lib/gbrain", "/data/postgres", "/config/caddy"]
HEALTHCHECK --interval=15s --timeout=5s --start-period=120s --retries=10 \
  CMD ["/usr/local/bin/gbrain-health"]

ENTRYPOINT ["/init"]
