# Scheduler Lambda — AWS setup (WI-3)

Exact CLI commands to stand up the scheduler Lambda (`backend/scheduler_lambda/`) by hand, per
`docs/deployment_aws.md` WI-3. No Terraform/CDK on purpose — this is a single, small resource.
Run these yourself; nothing here was run against a real AWS account (this session has no AWS
CLI/credentials — see `PLAN.md`'s WI-3 notes). Replace `<ACCOUNT_ID>` throughout.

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

Once the function exists and responds (§7), set on the API server (WI-4's `deploy/.env`):

```
SCHEDULER_BACKEND=lambda
SCHEDULER_LAMBDA_NAME=courtside-scheduler
SCHEDULER_CALLBACK_URL=https://api.<domain>/api/v1/internal/schedule-runs/{run_id}/result
SCHEDULER_CALLBACK_SECRET=<the same secret from §4>
AWS_REGION=ap-south-1
AWS_ACCESS_KEY_ID=...   # an IAM user/role with lambda:InvokeFunction on this one function
AWS_SECRET_ACCESS_KEY=...
```

The API server's own AWS credentials only need `lambda:InvokeFunction` on
`arn:aws:lambda:ap-south-1:<ACCOUNT_ID>:function:courtside-scheduler` — nothing broader.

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

## Restore test / disaster recovery

Not applicable here — this Lambda holds no state of its own (WI-5 covers the database backup
and restore runbook; this function is stateless and just gets rebuilt/redeployed from this repo).
