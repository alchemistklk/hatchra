FROM redis:7-alpine AS cache
FROM postgres:16 AS db
# Copy the filesystem without inheriting database VOLUME or entrypoint.
FROM scratch
COPY --from=db / /
COPY --from=cache /lib/ld-musl-aarch64.so.1 /opt/redis/
COPY --from=cache /usr/lib/libssl.so.3 /usr/lib/libcrypto.so.3 /opt/redis/
COPY --from=cache /usr/local/bin/redis-cli /usr/local/bin/redis-server /opt/redis/
ENV PATH=/tools:/usr/lib/postgresql/16/bin:/usr/local/bin:/usr/bin:/bin HOME=/tmp LANG=C.UTF-8
RUN set -eu; echo 'hatchra:x:10001:10001::/tmp:/bin/sh' >> /etc/passwd; \
    echo 'hatchra:x:10001:' >> /etc/group; mkdir -m 0755 /work; \
    for bin in redis-server redis-cli; do \
    printf '#!/bin/sh\nexec /opt/redis/ld-musl-aarch64.so.1 --library-path /opt/redis /opt/redis/%s "$@"\n' "$bin" > "/usr/local/bin/$bin"; \
    chmod 755 "/usr/local/bin/$bin"; done
COPY tools /tools/
COPY --chmod=755 with-data /usr/local/bin/with-data
USER 10001:10001
WORKDIR /work
RUN node -v && python3 -V && pnpm -v && go version && postgres --version && redis-server --version
