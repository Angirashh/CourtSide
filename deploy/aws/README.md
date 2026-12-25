# Courtside AWS setup (WI-3/WI-5)

Exact CLI commands to stand up the AWS-side pieces of the Lightsail deployment by hand, per
`docs/deployment_aws.md`: the scheduler Lambda (WI-3, backend/scheduler_lambda/) and the S3
backup bucket (WI-5, §8 below). No Terraform/CDK on purpose — these are a handful of small
resources. Run these yourself; nothing here was run against a real AWS account (this session
has no AWS CLI/credentials — see `PLAN.md`'s WI-3/WI-5 notes). Replace `<ACCOUNT_ID>` throughout.

All commands assume region **ap-south-1** and that you already have `aws` configured
(`aws configure` or an SSO profile) with permissions to create ECR repos, IAM roles, and Lambda
functions.

## 1. ECR repository

```bash
aws ecr create-repository \
  --repository-name courtside-scheduler \
  --region ap-south-1 \
  --image-scanning-configuration scanOnPush=true

aws ecr put-lifecycle-policy \
  --repository-name courtside-scheduler \
  --region ap-south-1 \
  --lifecycle-policy-text '{
    "rules": [{
      "rulePriority": 1,
      "description": "Keep last 5 images",
      "selection": {"tagStatus": "any", "countType": "imageCountMoreThan", "countNumber": 5},
      "action": {"type": "expire"}
    }]
  }'
```

## 2. IAM execution role

Basic CloudWatch Logs only — no VPC, no DB access, nothing else. This is the role the Lambda
*runs as*, not the role GitHub Actions assumes to deploy it (that's §5).

```bash
aws iam create-role \
  --role-name courtside-scheduler-execution-role \
  --assume-role-policy-document '{
    "Version": "2012-10-17",
    "Statement": [{
      "Effect": "Allow",
      "Principal": {"Service": "lambda.amazonaws.com"},
      "Action": "sts:AssumeRole"
    }]
  }'

aws iam attach-role-policy \
  --role-name courtside-scheduler-execution-role \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
```

## 3. Build and push the image (arm64)

Build context must be `backend/` (the Dockerfile `COPY`s sibling `app/services/*` packages —
see `backend/scheduler_lambda/Dockerfile`'s own header comment).

```bash
ACCOUNT_ID=<ACCOUNT_ID>
REGION=ap-south-1
REPO=courtside-scheduler

aws ecr get-login-password --region $REGION \
  | docker login --username AWS --password-stdin $ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com

cd backend
docker buildx build --platform linux/arm64 \
  -f scheduler_lambda/Dockerfile \
  -t $ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com/$REPO:latest \
  --push .
```

## 4. Create the Lambda function

```bash
aws lambda create-function \
  --function-name courtside-scheduler \
  --region ap-south-1 \
  --package-type Image \
  --code ImageUri=$ACCOUNT_ID.dkr.ecr.ap-south-1.amazonaws.com/courtside-scheduler:latest \
  --role arn:aws:iam::$ACCOUNT_ID:role/courtside-scheduler-execution-role \
  --architectures arm64 \
  --memory-size 2048 \
  --timeout 600 \
  --environment "Variables={SCHEDULER_CALLBACK_SECRET=<same value as the API server's SCHEDULER_CALLBACK_SECRET>,SOLVER_MAX_SECONDS=90}"

# Async invoke config: retry the whole invocation once if the callback POST fails after its
# own 3 internal retries (handler.py) -- not more, so a genuinely broken callback URL doesn't
# retry forever.
aws lambda put-function-event-invoke-config \
  --function-name courtside-scheduler \
  --region ap-south-1 \
  --maximum-retry-attempts 1
```

`SCHEDULER_CALLBACK_SECRET` here **must** equal the API server's own `SCHEDULER_CALLBACK_SECRET`
env var (WI-4's `deploy/.env`) — it's the shared HMAC key `routes_internal.py` verifies against.

## 5. Updating the function later (after a new image is pushed)

```bash
aws lambda update-function-code \
  --function-name courtside-scheduler \
  --region ap-south-1 \
  --image-uri $ACCOUNT_ID.dkr.ecr.ap-south-1.amazonaws.com/courtside-scheduler:latest
```

This is exactly what `.github/workflows/deploy-scheduler.yml` automates — see its own header
comment for the GitHub OIDC role this step still needs before that workflow can actually run.

## 6. Switching the API server to the Lambda backend

The Lightsail instance can't use an EC2-style instance role (Lightsail doesn't support IAM
instance profiles), so the server authenticates as a dedicated IAM user instead
(`docs/deployment_aws.md` §4). Create it once:

```bash
aws iam create-user --user-name courtside-server
aws iam create-access-key --user-name courtside-server
# -> save the AccessKeyId/SecretAccessKey this prints into deploy/.env below. There's no way
#    to retrieve the secret again later -- if it's lost, delete and recreate the access key.

aws iam put-user-policy --user-name courtside-server --policy-name courtside-server-policy \
  --policy-document '{
    "Version": "2012-10-17",
    "Statement": [
      { "Effect": "Allow", "Action": "lambda:InvokeFunction",
        "Resource": "arn:aws:lambda:ap-south-1:<ACCOUNT_ID>:function:courtside-scheduler" },
      { "Effect": "Allow", "Action": "s3:PutObject",
        "Resource": "arn:aws:s3:::courtside-backups-<suffix>/pg/*" }
    ]
  }'
```

Deliberately **no `s3:GetObject`/`ListBucket`/`DeleteObject`** — this user can write new backups
but can't read or delete old ones, so a compromised API/backup container can't be used to
exfiltrate or wipe backup history (see §8's restore runbook, which uses different credentials
entirely). Once the function exists and responds (§7), set on the API server (WI-4's
`deploy/.env`):

```
SCHEDULER_BACKEND=lambda
SCHEDULER_LAMBDA_NAME=courtside-scheduler
SCHEDULER_CALLBACK_URL=https://api.<domain>/api/v1/internal/schedule-runs/{run_id}/result
SCHEDULER_CALLBACK_SECRET=<the same secret from §4>
AWS_REGION=ap-south-1
AWS_ACCESS_KEY_ID=<courtside-server's AccessKeyId from above>
AWS_SECRET_ACCESS_KEY=<courtside-server's SecretAccessKey from above>
BACKUP_S3_BUCKET=courtside-backups-<suffix>
```

(`BACKUP_S3_BUCKET` is also read by the `backup` compose service, not just the API — see §8.)

## 7. Testing it without a real AWS account at all

AWS's own Lambda base images (`public.ecr.aws/lambda/python:3.11`, which
`scheduler_lambda/Dockerfile` is built on) ship the Runtime Interface Emulator, so the built
image can be invoked locally over plain HTTP — this is how WI-3 was actually verified this
session, with no AWS account:

```bash
cd backend
docker build -f scheduler_lambda/Dockerfile -t courtside-scheduler-local .
docker run --rm -p 9000:8080 \
  -e SCHEDULER_CALLBACK_SECRET=<match your local API server's SCHEDULER_CALLBACK_SECRET> \
  courtside-scheduler-local
```

Then, with a real backend running locally and a `ScheduleRun` row inserted (status `QUEUED`,
`params` holding a real `ScheduleJobInput`):

```bash
curl -XPOST "http://localhost:9000/2015-03-31/functions/function/invocations" -d '{
  "run_id": "<the ScheduleRun id>",
  "callback_url": "http://host.docker.internal:8000/api/v1/internal/schedule-runs/<run id>/result",
  "job_input": { ... the same ScheduleJobInput JSON stored in that run's params ... }
}'
```

A successful run returns `{"run_id": "...", "status": "OPTIMAL"}` (or `FEASIBLE`) and the
backend's `ScheduleRun` row moves to `APPLIED` with real `LiveMatch` rows persisted. A
deliberately bad `job_input` (e.g. an unsupported `format`) returns `{"status": "ERROR"}` and
the run moves to `FAILED` with the real error message, not a crashed Lambda invocation.

Once a real Lambda is deployed (§4), the exact same `curl`-style acceptance check can be run
against it with `aws lambda invoke` instead of the local RIE endpoint, from any machine with the
right IAM permissions — log the duration and peak memory (CloudWatch Logs' `REPORT` line) in the
PR description, per the doc's own acceptance note.

## 8. S3 backup bucket (WI-5)

```bash
BUCKET=courtside-backups-<suffix>   # must be globally unique across all of S3

aws s3api create-bucket --bucket "$BUCKET" --region ap-south-1 \
  --create-bucket-configuration LocationConstraint=ap-south-1

aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

aws s3api put-bucket-versioning --bucket "$BUCKET" \
  --versioning-configuration Status=Enabled

aws s3api put-bucket-encryption --bucket "$BUCKET" --server-side-encryption-configuration '{
  "Rules": [{ "ApplyServerSideEncryptionByDefault": { "SSEAlgorithm": "AES256" } }]
}'

aws s3api put-bucket-lifecycle-configuration --bucket "$BUCKET" --lifecycle-configuration '{
  "Rules": [
    { "ID": "expire-old-dumps", "Status": "Enabled", "Filter": { "Prefix": "pg/" },
      "Expiration": { "Days": 30 } },
    { "ID": "expire-noncurrent-versions", "Status": "Enabled", "Filter": { "Prefix": "" },
      "NoncurrentVersionExpiration": { "NoncurrentDays": 7 } }
  ]
}'
```

Then create `courtside-server`'s S3 permission as part of §6's combined policy (already shown
there) — this bucket has to exist first since that policy names it by ARN.

Set `BACKUP_S3_BUCKET=courtside-backups-<suffix>` in `deploy/.env` (both the `api` and `backup`
services read it — see §6 and `deploy/docker-compose.prod.yml`).

### Restore credentials (deliberately separate from the server's)

`deploy/scripts/restore.sh`/`restore-test.sh` need `s3:GetObject`/`ListBucket`, which
`courtside-server` is intentionally never granted (§6). Either run them with the **owner's own**
already-configured AWS CLI credentials, or create a narrower dedicated user:

```bash
aws iam create-user --user-name courtside-restore
aws iam create-access-key --user-name courtside-restore
aws iam put-user-policy --user-name courtside-restore --policy-name courtside-restore-policy \
  --policy-document '{
    "Version": "2012-10-17",
    "Statement": [
      { "Effect": "Allow", "Action": ["s3:GetObject", "s3:ListBucket"],
        "Resource": [
          "arn:aws:s3:::courtside-backups-<suffix>",
          "arn:aws:s3:::courtside-backups-<suffix>/pg/*"
        ] }
    ]
  }'
```

Export `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` for whichever identity you use (or
`AWS_PROFILE`) in the shell before running either script — they deliberately never read AWS
credentials out of `deploy/.env` (that file's are write-only, see §6).

### Disaster-recovery runbook

Target: **under 30 minutes, at most 1 hour of data lost** (the hourly dump cadence).

1. Create a new Lightsail instance (same plan/region as the original, §WI-4).
2. Run `deploy/scripts/bootstrap.sh` on it.
3. Copy `deploy/.env` onto it (out of band — it's not in git).
4. Export restore credentials (above), then from `/opt/courtside/deploy`: `./scripts/restore.sh
   latest`.
5. Move the static IP from the old instance to the new one (Lightsail console or `aws
   lightsail attach-static-ip`).

### Restore test (run monthly)

```bash
./scripts/restore-test.sh        # restores `latest` into a disposable container, not the real one
./scripts/restore-test.sh pg/2026/01/15/1400.dump   # or a specific key
```

Prints row counts for `tournaments`/`players`/`entries`/`live_matches`/`matches_v2` (this
repo's actual current table names — not `athletes`/`matches` as an earlier draft of
`docs/deployment_aws.md` had it; a Phase 2/3 migration renamed/replaced those before this AWS
work started). Always tears down its throwaway container and volume, success or failure. A
human should glance at the counts and confirm they're in the right ballpark for the last known
state, not just that the script exited zero.

### Local verification without a real AWS account

The S3-facing pieces (`backup.sh`, `restore.sh`, `restore-test.sh`) were verified this session
against [Adobe's S3Mock](https://github.com/adobe/S3Mock) (`adobe/s3mock` on Docker Hub), a real
S3-API-compatible server — stronger than syntax-checking alone, with no AWS account needed:

```bash
docker run -d --rm -p 9191:9090 -e initialBuckets=courtside-backups-test adobe/s3mock
```

Then set `AWS_ENDPOINT_URL=http://host.docker.internal:9191` (or `localhost:9191` outside
Docker) before any `aws s3`/`aws s3api` call — `backup.sh`/`restore.sh`/`restore-test.sh` all
honor it when set, and ignore it (talking to real S3) when it's unset, which is the production
default. Dummy credentials (e.g. `AWS_ACCESS_KEY_ID=test`/`AWS_SECRET_ACCESS_KEY=test`) are
enough for S3Mock.
