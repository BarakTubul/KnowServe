# M4-09 infrastructure apply runbook

Status: prepared, not run. Nothing here has been planned or applied, and no cloud command was run to write it. Every step below needs the Owner's separate approval (plan section 12.2). The commands are for the Owner to run with their own credentials. No agent runs them.

Scope: the Terraform change in `infra/terraform/` for M4-09. Related: `docs/milestones/M4/plan.md` (12.2 steps 3 to 7, 15, 16), `docs/contracts/config-and-deploy.md`, `docs/architecture/infrastructure.md`, and the M3 runbook it follows, `docs/milestones/M3/infra-apply-runbook.md`. Project `knowserve-m0-spike`, region `europe-west1`.

## What the change contains

| Item | Resource or setting | Stage |
|---|---|---|
| OpenRouter key | secret container `openrouter-api-key` (`secret_ids`), no version | 1 |
| API read access | `secretAccessor` for `ks-api-runtime` on `openrouter-api-key` and on the existing `openai-api-key` (`secret_readers`) | 1 |
| API secret bindings | `KS_OPENROUTER_API_KEY` and `KS_OPENAI_API_KEY`, version `latest` | 2, only with `chat_secrets_bound = true` |
| API non-secret settings | `KS_LLM_PROVIDER=openrouter`, `KS_EMBEDDING_PROVIDER=openai` (both fixed, never `fake`), and the defaults of `api_m4_defaults` (model, reasoning effort, token and time limits, retrieval, budget, prices, embedding model) | 2, same flag |
| Overrides | `api_m4_settings`, allow-listed, empty by default | 2 |
| Chat alert | not added (see below) | none |

The flag is `chat_secrets_bound`, default `false`. With the default, the API revision does not change at all: no env block is added, so Cloud Run creates no new revision. The Worker's bindings are untouched. Terraform creates no secret version.

The defaults in `api_m4_defaults` are copied from `docs/contracts/config-and-deploy.md`: model `openai/gpt-6-luna`, reasoning effort `none`, 700 output tokens, 2000 question characters, 6 history messages, stream cap 90 s, first token 20 s, keepalive 15 s, revalidate 3 s, 20 streams in flight, lease grace 30 s, top-k 5, minimum similarity 0.30 (the M4 value, ADR 0014 accepted 2026-12-08), daily budget 0.20 USD, prices 0.10 and 0.50 USD per million tokens, embedding `text-embedding-3-small`, 1536 dimensions, timeout 30 s. Terraform checks that the dimension is 1536, that the three timing values are below the stream cap, and that the cap is below 300 s. Any other override needs the Owner's approval.

### Chat alert

Not added. The existing `enable_m3_alerts` policy counts ERROR logs of `knowserve-api` for 5 minute windows, and chat runs in that service. **Correction (M4-EX5 audit, 2026-12-08):** the chat code logs provider, embedding and retrieval failures at WARNING (`chat model failed`, `chat retrieval failed`), so **those do not page**. Only internal chat failures log at ERROR and page: `chat runtime unavailable`, and the save, budget-settlement, usage-record and lease-release failures. A provider outage is therefore visible in the logs and in `ai_usage_events` outcomes, but raises no alert. Whether to add a chat failure-rate alert on the now-stable event names is an Owner decision, recorded in `../../backend/monitoring.md` (Known gaps). Budget, daily-quota and cost alerts stay manual (COST-04).

**Update (2026-12-14).** The Owner approved the chat-failure alert. It is added in `infra/terraform/gcp_monitoring_m4.tf` behind `enable_m4_chat_alerts` (default false), sharing the M3 email channel; the rule and its limits are in `../../backend/monitoring.md`. A read-only check on 2026-12-13 found **no alert policies at all** in production, so `enable_m3_alerts` is off as well. Turning both on is one apply with `enable_m3_alerts = true`, `enable_m4_chat_alerts = true` and `alert_email` in the git-ignored `terraform.tfvars`, and needs the Owner's approval of the plan.

## Preconditions

1. The Owner has reviewed the M4-09 diff and the independent review of secrets and IAM (plan section 11).
2. Plan section 12.2 steps 1 and 2 are done: the OpenRouter key exists with its limit and the prepaid credit, and the OpenAI project check is done.
3. `terraform.tfvars` keeps its current values. Both new variables have defaults, so no new required value exists.
4. The Owner has remote state access (`backend.hcl`, prefix `knowserve/spike`) and application default credentials. No JSON key is created.
5. `CLOUDFLARE_API_TOKEN` is set in the shell (or the Windows user environment) with **Cloudflare Pages: Edit** on the one account. Every plan reads the Pages project; without a valid token the plan stops with a 400 or 401 (seen 2026-12-13 with a token that had expired on 2026-11-30). The GitHub `production` environment has its own token secret, used by the deploy workflow's Pages step. The deploy's `auth-check` mode does not test it, and the Pages step runs after the Cloud Run rollout, so an expired GitHub token gives a partial deploy (new API, old frontend). Check both tokens' expiry before an apply or deploy.

