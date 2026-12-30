# Courtside AWS setup (WI-3/WI-5/WI-6/WI-8)

Exact CLI commands to stand up the AWS-side pieces of the deployment by hand, per
`docs/deployment_aws.md`: the scheduler Lambda (WI-3, backend/scheduler_lambda/), the S3
backup bucket (WI-5, §8), Amplify Hosting for the frontend (WI-6, §9), and cost/monitoring
guardrails (WI-8, §10). No Terraform/CDK on purpose — these are a handful of small resources.
Run these yourself; nothing here was run against a real AWS account (this session has no AWS
CLI/credentials — see `PLAN.md`'s WI-3/WI-5/WI-6/WI-8 notes). Replace `<ACCOUNT_ID>` throughout.

All commands assume region **ap-south-1** and that you already have `aws` configured
(`aws configure` or an SSO profile) with permissions to create ECR repos, IAM roles, and Lambda
functions.

## 0. The IAM user to run all of this with

Don't use your AWS root login, or root's access keys, for any of this. Create one dedicated
IAM user instead — separate from `courtside-server` (§6) and `courtside-restore` (§8), which
are the app's own *runtime* identities and shouldn't be used for setup:

```bash
aws iam create-user --user-name courtside-setup
# A managed policy, not inline -- inline user policies cap out at 2,048 characters, which this
# one exceeds; managed policies allow 6,144 and are reusable/versioned besides.
aws iam create-policy --policy-name courtside-setup-policy \
  --policy-document file://deploy/aws/iam-setup-policy.json
aws iam attach-user-policy --user-name courtside-setup \
  --policy-arn arn:aws:iam::<ACCOUNT_ID>:policy/courtside-setup-policy
aws iam create-access-key --user-name courtside-setup
```

To apply a change to `iam-setup-policy.json` later, create a new policy version rather than
re-running `create-policy` (which will fail — the name already exists):
```bash
aws iam create-policy-version --policy-arn arn:aws:iam::<ACCOUNT_ID>:policy/courtside-setup-policy \
  --policy-document file://deploy/aws/iam-setup-policy.json --set-as-default
```

(`create-user`, `create-policy` and `attach-user-policy` all need to be run by *someone* with
IAM access already — i.e. you, logged in as root or an admin, before `courtside-setup` has any
permissions of its own. Deliberately not granted to `courtside-setup` itself: it would
otherwise be able to attach a broader policy to itself later and escalate its own access.
Everything from §1 onward can run as `courtside-setup`.)

`deploy/aws/iam-setup-policy.json` scopes what it reasonably can to resource names starting
`courtside-*` (the IAM role/user, ECR repo, Lambda function, and S3 bucket this whole doc
creates) — so this user can't be used to create or touch unrelated infrastructure, and can't
grant itself broader IAM permissions than it already has. **Lightsail, Amplify and Budgets
don't support that kind of resource-level scoping in AWS's own IAM model** — those sections of
the policy are necessarily `Resource: "*"`, which is a real limit of AWS's permission system
for those services, not a shortcut taken here.

Note the policy's last statement, `DenySelfIAMEscalation`: the `courtside-*` wildcard resource
on `IAMForLambdaRoleAndAppUsers`'s `iam:PutUserPolicy` matches `courtside-setup`'s own username
too, so without an explicit `Deny` on `arn:aws:iam::*:user/courtside-setup` specifically,
`courtside-setup` could put an inline admin policy on *itself* and fully self-escalate — the
same hole `CreatePolicy`/`AttachUserPolicy` were deliberately left off the grant to avoid, just
reachable through a different API. IAM always evaluates an explicit `Deny` ahead of any
`Allow`, so this closes it regardless of what else `courtside-*` ever grants.

Run `aws configure --profile courtside-setup` with that access key — on your own machine,
never pasted into a chat — and use `--profile courtside-setup` on every command below.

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

Optionally add `,SENTRY_DSN=<dsn>` to the `--environment` Variables map above (WI-8,
`backend/scheduler_lambda/handler.py`) to report unexpected handler crashes to Sentry too.
Left out entirely, Sentry stays off in the Lambda — same default-off behaviour as the main API
server's own `SENTRY_DSN` (`deploy/.env.example`).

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

## 9. Amplify Hosting for the frontend (WI-6)

Run these from the **repository root** (paths below are relative to it):

```bash
aws amplify create-app --name courtside-frontend --repository https://github.com/Angirashh/CourtSide \
  --access-token <a GitHub PAT with repo access, or connect via the console instead> \
  --build-spec file://amplify.yml

APP_ID=<the appId the above prints>
aws amplify create-branch --app-id "$APP_ID" --branch-name main --enable-auto-build

# VITE_GOOGLE_CLIENT_ID must match the backend's GOOGLE_CLIENT_ID (deploy/.env) exactly --
# already the real value for this deployment.
aws amplify update-branch --app-id "$APP_ID" --branch-name main \
  --environment-variables VITE_GOOGLE_CLIENT_ID=4081692257-9nlns1qt44r97nhj4a8cq03taqlmeh7a.apps.googleusercontent.com

# Rewrites/redirects aren't read from the repo -- apply deploy/amplify/custom-rules.json
# directly (already filled in with the real api.courtsidesport.com domain):
aws amplify update-app --app-id "$APP_ID" --custom-rules file://deploy/amplify/custom-rules.json
```

`frontend/customHttp.yml` (no-cache on `index.html`/`sw.js`) and `amplify.yml` (the build spec)
*are* auto-detected from the repo — nothing to apply manually for those two.

**Manual steps, no CLI worth scripting for a one-off:**
- Add the Amplify app's domain (and any custom domain later attached to it) to the Google OAuth
  client's **Authorized JavaScript origins** (Google Cloud Console → APIs & Services →
  Credentials) — without this, Google sign-in on the Amplify-hosted frontend fails outright.
