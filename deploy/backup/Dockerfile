# Hourly (+on-demand) pg_dump -> S3 for the Lightsail stack (docs/deployment_aws.md WI-5).
# Build from deploy/ with: docker build -f backup/Dockerfile -t courtside-backup backup
FROM postgres:16-alpine

# pg_dump/pg_restore + libpq already present via the base image. bash for backup.sh's
# `set -o pipefail` (busybox ash, this image's default shell, doesn't support it).
RUN apk add --no-cache bash aws-cli

COPY backup.sh /backup.sh
RUN chmod +x /backup.sh

CMD ["/backup.sh", "loop"]