## Step order (Owner only)

A Cloud Run revision that references a secret with no enabled version cannot start. So the container and the access go first, the value second, and the binding last.

| Step | Action | Effect | Rollback |
|---|---|---|---|
| 1 | Stage 1 plan, review against "Expected plan, stage 1" below. | Nothing changes. | None needed. |
| 2 | Separate approval, then apply the saved stage 1 plan. | Empty container `openrouter-api-key` and two accessor bindings for the API account. The API revision does not change. | See Rollback, stage 1. |
| 3 | Separate approval, then add the OpenRouter key as secret version 1 from standard input. | Version 1 exists. The value never enters Terraform state. | Disable the version. |
| 4 | Verify the version is `ENABLED`, and that `openai-api-key` still has an enabled version. | Evidence for step 5. | None needed. |
| 5 | Stage 2: set `chat_secrets_bound = true` in the git-ignored `terraform.tfvars`, plan, review against "Expected plan, stage 2", separate approval, apply. | New API revision with two secret references and the chat settings. The image does not change. Chat is still dark: it answers `AI_UNAVAILABLE` until migration `0005` seeds the state and the Owner enables it. | Set the flag back to `false` and apply, or return Cloud Run traffic to the previous revision. |
| 6 | Billing alerts and budget values (plan 12.2 step 6). | Manual. | None needed. |
| 7 | Migration `0005` and deploy through the existing workflow (`deploy.yml`: `auth-check`, then `deploy`; the migration job runs `0005` before the API rolls out). Each needs its own approval. | Not part of this change. Chat ships dark (state `disabled`). | See plan section 16. |

Do not run step 5 before step 4. Do not roll an M4 API image before step 5: the new settings and keys would be missing, and the application would refuse to build the OpenRouter client.

## Commands

Run from the repository root. After `terraform -chdir=infra/terraform init -backend-config=backend.hcl`.

Checks that need no cloud access (already run for this change):

```
terraform -chdir=infra/terraform fmt -check -recursive
terraform -chdir=infra/terraform init -backend=false -input=false
terraform -chdir=infra/terraform validate
python infra/terraform/check_no_secrets.py
```

Stage 1 (steps 1 and 2):

```
terraform -chdir=infra/terraform plan -out=m4-stage1.tfplan
terraform -chdir=infra/terraform show m4-stage1.tfplan
terraform -chdir=infra/terraform apply m4-stage1.tfplan
```

Secret version (step 3). Never put the key on the command line, in a file in the repository or in shell history. On Windows, do not paste it on standard input (`--data-file=-` then Enter, Ctrl+Z, Enter): that stores the key with a trailing line break, and the API does not trim keys, so every OpenRouter call would fail. The 2026-12-13 apply used this PowerShell form, which reads the key hidden, writes it without a line break to a temporary file outside the repository, adds the version and deletes the file:

```powershell
$s = Read-Host -AsSecureString "OpenRouter key"; $f = New-TemporaryFile; [IO.File]::WriteAllText($f.FullName, [System.Net.NetworkCredential]::new('', $s).Password); gcloud secrets versions add openrouter-api-key --project=knowserve-m0-spike --data-file="$($f.FullName)"; Remove-Item $f.FullName; Remove-Variable s
```

Check that the stored value has no trailing whitespace. This prints a length and a boolean, never the key:

```powershell
$v = gcloud secrets versions access 1 --secret=openrouter-api-key --project=knowserve-m0-spike; "length=$($v.Length) trailing_whitespace=$($v -match '\s$')"; Remove-Variable v
```

Verify (step 4). These show states, not values:

```
gcloud secrets versions list openrouter-api-key --project=knowserve-m0-spike
gcloud secrets versions list openai-api-key --project=knowserve-m0-spike
gcloud secrets get-iam-policy openrouter-api-key --project=knowserve-m0-spike
gcloud secrets get-iam-policy openai-api-key --project=knowserve-m0-spike
```

Stage 2 (step 5) must be applied before the M4 deploy. The M4 API refuses to start in production without both chat keys (EX3 finding R5), so deploying the M4 image before stage 2 would leave the new revision failing its startup check while the old one keeps serving. Add this line to `infra/terraform/terraform.tfvars` first (git-ignored):

