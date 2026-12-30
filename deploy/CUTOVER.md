# Cutover runbook (docs/deployment_aws.md WI-9)

One-time procedure to move production traffic from Render + Vercel + Supabase to the AWS stack
built in WI-1 through WI-8 (all already committed). Needs a human at the keyboard throughout --
this is not something to automate, and most of it can't be rehearsed against the real Supabase
project from this sandbox (no AWS/Supabase credentials here -- see `PLAN.md`'s WI-1 through
WI-9 notes for what's genuinely been built and verified locally vs. documented for the owner to
run). Do this **between tournaments**, not during one -- step 2's dump and step 3's restore
both need the database to stop changing partway through, and the DNS switch in step 5 will
interrupt any in-flight session regardless.

**Owner decision (binding, see `PLAN.md`'s Phase 4 heading): Render, Vercel and Supabase are
kept permanently as a cold fallback after cutover, not deleted after a 2-week window.** This
overrides the doc's own step 6 and its open question 4, and means the doc's acceptance
checklist line "`render.yaml` and `vercel.json` are removed only after the 2-week fallback
window" never fires -- leave both files in place indefinitely. Step 6 below reflects this.

## 1. Freeze

Tell organisers there will be no tournament activity for about an hour. Pick a window with
nothing `IN_PROGRESS` (check the tournament list on the current, still-live Render-hosted app).

## 2. Final dump from Supabase

Use the **session-mode pooler, port 5432** -- not the transaction-mode pooler on 6543 that
`DATABASE_URL` uses, which won't hold a connection open for the whole dump. This app already
has that exact connection string configured, today, as `LISTEN_DATABASE_URL` in Render's
environment (see `CLAUDE.md`'s gotcha on the two Supabase pooler ports) -- there's nothing new
to look up.

No host install of `pg_dump` needed: run it through a disposable container, the same
convention `deploy/scripts/restore-test.sh` already established for one-off operations:

```bash
docker run --rm postgres:17-alpine pg_dump -Fc --no-owner --no-acl "$SUPABASE_SESSION_URL" \
  > supabase-final.dump
```

(`$SUPABASE_SESSION_URL` here = Render's current `LISTEN_DATABASE_URL` value.)

Copy the resulting `supabase-final.dump` to the Lightsail host (`scp`).

## 3. Restore on Lightsail, then verify

From `/opt/courtside/deploy`, with the **owner's own AWS credentials** exported (not
`courtside-server`'s write-only ones -- see `deploy/aws/README.md` §8):

```bash
./scripts/restore.sh /path/to/supabase-final.dump
```

`restore.sh` now accepts a local file path directly (added this WI), not just an S3 key -- this
dump never needs to touch S3 first.

Then compare every tracked table's row count against the live Supabase source with the new
`compare-row-counts.sh` (exits non-zero on any mismatch):

```bash
./scripts/compare-row-counts.sh "$SUPABASE_SESSION_URL"
```

**Do not proceed to step 4 on a mismatch.** Find out why first -- most likely a row written to
Supabase *after* the dump was taken, meaning the freeze in step 1 didn't actually hold.

## 4. Switch the frontend to the new API

`deploy/amplify/custom-rules.json`'s `/api/<*>` rule already points at
`https://api.<your-domain>/api/<*>` (filled in for real back in WI-6) -- confirm it's actually
applied (`aws amplify get-app --app-id "$APP_ID"`, check `customRules`) and the Amplify app is
deployed.

**Smoke-test before touching DNS** (step 5), against the Amplify domain directly:
- [ ] Log in as an organiser.
- [ ] Tournament list loads.
- [ ] Open a past (COMPLETED) tournament -- standings/results render.
- [ ] A player profile loads (career stats).
- [ ] Generate a schedule on a throwaway test tournament -- confirms the Lambda path end to
  end (CloudWatch logs for `courtside-scheduler` should show the invocation).
- [ ] Score a live point as an operator and confirm the public page updates without a manual
  refresh (SSE -- see `deploy/aws/README.md`'s "one real open question" section if it doesn't).

## 5. DNS

If a custom domain is used, switch it to Amplify now. Until the TTL expires, both the old and
new frontends may receive traffic -- harmless, since both now point `/api/*` at the same
Lightsail backend as of step 4.

## 6. The old stack stays, permanently

Unlike the doc's original "keep for 2 weeks, then delete `render.yaml`/Supabase": **keep both
indefinitely** (owner decision above). Render and Supabase stay as they are, serving no
production traffic once DNS has switched, but nothing gets torn down or scheduled for deletion.
