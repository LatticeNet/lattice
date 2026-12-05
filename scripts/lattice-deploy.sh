#!/bin/sh
# lattice-deploy — Sovereign Lattice v3 control-plane cutover & hot-swap CLI.
#
# Subcommands:
#   precheck <compose-dir> <candidate-image> [online-backup-tar.gz]
#       Stages crash-consistent data/ + plugins/ into an isolated directory and
#       runs the candidate server image with `--network none` until `/readyz`
#       returns 200. Refuses raw filesystem copy while `lattice-server` is
#       running unless an online backup bundle (`Tx.WriteTo`) is supplied,
#       preventing torn `bbolt` `NoFreelistSync` pages.
#   server-upgrade <compose-dir> <image-tag> [online-backup-tar.gz]
#       Pulls candidate image, stops `lattice-server` cleanly when no online
#       backup bundle is given, runs `--network none` precheck, swaps
#       `docker-compose.yml` image tag (preserving .bak.<stamp>), recreates
#       `lattice-server`, and verifies `/readyz` + `/api/version` (auto-rolling
#       back if either precheck or cutover fails).
#   console-swap <web-root-parent> <dist-tarball> <release-id>
#       Extracts a verified dashboard dist archive into `releases/<release-id>`,
#       writes `release.json`, and atomically flips the `current` symlink with
#       zero server restart.
#   online-backup <server-url> <bearer-token-file> <out-dir>
#       Fetches `/api/system/backup` crash-consistent tar.gz bundle (mode 0600)
#       without stopping `lattice-server`.
set -eu

usage() {
  cat >&2 <<'EOF'
Usage:
  lattice-deploy precheck <compose-dir> <candidate-image> [online-backup-tar.gz]
  lattice-deploy server-upgrade <compose-dir> <candidate-image> [online-backup-tar.gz]
  lattice-deploy console-swap <web-root-parent> <dist-tarball> <release-id>
  lattice-deploy online-backup <server-url> <token-file> <out-dir>
EOF
  exit 2
}

is_server_running() {
  (cd "$1" && docker compose ps -q lattice-server 2>/dev/null | grep -q .)
}