- Add the same domain to the backend's `CORS_ORIGINS` (`deploy/.env` on the Lightsail host) —
  otherwise every API call from the Amplify-hosted frontend gets rejected by CORS.

**`frontend/vercel.json` stays as-is, untouched** — the doc's own WI-6 step 6 ("keep it until
cutover verified, then delete it") is dropped for the same reason WI-7's "delete render.yaml"
and WI-9's teardown step already were (owner decision, `PLAN.md` Phase 4 heading): Render/
Vercel/Supabase are a permanent fallback, not a 2-week one.

### The one real open question: does Amplify's rewrite carry the SSE connection?

Amplify Hosting's rewrite proxy is CloudFront-backed — a CDN, not a simple reverse proxy like
Caddy (WI-4) — and CDN-fronted proxies are a well-known shaky fit for a long-lived streaming
response in general. Whether *this* Amplify app actually buffers or cuts off the public live
page's `EventSource` connection (`GET /api/v1/public/tournaments/{id}/events`) can only be
observed against a real deployed app — there's no way to produce that signal locally, so this
wasn't guessed at; it's a documented post-deploy check instead:

1. Deploy as above with `VITE_SSE_ORIGIN` **unset** (the default — identical behaviour to
   today's Vercel proxy, which already works).
2. Open the Amplify-hosted public live page for a tournament with matches in progress, score a
   point as the operator on another tab, and confirm the spectator view updates without a
   manual refresh (it polls as a 45s backstop regardless, per `docs/API_REFERENCE.md`, so give it
   a minute if nothing shows instantly before concluding push itself is broken, not just slow).
3. If push genuinely isn't arriving: set `VITE_SSE_ORIGIN=https://api.<domain>` as an Amplify
   environment variable (same `update-branch --environment-variables` command as above) and add
   the Amplify domain to the backend's `CORS_ORIGINS` (already needed per the manual step
   above) — this sends just that one connection straight to the API, bypassing Amplify's proxy
   entirely. Every other request (REST calls, the initial page load) is unaffected either way.

## 10. Monitoring and cost guardrails (WI-8)

Code-side pieces (disk-usage warnings, `/health` DB check, optional Lambda Sentry) are in
`backend/app/services/disk_monitor.py`, `backend/app/main.py`, and
`backend/scheduler_lambda/handler.py` respectively — nothing to run here for those. What's
left is pure AWS-side config: a cost budget and two Lightsail alarms.

### Budget ($15/month, email alerts)

```bash
# Fill in <owner-email> in deploy/aws/budget-notifications.json first.
aws budgets create-budget \
  --account-id "$ACCOUNT_ID" \
  --budget file://deploy/aws/budget.json \
  --notifications-with-subscribers file://deploy/aws/budget-notifications.json
```

Four notifications: actual spend crossing 50%, 80% and 100% of the $15 limit, plus forecasted
spend crossing 100% (an early warning before the month even ends).

### Lightsail alarms (CPU and status check)

Alarms need a confirmed contact method first — this sends a one-time confirmation email that
has to be clicked before any alarm can actually notify it:

```bash
aws lightsail create-contact-method --protocol Email --contact-endpoint <owner-email>
```

```bash
# CPU > 80% sustained for 10 minutes (2 datapoints at a 300s/5min period).
aws lightsail put-alarm \
  --alarm-name courtside-api-cpu-high \
  --monitored-resource-name courtside-api \
  --metric-name CPUUtilization \
  --comparison-operator GreaterThanThreshold \
  --threshold 80 \
  --period 300 \
  --evaluation-periods 2 \
  --datapoints-to-alarm 2 \
  --notification-enabled \
  --notification-trigger-states ALARM \
  --contact-protocols Email

# Instance status check failed -- one bad datapoint is enough to page.
aws lightsail put-alarm \
  --alarm-name courtside-api-status-check-failed \
  --monitored-resource-name courtside-api \
  --metric-name StatusCheckFailed \
  --comparison-operator GreaterThanThreshold \
  --threshold 0 \
  --period 300 \
  --evaluation-periods 1 \
  --datapoints-to-alarm 1 \
  --notification-enabled \
  --notification-trigger-states ALARM \
  --contact-protocols Email
```

`courtside-api` above is whatever you actually named the Lightsail instance in WI-4 — swap it
in if it was named differently.
