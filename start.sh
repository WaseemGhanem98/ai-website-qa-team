#!/bin/sh
set -eu

cd "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
if ! launcher_uv=$(command -v uv); then
    printf '%s\n' 'Startup needs uv and a prepared Python 3.12 environment. See README.md.' >&2
    exit 1
fi

# Inherit only the paths the offline toolchain and sandboxed browser need.
set -- "$launcher_uv" run --offline --no-sync --no-env-file python -m scripts.start_local "$@"
[ -z "${UV_PROJECT_ENVIRONMENT:-}" ] || set -- "UV_PROJECT_ENVIRONMENT=$UV_PROJECT_ENVIRONMENT" "$@"
[ -z "${UV_CACHE_DIR:-}" ] || set -- "UV_CACHE_DIR=$UV_CACHE_DIR" "$@"
[ -z "${XDG_CACHE_HOME:-}" ] || set -- "XDG_CACHE_HOME=$XDG_CACHE_HOME" "$@"
[ -z "${PLAYWRIGHT_BROWSERS_PATH:-}" ] || set -- "PLAYWRIGHT_BROWSERS_PATH=$PLAYWRIGHT_BROWSERS_PATH" "$@"
[ -z "${TMPDIR:-}" ] || set -- "TMPDIR=$TMPDIR" "$@"
exec /usr/bin/env -i "HOME=${HOME:?HOME is required for offline browser startup}" "PATH=$PATH" "LANG=${LANG:-C.UTF-8}" "$@"
