#!/usr/bin/env bash
# Restores a backup into the REAL running postgres container (docs/deployment_aws.md WI-5).
# Run from /opt/courtside/deploy on the Lightsail host, with deploy/.env already in place AND
# s3:GetObject/ListBucket credentials exported in the shell first (your own AWS CLI config, or
# the separate courtside-restore user -- see deploy/aws/README.md section 8. deploy/.env's own
# AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY are courtside-server's and are write-only on purpose,
# so they're explicitly unset below rather than inherited):
#   ./scripts/restore.sh latest
#   ./scripts/restore.sh pg/2026/01/15/1400.dump
#   ./scripts/restore.sh /path/to/local-file.dump   -- a dump that never touched S3, e.g. the
#                                                        one-time pre-cutover Supabase dump
#                                                        (docs/deployment_aws.md WI-9,
#                                                        deploy/CUTOVER.md)
#
# For a dry-run check against a disposable container instead, use restore-test.sh.
set -euo pipefail

if [ $# -ne 1 ]; then
  echo "usage: restore.sh <s3-key|latest|local-file-path>" >&2
  exit 1
fi

# Resolved before the cd below, so a relative local path is still checked against the
# directory this was actually invoked from, not deploy/.
SOURCE="$1"
IS_LOCAL_FILE=0
if [ "$SOURCE" != "latest" ] && [ -f "$SOURCE" ]; then
  IS_LOCAL_FILE=1
  SOURCE="$(cd "$(dirname "$SOURCE")" && pwd)/$(basename "$SOURCE")"
fi

cd "$(dirname "$0")/.."   # deploy/
# shellcheck disable=SC1091
set -a; source .env; set +a
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY   # use the shell's own restore credentials instead

if [ "$IS_LOCAL_FILE" -eq 1 ]; then
  echo "restore: restoring local file $SOURCE into the running postgres container"
  echo "restore: this DROPS AND RECREATES existing objects (pg_restore --clean --if-exists)"
  cat "$SOURCE" \
    | docker compose -f docker-compose.prod.yml exec -T postgres \
        pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"
  echo "restore: done"
  exit 0
fi

aws_s3() {
  if [ -n "${AWS_ENDPOINT_URL:-}" ]; then
    aws --endpoint-url "$AWS_ENDPOINT_URL" "$@"
  else
    aws "$@"
  fi
}

KEY="$SOURCE"
if [ "$KEY" = "latest" ]; then
  KEY="$(aws_s3 s3api list-objects-v2 \
    --bucket "$BACKUP_S3_BUCKET" --prefix pg/ \
    --query 'reverse(sort_by(Contents,&LastModified))[0].Key' --output text)"
  if [ -z "$KEY" ] || [ "$KEY" = "None" ]; then
    echo "restore: no backups found under s3://$BACKUP_S3_BUCKET/pg/" >&2
    exit 1
  fi
fi

echo "restore: restoring s3://$BACKUP_S3_BUCKET/$KEY into the running postgres container"
echo "restore: this DROPS AND RECREATES existing objects (pg_restore --clean --if-exists)"
aws_s3 s3 cp "s3://$BACKUP_S3_BUCKET/$KEY" - \
  | docker compose -f docker-compose.prod.yml exec -T postgres \
      pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"
echo "restore: done"
