#!/usr/bin/env bash
# Disaster-recovery drill (docs/deployment_aws.md WI-5) -- restores the latest (or a named)
# backup into a disposable throwaway postgres container, NOT the real running one, and prints
# row counts so a human can sanity-check the dump. Run monthly. Always tears its container and
# volume down, success or failure.
#
# Needs s3:GetObject/ListBucket credentials exported in the shell first (your own AWS CLI
# config, or the separate courtside-restore user -- see deploy/aws/README.md section 8;
# deploy/.env's own credentials are courtside-server's write-only ones, explicitly unset below).
#   ./scripts/restore-test.sh [s3-key|latest]
set -euo pipefail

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

KEY="${1:-latest}"
if [ "$KEY" = "latest" ]; then
  KEY="$(aws_s3 s3api list-objects-v2 \
    --bucket "$BACKUP_S3_BUCKET" --prefix pg/ \
    --query 'reverse(sort_by(Contents,&LastModified))[0].Key' --output text)"
  if [ -z "$KEY" ] || [ "$KEY" = "None" ]; then
    echo "restore-test: no backups found under s3://$BACKUP_S3_BUCKET/pg/" >&2
    exit 1
  fi
fi

SUFFIX="$$-$(date +%s)"
CONTAINER_NAME="courtside-restore-test-$SUFFIX"
VOLUME_NAME="courtside-restore-test-$SUFFIX"

cleanup() {
  docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
  docker volume rm "$VOLUME_NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "restore-test: starting throwaway postgres container"
docker volume create "$VOLUME_NAME" >/dev/null
docker run -d --name "$CONTAINER_NAME" \
  -e POSTGRES_DB="$POSTGRES_DB" -e POSTGRES_USER="$POSTGRES_USER" -e POSTGRES_PASSWORD="$POSTGRES_PASSWORD" \
  -v "$VOLUME_NAME":/var/lib/postgresql/data \
  postgres:16-alpine >/dev/null

echo "restore-test: waiting for it to accept connections"
for _ in $(seq 1 30); do
  if docker exec "$CONTAINER_NAME" pg_isready -U "$POSTGRES_USER" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

echo "restore-test: restoring s3://$BACKUP_S3_BUCKET/$KEY"
aws_s3 s3 cp "s3://$BACKUP_S3_BUCKET/$KEY" - \
  | docker exec -i "$CONTAINER_NAME" pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"

echo "restore-test: row counts"
for table in tournaments players entries live_matches matches_v2; do
  count="$(docker exec "$CONTAINER_NAME" psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM $table")"
  printf '  %-15s %s\n' "$table" "$count"
done
