# CI and branch protection (M0-10, M0-06)

Requirements: INFRA-04, INFRA-06, INFRA-07, WF-06, WF-13. Workflows: `.github/workflows/ci.yml`, `.github/workflows/deploy.yml`, and the non-required `.github/workflows/e2e-mocked.yml`.

Status (checked 2026-12-26): both workflows run on GitHub. `main` is protected (pull request, `ci-required` up to date, admins included, conversations resolved, 0 approvals) and the `production` environment has a required reviewer and accepts `main` only. This repository is public.

## Required checks
Only one check is required: **`ci-required`** (aggregate job of `ci.yml`). It fails if any of these jobs failed or was cancelled, or was skipped, with one exception: on a **docs-only pull request** the six heavy jobs (`python`, `python-one-connection`, `openapi-drift`, `frontend`, `docker-build`, `terraform-validate`) are skipped on purpose and the check still passes. `changes` and `secret-scan` must always succeed. Docs-only means every changed file is `docs/**/*.md` or the root `README.md`, `AGENTS.md` or `CLAUDE.md` (`scripts/ci/classify_changes.py`, tested in `tests/ci/`). Anything else, a failed or empty classification, and every push to `main` run the full set (OPEN-22):

| Job | What it runs |
|---|---|
| `changes` | classifies the pull request as docs-only or not, from `git diff --name-only --no-renames` against the base commit; fails closed |
| `python` | `uv sync --frozen`, `ruff format --check`, `ruff check`, `pyright`, `pytest -q` against a `pgvector/pgvector:0.8.6-pg18` service container (PostgreSQL 18, as production, ADR 0002) (database `knowserve_test`, `KS_TEST_DATABASE_URL`) |
| `python-one-connection` | The API tests (`pytest -q apps/api`) with `KS_TEST_POOL_SIZE=1`, the same service container, in parallel with `python`. A route that holds its request connection while asking the pool for another times out instead of passing (M4-AC30 finding, `docs/workflow/testing.md`). Tests marked `needs_two_connections` skip themselves. Skipped on a docs-only pull request; it runs on every other change, not only Python ones, to keep the change classifier unchanged |
| `openapi-drift` | regenerates the OpenAPI document and fails on any diff against `docs/contracts/openapi.json` |
| `frontend` | frozen pnpm install, lint, format:check, typecheck, test, build, `check:api` (Node 22) |
| `docker-build` (api, worker) | builds both images from the repository root, no push, then starts each against a throwaway database and checks `/health/live` and `/health/ready`; the API image runs the migrations first (`scripts/ci/container_smoke.py`) |
| `terraform-validate` | `fmt -check -recursive`, `init -backend=false`, `validate` and `check_no_secrets.py` (no secret values or secret versions in the Terraform files) in `infra/terraform` (skipped cleanly when no `.tf` files exist) |
| `secret-scan` | gitleaks (pinned image) over the full history |

The `python`, `python-one-connection` and `openapi-drift` jobs use the same uv version as the Dockerfiles. `docker-build` writes its layer cache only on `main`; pull requests read it.

`e2e-mocked.yml` runs the mocked-API Playwright specs on changes to the frontend, E2E, seed data or pnpm files. It is **not** required: `ci-required` does not depend on it, and its job has `continue-on-error`.

### Local pre-push secret scan
`.githooks/pre-push` runs the same gitleaks version as `secret-scan` before every push, on the lines added by the commits being pushed (on stdin, so it also works in git worktrees; deleted lines are not scanned). Enable it once per clone with `git config core.hooksPath .githooks`; worktrees of that clone share the setting. It uses a local `gitleaks` if one is installed, otherwise the pinned Docker image, and it fails closed: with neither, the push is blocked. A finding blocks the push; remove the secret from the unpushed commits (and rotate a real key). A verified false positive gets a `gitleaks:allow` comment on its line. CI's full-history scan stays the required check; verified historical false positives are listed by exact fingerprint in `.gitleaksignore`. `git push --no-verify` skips the hook and is not to be used by agents.

Triggers: pull requests and pushes to `main`. A branch without a pull request gets no CI; open a draft PR to get checks. Permissions: `contents: read`. A newer commit cancels the superseded run of the same pull request. Runs on `main` are never cancelled by later merges: each is grouped by its commit SHA.

## Deploy gating (INFRA-04)
`deploy.yml` runs only on manual `workflow_dispatch` from `main`; the `push: main` trigger is deliberately disabled. Inputs: `target` (the GitHub Environment; `production` since the M1 cutover, OPEN-26), `mode` (`auth-check` or `deploy`), `debug_claims` and `confirm` (must equal `yes`). The `gate` job requires the `ci-required` check run of the exact commit being deployed (`github.sha`, which is also checked out and used as the image tag) to be `success`; a green run of another commit, including a newer one on `main`, does not count. It waits for a run still in progress and fails closed on any other result. The `deploy` job `needs` the gate and runs in the chosen environment, so the environment's required reviewer must approve it. The images are rebuilt by the deploy: CI verifies the commit, not the deployed image.