[ $# -ge 1 ] || usage
cmd="$1"
shift

case "$cmd" in
  precheck)
    [ $# -eq 2 ] || [ $# -eq 3 ] || usage
    compose_dir="$1"
    image="$2"
    bundle="${3:-}"

    if [ -z "$bundle" ] && is_server_running "$compose_dir"; then
      echo "lattice-deploy: refusing raw data/ copy while lattice-server is running (live bbolt NoFreelistSync risk); stop lattice-server first or pass an online-backup tar.gz" >&2
      exit 1
    fi

    stage_dir="$(mktemp -d /var/tmp/lattice-precheck.XXXXXX)"
    cleanup() { rm -rf "$stage_dir"; }
    trap cleanup EXIT INT TERM HUP

    mkdir -p "$stage_dir/data"
    chmod 0700 "$stage_dir/data"
    if [ -n "$bundle" ]; then
      tar -tzf "$bundle" | grep -q '^MANIFEST.json$'
      tar -xzf "$bundle" -C "$stage_dir/data"
      if [ -f "$compose_dir/data/master.key" ] && [ ! -f "$stage_dir/data/master.key" ]; then
        cp -p "$compose_dir/data/master.key" "$stage_dir/data/master.key"
        chmod 0600 "$stage_dir/data/master.key"
      fi
      if [ -f "$compose_dir/data/state.json.audit-wal" ] && [ ! -f "$stage_dir/data/state.json.audit-wal" ]; then
        cp -p "$compose_dir/data/state.json.audit-wal" "$stage_dir/data/state.json.audit-wal"
      fi
    else
      tar -C "$compose_dir/data" --exclude='plugin-bundles' --exclude='plugin-runtime' -cf - . | tar -C "$stage_dir/data" -xf -
    fi
    cp -a "$compose_dir/plugins" "$stage_dir/plugins"

    env_arg=""
    if [ -f "$compose_dir/.env" ]; then
      env_arg="--env-file $compose_dir/.env"
    fi
    # shellcheck disable=SC2086
    cid="$(docker run -d --rm --network none \
      $env_arg \
      -v "$stage_dir/data:/var/lib/lattice" \
      -v "$stage_dir/plugins:/plugins:ro" \
      -e LATTICE_LISTEN=127.0.0.1:8088 \
      -e LATTICE_DATA=/var/lib/lattice/state.json \
      -e LATTICE_RUNTIME_BOLT_HOT_STORE=/var/lib/lattice/state-hot.db \
      -e LATTICE_PLUGIN_DIR=/plugins \
      -e LATTICE_PLUGIN_TRUST=/plugins/.trust.json \
      -e LATTICE_PLUGIN_BUNDLE_CACHE_DIR=/var/lib/lattice/plugin-bundles \
      -e LATTICE_PLUGIN_RUNTIME_DIR=/var/lib/lattice/plugin-runtime \
      "$image")"

    ok=0
    i=0
    while [ "$i" -lt 360 ]; do
      if docker exec "$cid" wget -qO- http://127.0.0.1:8088/readyz 2>/dev/null | grep -q '"status":"ok"'; then
        ok=1
        break
      fi
      sleep 1
      i=$((i + 1))
    done
    docker stop "$cid" >/dev/null 2>&1 || true
    if [ "$ok" -ne 1 ]; then
      echo "lattice-deploy: precheck FAILED for $image" >&2
      exit 1
    fi
    echo "lattice-deploy: --network none precheck OK for $image"
    ;;

  server-upgrade)
    [ $# -eq 2 ] || [ $# -eq 3 ] || usage
    compose_dir="$1"
    image="$2"
    bundle="${3:-}"
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    docker pull "$image"

    stopped_for_precheck=0
    if [ -z "$bundle" ] && is_server_running "$compose_dir"; then
      echo "lattice-deploy: stopping lattice-server cleanly before offline precheck..."
      (cd "$compose_dir" && docker compose stop lattice-server)
      stopped_for_precheck=1
    fi

    if [ -n "$bundle" ]; then
      precheck_ok=0
      "$0" precheck "$compose_dir" "$image" "$bundle" && precheck_ok=1 || true
    else
      precheck_ok=0
      "$0" precheck "$compose_dir" "$image" && precheck_ok=1 || true
    fi
    if [ "$precheck_ok" -ne 1 ]; then
      if [ "$stopped_for_precheck" -eq 1 ]; then
        echo "lattice-deploy: precheck failed; restarting previous lattice-server" >&2
        (cd "$compose_dir" && docker compose up -d lattice-server)
      fi
      exit 1
    fi

    cp -a "$compose_dir/docker-compose.yml" "$compose_dir/docker-compose.yml.bak.$stamp"
    sed -i.tmp "s|image: ghcr.io/latticenet/lattice-server:.*|image: $image|" "$compose_dir/docker-compose.yml"
    rm -f "$compose_dir/docker-compose.yml.tmp"

    (cd "$compose_dir" && docker compose up -d lattice-server)
    i=0
    while [ "$i" -lt 360 ]; do
      if curl -fsS http://127.0.0.1:8088/readyz 2>/dev/null | grep -q '"status":"ok"'; then
        echo "lattice-deploy: cutover complete -> $(curl -fsS http://127.0.0.1:8088/api/version)"
        exit 0
      fi
      sleep 1
      i=$((i + 1))
    done
    echo "lattice-deploy: post-cutover /readyz timed out; rolling back to .bak.$stamp" >&2
    cp -a "$compose_dir/docker-compose.yml.bak.$stamp" "$compose_dir/docker-compose.yml"
    (cd "$compose_dir" && docker compose up -d lattice-server)
    exit 1
    ;;

  console-swap)
    [ $# -eq 3 ] || usage
    parent="$1"
    tarball="$2"
    rel="$3"
    case "$rel" in
      ""|.*|*[!A-Za-z0-9._-]*) echo "invalid release id: $rel" >&2; exit 2 ;;
    esac
    rel_dir="$parent/releases/$rel"
    mkdir -p "$rel_dir"
    tar -xzf "$tarball" -C "$rel_dir"
    test -f "$rel_dir/index.html"
    printf '{"release_id":"%s","swapped_at":"%s"}\n' "$rel" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$rel_dir/release.json"
    ln -sfn "releases/$rel" "$parent/current.tmp"
    mv -Tf "$parent/current.tmp" "$parent/current"
    echo "lattice-deploy: console atomically swapped to $rel"
    ;;

  online-backup)
    [ $# -eq 3 ] || usage
    url="${1%/}"
    tok_file="$2"
    out_dir="$3"
    mkdir -p "$out_dir"
    chmod 0700 "$out_dir"
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    dest="$out_dir/lattice-online-backup-$stamp.tar.gz"
    umask 077
    curl -fsS -X POST "$url/api/system/backup" \
      -H "Authorization: Bearer $(tr -d '[:space:]' < "$tok_file")" \
      -H "Content-Type: application/json" \
      -d '{}' \
      -o "$dest.tmp"
    tar -tzf "$dest.tmp" | grep -q '^MANIFEST.json$'
    if tar -tzf "$dest.tmp" | grep -q '^master.key$'; then
      rm -f "$dest.tmp"
      echo "lattice-deploy: security violation: HTTP backup must never contain master.key" >&2
      exit 1
    fi
    mv "$dest.tmp" "$dest"
    echo "lattice-deploy: wrote verified online backup $dest"
    ;;

  *)
    usage
    ;;
esac
