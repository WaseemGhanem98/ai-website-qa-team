# Linux host for the issue #5 Codex CLI run (Elad's decision, 2026-12-04): Ubuntu 24.04 arm64 in
# Docker on the operator's Mac. Bubblewrap gives each attempt its own namespaces, and `docker run`
# limits set the aggregate CPU, memory and PID ceilings. Base image: its Chromium build matches
# Playwright 1.65.2 in uv.lock. Build with scripts/codex_host.sh, which writes requirements.txt.
FROM mcr.microsoft.com/playwright/python:v1.65.2-noble@sha256:38dd67fc654b56b3cba611e4c8eb71cd33750e1cd29eea2a5dc00b484817a75f

RUN apt-get update \
    && apt-get install -y --no-install-recommends bubblewrap \
    && rm -rf /var/lib/apt/lists/*

# OpenAI's official npm package for Linux arm64, pinned to the version on the operator's Mac and to
# the registry's published sha512 (122 MB download). Only the native binary is kept; it is staged
# read-only into each attempt's sandbox.
ARG CODEX_TGZ=https://registry.npmjs.org/@openai/codex/-/codex-0.153.0-linux-arm64.tgz
ARG CODEX_SHA512=N2zLgmuslhMoC2RFC2aDkcCWk3iapZmBlSiESpjXFF+UMNxIpNxWJ5qQtQrCp5Md7kYbF4/EFy8RqJ8tL8UTeA==
RUN curl -fsSL -o /tmp/codex.tgz "$CODEX_TGZ" \
    && echo "$CODEX_SHA512" | base64 -d | od -An -tx1 | tr -d ' \n' > /tmp/codex.sha512 \
    && echo "$(cat /tmp/codex.sha512)  /tmp/codex.tgz" | sha512sum -c - \
    && mkdir /tmp/codex && tar -xzf /tmp/codex.tgz -C /tmp/codex \
    && install -D -m 0555 \
        "$(find /tmp/codex -path '*aarch64-unknown-linux-musl*' -type f -name codex)" \
        /opt/codex/codex \
    && rm -rf /tmp/codex /tmp/codex.tgz /tmp/codex.sha512 \
    && /opt/codex/codex --version

COPY requirements.txt /tmp/requirements.txt
RUN python3 -m venv --without-pip /opt/qa \
    && pip --python /opt/qa/bin/python install --no-cache-dir --no-deps --require-hashes \
        -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

RUN useradd --create-home qa
USER qa
ENV PATH=/opt/qa/bin:/usr/local/bin:/usr/bin:/bin \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PYTHONDONTWRITEBYTECODE=1 \
    QA_CODEX_BINARY=/opt/codex/codex
WORKDIR /work