What each mode does (all values come from the environment's variables and secrets, so the same workflow can serve a future `production` environment by adding it to the `target` options):
- **`auth-check`**: project consistency guard, optional claim print, WIF login, then read-only calls (describe the `knowserve-api` and `knowserve-worker` Cloud Run services, since the deployer has `run.developer` only on those two and no project-wide list permission, and list registry images) and two checks that MUST be denied (listing secrets, reading the project IAM policy). No build, no push, no deploy.
- **`deploy`**: the same login, then build and push both images (deployed by digest), the database migration job, `gcloud run deploy` for API and Worker (image only; environment variables, flags and secrets untouched), Cloudflare Pages deployment, smoke checks (Pages proxy status, direct API 403, Worker readiness, deployed Playwright smoke: status page, department isolation and refused requests, then chat).
- A guard step fails early if `GCP_SERVICE_ACCOUNT` does not end with `@<GCP_PROJECT_ID>.iam.gserviceaccount.com`, so a mismatched project cannot be targeted by accident (the deployer also exists, and holds roles, only in its own project).
- Migrations run on every deploy, unless the environment variable `RUN_MIGRATIONS` is exactly `false`. The Cloud Run job `knowserve-migrate` runs `alembic upgrade head` from the API image of the deployed commit and reads its own database secret; the deployer cannot read it. If the job fails, nothing is rolled out.

## Target environments (user configures)
The environment in use is `production`. Where the setup, verification and first-run sections below name `spike`, they record the steps taken before the M1 cutover (OPEN-26); use `production` for any change today.

One GitHub Environment per deployment target, with the **same variable names** and different values: `production` for the permanent project `knowserve-m0-spike` (OPEN-26; the `spike` environment is retired from the workflow and Workload Identity trusts only `production` after the cutover apply). The name must equal Terraform's `github_environment` for that project, because the Workload Identity condition and subject include it. Settings, Environments, `spike`:
- Required reviewers: the user (so every deploy needs an explicit approval click).
- Deployment branches: selected branches, `main` only.
- Prevent self-review: on if a second reviewer exists; otherwise leave off.
- Put `CLOUDFLARE_API_TOKEN` here as an **environment secret**, using a new token limited to Pages edit (not your local token).

## Environment variables (names only; Settings, Environments, <name>, Environment variables)
| Name | Meaning |
|---|---|
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | full resource name of the Workload Identity provider |
| `GCP_SERVICE_ACCOUNT` | deployer service account email |
| `GCP_PROJECT_ID` | GCP project id |
| `GCP_REGION` | Artifact Registry and Cloud Run region |
| `GAR_REPOSITORY` | Artifact Registry repository name |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare account id |
| `CLOUDFLARE_PAGES_PROJECT` | Pages project name |
| `E2E_BASE_URL` | the app's `https://<project>.pages.dev` URL; the Playwright smoke and the proxy smoke target it (default: `https://<CLOUDFLARE_PAGES_PROJECT>.pages.dev`) |
| `RUN_MIGRATIONS` | optional; only `false` has an effect (skips the migration job) |

## Environment secrets (names only)
| Name | Meaning |
|---|---|
| `CLOUDFLARE_API_TOKEN` | Cloudflare API token limited to Pages edit on the one project |

`VITE_API_BASE_URL` is no longer a repository variable: the workflow builds with `/api` (same-origin proxy, `docs/contracts/proxy.md`). The proxy secret is never stored in GitHub and CI never needs it.

## Secrets the user sets outside GitHub (names only)
| Name | Where | Meaning |
|---|---|---|
| `PROXY_SHARED_SECRET` | Cloudflare Pages secret, set manually with `wrangler pages secret put PROXY_SHARED_SECRET --project-name <name>` | value sent by the Pages Function as `X-KS-Proxy-Secret` |
| `proxy-shared-secret` | Google Secret Manager (container created by Terraform, value added by the user) | same value; exposed to the API as `KS_PROXY_SHARED_SECRET` |

The post-deploy smoke calls `<pages-url>/api/v1/status` and asserts that the direct Cloud Run API URL without the secret returns 403. No custom domain is required.

No Google key file and no database URL is stored in GitHub, and the deployer cannot read the database URL: the migration job reads it from Secret Manager itself.

## Branch protection (user runs; not run by the agent)
Replace `OWNER/REPO`. For a **sole maintainer** this requires a PR, the `ci-required` check up to date, conversation resolution, no force pushes and no deletions, and applies to admins. It requires **no approving review**, because GitHub does not let a pull request author approve their own PR (a required review would make every PR unmergeable, and with `enforce_admins` you could not bypass it). Do **not** enable "Require review from Code Owners" while you are the only code owner, for the same reason; `CODEOWNERS` stays in place for when a second maintainer joins. Create the rule only after the first CI run, because the `ci-required` check name is selectable only once it has reported.

```bash
gh api -X PUT repos/OWNER/REPO/branches/main/protection --input - <<'JSON'
{
  "required_status_checks": { "strict": true, "contexts": ["ci-required"] },
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "required_approving_review_count": 0
  },
  "restrictions": null,
  "required_linear_history": false,
  "allow_force_pushes": false,
  "allow_deletions": false,
  "required_conversation_resolution": true
}
JSON
```

With a second maintainer, raise `required_approving_review_count` to 1 and add code-owner review. Merging the milestone PR is the user's approval point for WF-13.

**Required before any deployment (security review H1/M2):** the target environment (`production`) must have required reviewers and be restricted to `main`, and `main` must be protected. The Workload Identity condition in Terraform only trusts runs on `refs/heads/main` that declare the matching environment (`environment: production`), so these GitHub settings are part of the security boundary, not optional hardening. The automatic `push: main` deploy trigger stays disabled in `deploy.yml` until the user approves enabling it.

Restrict the environment to `main`:

```bash
gh api -X PUT repos/OWNER/REPO/environments/spike \
  -F 'deployment_branch_policy[protected_branches]=false' \
  -F 'deployment_branch_policy[custom_branch_policies]=true'
gh api -X POST repos/OWNER/REPO/environments/spike/deployment-branch-policies -f name=main
```

## Known gaps
- Actions are pinned by commit SHA (comment = release line); updating one is a manual, reviewed change. Pages deploys use the Wrangler version pinned in `apps/frontend`.
  - Checked again in M6-09 (2026-12-17, M6 plan decision 7): all 21 `uses:` lines in `.github/workflows/ci.yml` (16) and `deploy.yml` (5) name a full 40-character commit SHA, none uses a tag or branch, and there are no local or `docker://` actions. Wrangler is not installed ad hoc (no `npx`, `pnpm dlx` or global install): `deploy.yml` runs `pnpm install --frozen-lockfile` and then `pnpm exec wrangler`, so the version is the one in `pnpm-lock.yaml` (`wrangler@4.155.0`, from `apps/frontend/package.json`). Pinning was done in `4ec502b`; no workflow was changed. The item is closed.
- The deploy rebuilds the images, so they are not the ones CI built and started. The browser tests with mocked services run in CI without blocking.
- Frontend jobs depend on `apps/frontend` scripts (`lint`, `format:check`, `typecheck`, `test`, `build`, `check:api`) and the Docker jobs on `apps/api/Dockerfile` and `apps/worker/Dockerfile`, written by other streams.

## Workload Identity trust (Terraform: `infra/terraform/gcp_github_wif.tf`)
GitHub Actions gets Google credentials only through Workload Identity Federation (no key file). A token is accepted only if **all** of these hold (the provider's attribute condition, checked at token exchange; any mismatch is rejected):

| Claim | Required value |
|---|---|
| `repository_id` | `1074746051` (immutable, not secret) |
| `repository_owner_id` | `168983818` (immutable, not secret) |
| `repository` | `BarakTubul/KnowServe` |
| `ref` | `refs/heads/main` |
| `environment` | the project's `github_environment`: `spike` for `knowserve-m0-spike` |
| `sub` | `repo:BarakTubul/KnowServe:environment:<github_environment>` (spike: `...:environment:spike`) |
| `workflow_ref` | `BarakTubul/KnowServe/.github/workflows/deploy.yml@refs/heads/main` |

Issuer `https://token.actions.githubusercontent.com`; the audience is the provider default (the provider's resource URL, which `google-github-actions/auth` sets). `google.subject` is mapped from `sub`, and the one impersonation grant is `roles/iam.workloadIdentityUser` on `ks-github-deployer` for `principal://iam.googleapis.com/projects/<project number>/locations/global/workloadIdentityPools/github/subject/repo:BarakTubul/KnowServe:environment:<github_environment>`. It is a single subject, not a `principalSet`.

The deployer holds only: `run.developer` on `knowserve-api` and `knowserve-worker` (service scope), `artifactregistry.writer` on the `knowserve` repository, and `serviceAccountUser` on `ks-api-runtime` and `ks-worker-runtime`. No project-level role, no Secret Manager access, no IAM administration, no Owner or Editor.

`workflow_ref` is used instead of `job_workflow_ref`: GitHub documents `job_workflow_ref` only for jobs that call a reusable workflow, and says nothing about regular workflows, so it is not relied on. `workflow_ref` is documented for every workflow.

Limitations (honest scope): `workflow_ref` pins the top-level workflow file, not its content, so anyone who can merge to `main` can change what `deploy.yml` does (hence branch protection below). Someone approved to deploy can deploy any image, which can read the runtime accounts' secrets; the environment reviewer is the control. Repository admins can change environment rules. Claim names and values are UNVERIFIED until a real run.

## GitHub-side prerequisites (historical: the list used before the first deploy)
The environment and branch protection now exist (see Status at the top).
1. Settings, Environments, `spike`: required reviewer (you), **"Prevent self-review" OFF** (it is opt-in; if it is on and you are the only reviewer, every deployment waits forever because you cannot approve a run you started), deployment branches limited to `main`, no wildcard branch rules. Required reviewers are available on the Free plan for public repositories. **Create and protect the environment before the first dispatch:** a workflow that names an environment that does not exist creates it automatically with no protection rules.
2. Settings, Branches, rule for `main`: require a pull request, require the `ci-required` status check, block force pushes and deletion, include administrators if practical.
3. `.github/CODEOWNERS` exists (owner `@BarakTubul` for `.github/`, `infra/`, `docs/contracts/`, ADRs, migrations, `AGENTS.md`). Do not require code-owner review while you are the only maintainer (you cannot approve your own PR); enable it when a second maintainer joins.
4. Settings, Actions, General: workflow permissions read-only by default; require approval for workflows from outside collaborators and for fork pull requests.
5. Keep the `push: main` trigger of `deploy.yml` disabled; deploy by manual dispatch only.
6. Set the environment variables and secret listed above (`GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_SERVICE_ACCOUNT` from Terraform's outputs, ...).
7. Apply the Terraform environment rename (`github_environment = "spike"`) **before** the first dispatch; until then the cloud still trusts `production` and the `spike` environment cannot authenticate.

## Verifying the claims at the first real run
Before trusting the setup, confirm on the first approved run (and keep the negative checks):
1. **Positive:** run `deploy` with `mode=auth-check`; the `google-github-actions/auth` step succeeds from `main`, environment `spike`, `deploy.yml`, and the two denial checks pass.
2. **If it is rejected** ("credential is rejected by the attribute condition"): re-run with `debug_claims=true`, which runs a step before the auth step that requests an ID token from `ACTIONS_ID_TOKEN_REQUEST_URL` (the job already has `id-token: write`), decodes it and prints only these claims: `sub`, `repository`, `repository_id`, `repository_owner_id`, `ref`, `environment`, `workflow_ref`, `job_workflow_ref`. Never print or log the token. Compare each value with the table, fix the Terraform in the matching claim, and remove the step.
3. **Negative:** a run from another branch, a job without the matching environment, and a different workflow file must all fail to authenticate (they fail at token exchange).
4. **Least privilege:** with the deployer identity, `gcloud secrets versions access` on any secret and any project-level change must be denied.
5. Record the evidence in `docs/milestones/M0/test-plan.md` (M0-AC08).

## Safe first-run procedure
1. Push `m0/integration` as a branch (account `BarakTubul`): CI runs on GitHub runners only; no secrets, no cloud. Fix any CI failure locally.
2. Open the PR to `main`, let `ci-required` pass, then enable branch protection (the required check name exists only after the first run) and merge.
3. Create the `spike` environment, its variables and the Pages-scoped secret; apply the Terraform rename (user).
4. Dispatch `deploy` with `target=spike`, `mode=auth-check`, `confirm=yes`; approve it as reviewer. It must pass.
5. Dispatch `mode=deploy`; approve; afterwards verify revisions, the Pages deployment and the endpoints. Rollback: route Cloud Run traffic to the previous revision; roll back the Pages deployment.
6. Record the evidence in `docs/milestones/M0/test-plan.md` (M0-AC07, AC08, AC12).

## Reusing this setup for a production project
Create GCP project `knowserve-prod` with its own state bucket, its own tfvars and backend file (git-ignored), `github_environment = "production"`, and a GitHub Environment `production` with the same variable names, a reviewer and `main`-only deployment. Add `production` to the `target` options of `deploy.yml`. Each project has its own Workload Identity pool, deployer, registry and Pages project, and uses separate Neon, QStash and Cloudflare resources.

### Sole-maintainer behaviour (verified against GitHub's documentation, not yet on GitHub)
- Environment approval: you may be the required reviewer and approve your own `workflow_dispatch` run as long as "Prevent self-review" is off. Each deploy still stops at the approval click.
- Pull request: a PR with the required `ci-required` check and zero required approvals merges without anyone else; admins are bound by the rule (`enforce_admins`).
