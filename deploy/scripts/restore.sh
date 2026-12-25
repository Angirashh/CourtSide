#!/usr/bin/env bash
# Restores a backup into the REAL running postgres container (docs/deployment_aws.md WI-5).
# Run from /opt/courtside/deploy on the Lightsail host, with deploy/.env already in place AND
# s3:GetObject/ListBucket credentials exported in the shell first (your own AWS CLI config, or
# the separate courtside-restore user -- see deploy/aws/README.md section 8. deploy/.env's own
# AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY are courtside-server's and are write-only on purpose,
# so they're explicitly unset below rather than inherited):
#   ./scripts/restore.sh latest
#   ./scripts/restore.sh pg/2026/01/15/1400.dump
#
# For a dry-run check against a disposable container instead, use restore-test.sh.
set -euo pipefail

if [ $# -ne 1 ]; then
  echo "usage: restore.sh <s3-key|latest>" >&2
  exit 1
fi

cd "$(dirname "$0")/.."   # deploy/
# shellcheck disable=SC1091
set -a; source .env; set +a
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY   # use the shell's own restore credentials instead

aws_s3() {
  if [ -n "${AWS_ENDPOINT_URL:-}" ]; then
    aws --endpoint-url "$AWS_ENDPOINT_URL" "$@"
  else
    aws "$@"
  fi
}

KEY="$1"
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
