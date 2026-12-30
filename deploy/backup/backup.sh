#!/usr/bin/env bash
# `backup` compose service's only process (docs/deployment_aws.md WI-5). Two modes:
#   backup.sh once  -- runs a single pg_dump -> S3 and exits with its real status (manual runs,
#                       tests, and what `loop` below calls internally).
#   backup.sh loop  -- the container's long-running main process: dumps once per calendar hour,
#                       or immediately whenever /triggers/backup-now appears (end_tournament,
#                       via app/services/backup_trigger.py).
# AWS_ENDPOINT_URL, if set, is passed to every `aws` call -- empty/unset in production (talks to
# real S3); set to a local MinIO endpoint for testing (see deploy/aws/README.md section 7).
set -euo pipefail

# pg_dump/pg_restore want PGPASSWORD for non-interactive auth -- POSTGRES_PASSWORD (the
# `postgres` service's own bootstrap var, already present via env_file: .env) covers it.
export PGPASSWORD="${POSTGRES_PASSWORD:-}"

TRIGGER_FILE="${BACKUP_TRIGGER_PATH:-/triggers/backup-now}"
LAST_HOUR_FILE="/tmp/backup-last-hour"

aws_s3() {
  if [ -n "${AWS_ENDPOINT_URL:-}" ]; then
    aws --endpoint-url "$AWS_ENDPOINT_URL" "$@"
  else
    aws "$@"
  fi
}

run_once() {
  local key="pg/$(date -u +%Y/%m/%d/%H%M).dump"
  echo "backup: dumping $POSTGRES_DB to s3://$BACKUP_S3_BUCKET/$key"
  pg_dump -Fc -h postgres -U "$POSTGRES_USER" "$POSTGRES_DB" \
    | aws_s3 s3 cp - "s3://$BACKUP_S3_BUCKET/$key"
  echo "backup: done"
}

run_loop() {
  echo "backup: starting loop (hourly, or on $TRIGGER_FILE)"
  while true; do
    if [ -f "$TRIGGER_FILE" ]; then
      rm -f "$TRIGGER_FILE"
      echo "backup: trigger file seen"
      run_once || echo "backup: ERROR -- triggered dump failed" >&2
    fi

    current_hour="$(date -u +%Y%m%d%H)"
    last_hour="$(cat "$LAST_HOUR_FILE" 2>/dev/null || true)"
    if [ "$current_hour" != "$last_hour" ]; then
      echo "backup: hourly dump for $current_hour"
      if run_once; then
        echo "$current_hour" > "$LAST_HOUR_FILE"
      else
        echo "backup: ERROR -- hourly dump failed" >&2
      fi
    fi

    sleep 30
  done
}

case "${1:-}" in
  once) run_once ;;
  loop) run_loop ;;
  *)
    echo "usage: backup.sh {once|loop}" >&2
    exit 1
    ;;
esac
