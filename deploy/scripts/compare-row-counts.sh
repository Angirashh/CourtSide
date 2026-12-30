#!/usr/bin/env bash
# Prints row counts for the same tables against a source database and the real running
# Lightsail `postgres` compose service, side by side -- docs/deployment_aws.md WI-9's cutover
# step 3 ("compare row counts against Supabase for every table"), but usable any time two
# databases should agree. Exits non-zero on any mismatch, so it's a real gate a runbook can
# act on, not just a printout to eyeball.
#
# Run from /opt/courtside/deploy on the Lightsail host, with deploy/.env already in place.
# Takes only a SOURCE url, not a second TARGET one: the real `postgres` service publishes no
# port to the host or beyond (see docker-compose.prod.yml), so there's no plain connection
# string for it to begin with -- it's only ever reached via `docker compose exec`, the same way
# restore.sh/restore-test.sh already do. No psql/pg_dump install assumed on the host itself for
# the source side either: it runs through a disposable postgres:16-alpine container, the same
# convention restore-test.sh already established for one-off operations.
#   ./scripts/compare-row-counts.sh "$SOURCE_URL" [table ...]
# With no tables given, checks the same five restore-test.sh already checks.
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "usage: compare-row-counts.sh <source-url> [table ...]" >&2
  exit 1
fi

SOURCE_URL="$1"
shift
TABLES=("$@")
if [ "${#TABLES[@]}" -eq 0 ]; then
  TABLES=(tournaments players entries live_matches matches_v2)
fi

cd "$(dirname "$0")/.."   # deploy/
# shellcheck disable=SC1091
set -a; source .env; set +a

count_source() {
  docker run --rm postgres:16-alpine psql "$SOURCE_URL" -tAc "SELECT count(*) FROM $1"
}

count_target() {
  docker compose -f docker-compose.prod.yml exec -T postgres \
    psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM $1"
}

mismatch=0
printf '%-15s %10s %10s\n' "table" "source" "target"
for table in "${TABLES[@]}"; do
  source_count="$(count_source "$table")"
  target_count="$(count_target "$table")"
  flag=""
  if [ "$source_count" != "$target_count" ]; then
    flag="  <-- MISMATCH"
    mismatch=1
  fi
  printf '%-15s %10s %10s%s\n' "$table" "$source_count" "$target_count" "$flag"
done

exit "$mismatch"
