# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
# Container image for the Tico Private AI Console. Build context: this folder.
# The console itself is standard library only; pytest is installed so the test
# suite can run inside the container.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TICO_CONSOLE_DATA_DIR=/app/console/data

WORKDIR /app/console/core

COPY core/ /app/console/core/
COPY .gitignore /app/console/.gitignore

RUN groupadd --gid 10001 console \
    && useradd --uid 10001 --gid console --home-dir /app/console --no-create-home --shell /usr/sbin/nologin console \
    && pip install --no-cache-dir pytest \
    && mkdir -p /app/console/data \
    && chown -R console:console /app/console

USER console

EXPOSE 8788

VOLUME ["/app/console/data"]

# Inside the container the server binds all interfaces; publish the port to the
# host loopback address only (127.0.0.1). The runtime rule is unchanged: the
# console still talks only to runtime.json loopback addresses.
CMD ["python", "-m", "tico_console", "--host", "0.0.0.0", "--port", "8788", "--no-open"]
