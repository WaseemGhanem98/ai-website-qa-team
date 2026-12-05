#!/usr/bin/env bash
# Build and use the Linux host for the issue #5 Codex CLI run.
#   scripts/codex_host.sh build          build the image from uv.lock (downloads, see Dockerfile)
#   scripts/codex_host.sh test [ARGS]    run pytest inside it, offline, on a read-only checkout
#   scripts/codex_host.sh shell          open a shell inside it, offline
#   scripts/codex_host.sh live seeded|clean
#                                        one paid run of scripts/codex_run.py (approval needed)
# `live` is the only mode with network access. The key file goes to the run on stdin, so it is
# never a path, argument or environment variable inside the container. The ledger and receipts
# stay in var/codex-live, which git ignores.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
image="qa-codex-host:0.153.0"

# Bubblewrap needs to create namespaces and mount a fresh /proc inside the container. These two
# options relax Docker's own seccomp filter and /proc masking for this container only. The
# resource limits are the aggregate ceiling for everything the run starts.
isolation=(
  --security-opt seccomp=unconfined
  --security-opt systempaths=unconfined
  --init --cpus 4 --memory 4g --pids-limit 2048
  --read-only --tmpfs /tmp:rw,exec,size=1g --tmpfs /home/qa:rw,size=64m
)

case "${1:-}" in
  build)
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    (cd "$root" && uv export --frozen --all-groups --no-emit-project \
      --format requirements-txt) >"$work/requirements.txt"
    cp "$root/docker/codex-host/Dockerfile" "$work/Dockerfile"
    docker build --pull=false -t "$image" "$work"
    ;;
  test)
    shift
    # Importing the API constructs its default store, even when tests inject their own.
    exec docker run --rm --network none "${isolation[@]}" \
      --env QA_DB=/tmp/qa-codex-test/qa.sqlite3 \
      --env QA_ARTIFACTS=/tmp/qa-codex-test/artifacts \
      -v "$root:/work:ro" "$image" \
      python -m pytest -q -p no:cacheprovider --basetemp /tmp/pt "$@"
    ;;
  shell)
    exec docker run --rm -it --network none "${isolation[@]}" -v "$root:/work:ro" "$image" bash
    ;;
  live)
    shift
    case "${1:-}" in seeded | clean) ;; *) echo "usage: $0 live seeded|clean" >&2; exit 2 ;; esac
    key="${QA_OPENAI_KEY_FILE:-$root/var/openai-api-key}"
    out="$root/var/codex-live"
    [ -f "$key" ] || { echo "missing key file" >&2; exit 2; }
    mkdir -p "$out"
    exec docker run --rm -i "${isolation[@]}" -v "$root:/work:ro" -v "$out:/out" "$image" \
      python -m scripts.codex_run "$1" --ledger /out/codex.sqlite3 --out /out <"$key"
    ;;
  *)
    echo "usage: $0 build | test [pytest args] | shell | live seeded|clean" >&2
    exit 2
    ;;
esac