```
chat_secrets_bound = true
```

```
terraform -chdir=infra/terraform plan -out=m4-stage2.tfplan
terraform -chdir=infra/terraform show m4-stage2.tfplan
terraform -chdir=infra/terraform apply m4-stage2.tfplan
```

Saved plans can contain resolved values and are git-ignored. Delete them after the apply.

## Expected plan, stage 1 (flag at its default)

3 to add, 0 to change, 0 to destroy:

- `google_secret_manager_secret.secrets["openrouter-api-key"]`
- `google_secret_manager_secret_iam_member.api_access["openrouter-api-key"]`
- `google_secret_manager_secret_iam_member.api_access["openai-api-key"]`

Expected not to appear: any change to `google_cloud_run_v2_service.api` or `.worker`, any `google_secret_manager_secret_version`, any binding of `ks-worker-runtime` on `openrouter-api-key`, any change to the existing `worker_access["openai-api-key"]`. The output `secret_ids` gains one entry.

Stop and do not apply if the plan shows a destroy or replace of anything, any secret value, any change to the API service, or a different count. A plan that shows other drift from earlier work is a reason to stop and look, not to apply.

## Expected plan, stage 2 (`chat_secrets_bound = true`, after steps 2 to 4)

0 to add, 1 to change, 0 to destroy:

- `google_cloud_run_v2_service.api`, in place: `KS_OPENROUTER_API_KEY` and `KS_OPENAI_API_KEY` added as secret references (`latest`) to `openrouter-api-key` and `openai-api-key`. Plain env added: `KS_LLM_PROVIDER=openrouter`, `KS_EMBEDDING_PROVIDER=openai`, and the 19 keys of `api_m4_defaults` (or their overrides).

Existing env blocks may appear reordered inside the same update. That is cosmetic.

Stop and do not apply if the plan shows:

- any destroy or replace
- a change to the Worker, a secret container, or any existing API env value
- `KS_LLM_PROVIDER` or `KS_EMBEDDING_PROVIDER` with any other value
- a secret value or a `google_secret_manager_secret_version`
- a model, price, budget or threshold that differs from the contract defaults without an Owner-approved change

Do not apply stage 2 if step 4 did not show an `ENABLED` version for both secrets.

## Cost

- Secret Manager: one more container and one version. Pricing is unverified here; expected to be negligible.
- Cloud Run: one new API revision at stage 2, no fixed cost. Scale to zero stays.
- Provider spend starts only when chat is enabled. It is bounded by the 0.20 USD daily budget, the quotas, the prepaid OpenRouter credit (10 USD with automatic top-up off, accepted by the Owner as the provider-side ceiling for M4-AC35 on 2026-12-12) and the OpenAI project budget (plan section 13).

## Rollback

Terraform changes for M4-09 are reversible by a further plan. Each step needs the Owner's approval.

- Stage 2: set `chat_secrets_bound = false` and apply (the API loses the references and the settings). For an immediate effect, return Cloud Run traffic to the previous revision first, as in `docs/architecture/rollback.md`.
- Secret version: `gcloud secrets versions disable 1 --secret=openrouter-api-key --project=knowserve-m0-spike`. A disabled version can be re-enabled. Do not delete versions before M4 is accepted. If the API still references the secret, disabling the version makes the next revision fail to start, so unbind first.
- Stage 1, safe form: edit only the reader entries. Set `"openai-api-key"` back to `{ api = false, worker = true }` to return to the Worker-only state, and remove the `openrouter-api-key` reader entry if wanted. Keep `openrouter-api-key` in `secret_ids`. Plan, and stop if the plan shows a destroy of a `google_secret_manager_secret`.
- Warning: a plain `git revert` of the M4-09 commit removes `openrouter-api-key` from `secret_ids`. Once the container holds a version, the next plan would destroy it and the version. Keys cannot be read back from OpenRouter, so a new key would be needed. Remove only references and keep the id.
- Stop chat without Terraform: set AI Chat to `disabled` on the Admin screen, or use the emergency override `KS_AI_KILL_SWITCH=true` (plan section 16). The override creates drift that the next plan shows.

## Open points for the Owner

- Whether the 19 plain settings should be pinned in Terraform at all, or left to the application defaults with only the two providers set. They are pinned here so that production values are visible in one place and a changed default in code does not silently change production. The cost is that a later change to a default needs a matching Terraform edit.
- The chat-specific alert is added (see "Chat alert" above) and is off until the Owner applies it.
- UNVERIFIED until the first real plan: the exact counts above, and that the provider reports no drift on the API service from unrelated earlier changes.
