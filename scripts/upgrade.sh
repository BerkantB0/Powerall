#!/bin/sh
# Apply the checked-out release to an existing NPM host-IP deployment.
set -eu
powerall_root=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
cd "$powerall_root"
case "${1:-}" in
  --help|-h)
    printf '%s\n' 'Usage: ./scripts/upgrade.sh' \
      'Build and apply local code to an existing NPM host-IP deployment.' \
      'Preserves deployment secrets, volumes and existing replica counts.'
    exit 0 ;;
  '') ;;
  *) printf '%s\n' 'Usage: ./scripts/upgrade.sh' >&2; exit 2 ;;
esac
[ "$#" -le 1 ] || { printf '%s\n' 'Unexpected arguments.' >&2; exit 2; }
compose="$powerall_root/scripts/compose-npm-ip.sh"
POWERALL_VERSION=$(cat VERSION)
export POWERALL_VERSION

"$compose" config --quiet
database_ids=$("$compose" ps -q database)
[ -n "$database_ids" ] || {
  printf '%s\n' 'No running database container found. This script upgrades an installed deployment.' >&2
  exit 1
}
if ! mkdir .upgrade.lock 2>/dev/null; then
  printf '%s\n' 'Upgrade lock exists. Check for a running upgrade before removing .upgrade.lock.' >&2
  exit 1
fi
cleanup() {
  result=$?
  rmdir .upgrade.lock
  if [ "$result" -ne 0 ]; then
    printf '%s\n' 'Upgrade stopped. Check the error above; earlier steps may already have been applied.' >&2
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

replicas() {
  ids=$("$compose" ps --all -q "$1")
  # Container IDs have no whitespace or shell metacharacters.
  set -- $ids
  if [ "$#" -gt 0 ]; then printf '%s\n' "$#"; else printf '1\n'; fi
}
api_count=$(replicas api)
worker_count=$(replicas worker)
frontend_count=$(replicas frontend)
gateway_count=$(replicas gateway)

fail() {
  printf '%s\n' "$1" >&2
  exit 1
}

# Only upgrade the bundled cluster on its original Compose-managed volume.
set -- $database_ids
[ "$#" -eq 1 ] || fail 'Expected exactly one running database.'
volume_name() {
  docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' "$1"
}
project=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}' "$database_ids")
volume=$(volume_name "$database_ids")
[ -n "$project" ] && [ "$volume" = "${project}_postgres_data" ] || fail 'Unexpected PostgreSQL data volume.'
cluster_info() {
  "$compose" exec -T database psql -XAtq -v ON_ERROR_STOP=1 -U postgres -d powerall \
    -c "SELECT current_setting('server_version_num'), system_identifier FROM pg_control_system()"
}
before=$(cluster_info)
current=${before%|*}
cluster=${before#*|}
case "$current" in 17[0-9][0-9][0-9][0-9]) ;; *) fail 'Expected a PostgreSQL 17 cluster.' ;; esac
case "$cluster" in ''|*[!0-9]*) fail 'Could not identify the current cluster.' ;; esac
old_image=$(docker inspect --format '{{.Image}}' "$database_ids")

printf 'Building Powerall %s from local source...\n' "$POWERALL_VERSION"
"$compose" build --pull api frontend database
"$compose" pull gateway
"$compose" run --rm --no-deps --entrypoint caddy gateway validate --config /etc/caddy/Caddyfile --adapter caddyfile
new_image=$(docker image inspect --format '{{.Id}}' powerall-database)
target=$(docker image inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$new_image" |
  sed -n 's/^PG_VERSION=17\.\([0-9][0-9]*\)-.*/\1/p')
case "$target" in ''|*[!0-9]*) fail 'The replacement image must use PostgreSQL 17.' ;; esac
target=$((170000 + target))
[ "$target" -ge "$current" ] || fail 'Refusing to downgrade PostgreSQL.'

if [ "$old_image" != "$new_image" ]; then
  "$compose" run --rm -T --no-deps maintenance python -c '
import os, sys
if os.environ["POWERALL_DATABASE_HOST"] != "database" or os.environ["POWERALL_DATABASE_NAME"] != "powerall":
    sys.exit("Automatic database replacement requires the bundled Powerall database.")
'
  umask 077
  mkdir -p backups
  folder=$(mktemp -d "backups/upgrade-$POWERALL_VERSION-XXXXXXXX")
  printf 'Saving encrypted database and erasure ledger in %s before restarting PostgreSQL.\n' "$folder"
  for command in backup backup-erasures; do
    archive="$folder/$command.enc"
    "$compose" run --rm -T --no-deps maintenance python -m powerall.manage "$command" > "$archive.partial"
    "$compose" run --rm -T --no-deps maintenance python -m powerall.manage verify-backup < "$archive.partial"
    mv "$archive.partial" "$archive"
  done
  [ "$("$compose" ps -q database)" = "$database_ids" ] || fail 'Database changed during upgrade.'
  [ "$(docker image inspect --format '{{.Id}}' powerall-database)" = "$new_image" ] || fail 'Database image changed during upgrade.'
  "$compose" up -d --no-build --no-deps --wait --wait-timeout 180 database
  updated=$("$compose" ps -q database)
  [ "$(volume_name "$updated")" = "$volume" ] && [ "$(cluster_info)" = "$target|$cluster" ] ||
    fail 'PostgreSQL version, volume or cluster identity did not match after restart.'
fi
printf '%s\n' 'Applying compatible database migrations...'
"$compose" run --rm --no-deps migrate
printf '%s\n' 'Updating API, worker, frontend and gateway...'
"$compose" up -d --no-deps --force-recreate --wait --wait-timeout 180 --scale "api=$api_count" api
"$compose" up -d --no-deps --force-recreate --wait --wait-timeout 180 --scale "worker=$worker_count" worker
"$compose" up -d --no-deps --force-recreate --wait --wait-timeout 180 --scale "frontend=$frontend_count" frontend
"$compose" up -d --no-deps --force-recreate --wait --wait-timeout 180 --scale "gateway=$gateway_count" gateway
"$compose" ps
printf 'Powerall %s upgrade complete.\n' "$POWERALL_VERSION"
