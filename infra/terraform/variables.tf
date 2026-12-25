############ Google Cloud ############

variable "project_id" {
  type        = string
  description = "GCP project id created by the user during bootstrap."
}

variable "region" {
  type        = string
  description = "Region for Cloud Run and Artifact Registry (approved: europe-west1). No default on purpose."
}

variable "api_image" {
  type        = string
  description = "API container image. Only the bootstrap value matters: deploys roll revisions outside Terraform (image is in ignore_changes)."
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "worker_image" {
  type        = string
  description = "Worker container image; same bootstrap/ignore_changes semantics as api_image."
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "log_level" {
  type        = string
  description = "Value of KS_LOG_LEVEL for both services."
  default     = "INFO"
}

variable "api_allowed_origins" {
  type        = list(string)
  description = "Browser origins for KS_API_ALLOWED_ORIGINS. Must be exactly the single https://<project>.pages.dev app origin (docs/contracts/proxy.md): the API sees that Origin because the Pages Function forwards it. Wildcards and non-https origins are rejected."

  validation {
    condition     = length(var.api_allowed_origins) == 1 && alltrue([for o in var.api_allowed_origins : startswith(o, "https://") && !strcontains(o, "*")])
    error_message = "api_allowed_origins must contain exactly one https:// origin and no wildcard."
  }
}

variable "qstash_url" {
  type        = string
  description = "Base URL of the QStash publish API for the chosen Upstash region, copied from the Upstash console (KS_QSTASH_URL). Not a secret."
}

variable "worker_public_url" {
  type        = string
  description = "The Worker's public https URL (KS_WORKER_PUBLIC_URL). Required: QStash deliveries are verified against it. Supplied explicitly because a Cloud Run service cannot reference its own URL; after the first apply, read the real URL from the console or the 'worker_url' output and set this."

  validation {
    condition     = startswith(var.worker_public_url, "https://")
    error_message = "worker_public_url must be an https:// URL."
  }
}

variable "enable_recovery_scheduler" {
  type        = bool
  description = "Optional scheduled outbox recovery (Cloud Scheduler job, ks-scheduler service account, Worker dispatcher env). Default false: M0 recovery is an admin-initiated manual retry. Enabling requires a user decision."
  default     = false
}

variable "scheduler_cron" {
  type        = string
  description = "Cron expression for the optional outbox dispatch Scheduler job. Required only when enable_recovery_scheduler is true; no cadence is recommended."
  default     = null

  validation {
    condition     = !var.enable_recovery_scheduler || var.scheduler_cron != null
    error_message = "scheduler_cron is required when enable_recovery_scheduler is true."
  }
}

variable "scheduler_time_zone" {
  type        = string
  description = "Time zone for the optional Scheduler cron. Required only when enable_recovery_scheduler is true."
  default     = null

  validation {
    condition     = !var.enable_recovery_scheduler || var.scheduler_time_zone != null
    error_message = "scheduler_time_zone is required when enable_recovery_scheduler is true."
  }
}

variable "dispatcher_oidc_audience" {
  type        = string
  description = "Audience of the Scheduler OIDC token and KS_DISPATCHER_OIDC_AUDIENCE. Required only when enable_recovery_scheduler is true (the Worker public https URL)."
  default     = null

  validation {
    condition     = !var.enable_recovery_scheduler || (var.dispatcher_oidc_audience != null && startswith(coalesce(var.dispatcher_oidc_audience, "x"), "https://"))
    error_message = "dispatcher_oidc_audience must be an https:// URL when enable_recovery_scheduler is true."
  }
}

variable "enable_spike_endpoints" {
  type        = bool
  description = "Mount the public spike test endpoints /v1/spike/{cookie,echo,stream} (KS_ENABLE_SPIKE_ENDPOINTS). They are reachable through the Pages proxy and /stream can hold a connection for up to 10 minutes, so enable only briefly for the M0 spike checks."
  default     = false
}

variable "enable_spike_job_ops" {
  type        = bool
  description = "Mount the spike-only operator job routes (/internal/spike/jobs) on the API (KS_ENABLE_SPIKE_JOB_OPS). Default false. Not public, not application auth (M1) or admin RBAC (M3)."
  default     = false
}

variable "enable_spike_failure_hooks" {
  type        = bool
  description = "Allow test-only failure hooks (skip_publish, always_fail job type) via KS_ENABLE_SPIKE_FAILURE_HOOKS. Requires enable_spike_job_ops. Only for the isolated spike environment."
  default     = false

  validation {
    condition     = !var.enable_spike_failure_hooks || var.enable_spike_job_ops
    error_message = "enable_spike_failure_hooks requires enable_spike_job_ops."
  }
}

variable "spike_token_creator_emails" {
  type        = list(string)
  description = "Google accounts (plain emails) allowed to impersonate the spike operator service account to mint ID tokens for the job routes. Supply in the git-ignored terraform.tfvars; do not commit real addresses. The API allow-list (KS_SPIKE_OPERATOR_EMAILS) is the operator service account itself, never these human accounts."
  default     = []

  validation {
    condition     = !var.enable_spike_job_ops || length(var.spike_token_creator_emails) > 0
    error_message = "spike_token_creator_emails must be non-empty when enable_spike_job_ops is true."
  }
}

variable "firebase_project_id" {
  type        = string
  description = "Firebase project id (KS_FIREBASE_PROJECT_ID, the audience of verified ID tokens). Not a secret. The permanent production project is knowserve-m0-spike (OPEN-26 D3). Required by the API when KS_ENV=production."

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.firebase_project_id))
    error_message = "firebase_project_id must look like a Firebase/GCP project id (6-30 chars, lower-case letters, digits, dashes)."
  }
}

variable "r2_endpoint" {
  type        = string
  description = "S3 endpoint of the Cloudflare R2 account for the document object store (KS_R2_ENDPOINT), https://<account_id>.r2.cloudflarestorage.com. No bucket in the URL, no trailing slash. Not a secret."

  validation {
    condition     = can(regex("^https://[a-z0-9-]+\\.r2\\.cloudflarestorage\\.com$", var.r2_endpoint))
    error_message = "r2_endpoint must look like https://<account_id>.r2.cloudflarestorage.com (no path, no trailing slash)."
  }
}

variable "r2_bucket" {
  type        = string
  description = "Name of the private R2 bucket created by hand (KS_R2_BUCKET, Q10). Not a secret."

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", var.r2_bucket))
    error_message = "r2_bucket must be a valid R2 bucket name (3-63 chars, lower-case letters, digits, dashes)."
  }
}

variable "api_m1_settings" {
  type        = map(string)
  description = "Optional non-secret M1 settings for the API, as KEY = \"value\". Leave empty to keep the application defaults (docs/contracts/config-and-deploy.md). Only the keys in the allow-list are accepted; secrets can never be set here."
  default     = {}

  validation {
    condition = alltrue([for k in keys(var.api_m1_settings) : contains([
      "KS_SESSION_COOKIE_NAME", "KS_SESSION_TTL_SECONDS", "KS_AUTH_MAX_AGE_SECONDS",
      "KS_DEMO_RETENTION_SECONDS", "KS_DEMO_START_LIMIT", "KS_DEMO_START_WINDOW_SECONDS",
      "KS_QUOTA_DEMO_DAILY", "KS_QUOTA_REGISTERED_DAILY", "KS_QUOTA_ADMIN_DAILY",
      "KS_AI_GLOBAL_DAILY_QUOTA", "KS_AI_KILL_SWITCH",
    ], k)])
    error_message = "api_m1_settings accepts only the documented non-secret M1 keys (see variables.tf)."
  }
}

variable "worker_m1_settings" {
  type        = map(string)
  description = "Optional non-secret M1 settings for the Worker (Demo cleanup). Leave empty to keep the application defaults."
  default     = {}

  validation {
    condition     = alltrue([for k in keys(var.worker_m1_settings) : contains(["KS_DEMO_RETENTION_SECONDS", "KS_DEMO_CLEANUP_BATCH_SIZE"], k)])
    error_message = "worker_m1_settings accepts only KS_DEMO_RETENTION_SECONDS and KS_DEMO_CLEANUP_BATCH_SIZE."
  }
}

############ M3 Admin upload and ingestion (OPEN-31) ############

variable "uploads_enabled" {
  type        = bool
  description = "KS_UPLOADS_ENABLED on the API (D14). When false, upload, replace and ZIP preview/confirm answer 503 UPLOADS_DISABLED; reads, access changes, delete and retry keep working and running jobs continue. Default true (the application default)."
  default     = true
}

variable "api_m3_settings" {
  type        = map(string)
  description = "Optional non-secret M3 settings for the API, as KEY = \"value\" (upload limits, SSE timing). Leave empty to keep the OPEN-31 D1 defaults compiled into the application. Allow-listed; a secret key name or KS_UPLOADS_ENABLED (use uploads_enabled) fails validation. A changed limit needs the Owner's approval (OPEN-31)."
  default     = {}

  validation {
    condition = alltrue([for k in keys(var.api_m3_settings) : contains([
      "KS_UPLOAD_MAX_PDF_BYTES", "KS_UPLOAD_MAX_PDF_PAGES", "KS_UPLOAD_MAX_ZIP_BYTES",
      "KS_UPLOAD_MAX_ZIP_FILES", "KS_UPLOAD_MAX_ZIP_UNCOMPRESSED_BYTES", "KS_UPLOAD_MAX_ZIP_RATIO",
      "KS_UPLOAD_MAX_MANIFEST_BYTES", "KS_UPLOAD_MAX_IN_FLIGHT", "KS_UPLOAD_MAX_PER_DAY",
      "KS_SSE_KEEPALIVE_SECONDS", "KS_SSE_MAX_SECONDS",
    ], k)])
    error_message = "api_m3_settings accepts only the documented non-secret M3 API keys (see variables.tf)."
  }

  # Every allow-listed API key is a positive whole number (bytes, counts, seconds, ratio).
  validation {
    condition     = alltrue([for k, v in var.api_m3_settings : can(regex("^[1-9][0-9]*$", v))])
    error_message = "Every api_m3_settings value must be a positive whole number (no units, no quotes inside the value)."
  }

  # Mirrors the application guard: the compressed ZIP limit must not exceed the uncompressed total.
  validation {
    condition     = try(tonumber(lookup(var.api_m3_settings, "KS_UPLOAD_MAX_ZIP_BYTES", "26214400")) <= tonumber(lookup(var.api_m3_settings, "KS_UPLOAD_MAX_ZIP_UNCOMPRESSED_BYTES", "104857600")), false)
    error_message = "KS_UPLOAD_MAX_ZIP_BYTES (default 26214400) must not exceed KS_UPLOAD_MAX_ZIP_UNCOMPRESSED_BYTES (default 104857600)."
  }
}

variable "worker_m3_settings" {
  type        = map(string)
  description = "Optional non-secret M3 settings for the Worker (page cap, chunking, embedding, extraction timeout, job timing), as KEY = \"value\". Leave empty to keep the application defaults. KS_EMBEDDING_PROVIDER is deliberately not accepted: it is fixed to openai in gcp_cloud_run.tf. The application's own guards are mirrored where cheap (overlap below size, 1536 dimensions). Since M3-00a the handler timeout need not stay below the lease (the lease heartbeat keeps a long job claimed), so no such rule exists. Application defaults after M3-00b: KS_JOB_HANDLER_TIMEOUT_SECONDS 240, KS_PDF_EXTRACTION_TIMEOUT_SECONDS 120."
  default     = {}

  validation {
    condition = alltrue([for k in keys(var.worker_m3_settings) : contains([
      "KS_UPLOAD_MAX_PDF_PAGES", "KS_CHUNK_SIZE_TOKENS", "KS_CHUNK_OVERLAP_TOKENS",
      "KS_EMBEDDING_MODEL", "KS_EMBEDDING_DIMENSIONS", "KS_EMBEDDING_BATCH_SIZE",
      "KS_EMBEDDING_TIMEOUT_SECONDS", "KS_PDF_EXTRACTION_TIMEOUT_SECONDS",
      "KS_JOB_HANDLER_TIMEOUT_SECONDS", "KS_JOB_LEASE_SECONDS",
    ], k)])
    error_message = "worker_m3_settings accepts only the documented non-secret M3 Worker keys (see variables.tf); KS_EMBEDDING_PROVIDER cannot be set here."
  }

  # Value types. Integer keys are positive whole numbers, the overlap may be 0, the embedding
  # timeout may be fractional, and the model is a plain identifier.
  validation {
    condition = alltrue([
      for k, v in var.worker_m3_settings : (
        k == "KS_EMBEDDING_MODEL" ? can(regex("^[A-Za-z0-9._:-]+$", v)) :
        k == "KS_EMBEDDING_TIMEOUT_SECONDS" ? (can(regex("^[0-9]+(\\.[0-9]+)?$", v)) && try(tonumber(v) > 0, false)) :
        k == "KS_CHUNK_OVERLAP_TOKENS" ? can(regex("^[0-9]+$", v)) :
        can(regex("^[1-9][0-9]*$", v))
      )
    ])
    error_message = "worker_m3_settings values must be numbers of the right kind: positive whole numbers, KS_CHUNK_OVERLAP_TOKENS a whole number from 0, KS_EMBEDDING_TIMEOUT_SECONDS a positive number, KS_EMBEDDING_MODEL an identifier."
  }

  validation {
    condition     = try(tonumber(lookup(var.worker_m3_settings, "KS_CHUNK_OVERLAP_TOKENS", "64")) < tonumber(lookup(var.worker_m3_settings, "KS_CHUNK_SIZE_TOKENS", "512")), false)
    error_message = "KS_CHUNK_OVERLAP_TOKENS (default 64) must be a number below KS_CHUNK_SIZE_TOKENS (default 512)."
  }

  validation {
    condition     = try(tonumber(lookup(var.worker_m3_settings, "KS_EMBEDDING_DIMENSIONS", "1536")) == 1536, false)
    error_message = "KS_EMBEDDING_DIMENSIONS must be 1536, the width of document_chunks.embedding; another width needs a new migration."
  }
}

# Worker sizing (OPEN-31 D2), decided from the M3-00b measurements (docs/milestones/M3/measurements.md):
#   * concurrency 1 (the default below): the Cloud Run default of 80 would put up to 10 in-flight
#     jobs on one 512 MiB instance. This lowers a limit and costs nothing extra.
#   * memory stays 512 MiB and the request timeout stays 300 s: both are left null (unmanaged).
#   * CPU stays unmanaged (one vCPU is enough, extraction is single-threaded).
# The first real large-document run on Cloud Run (M3-AC23) must confirm memory and time before
# anything else changes. null leaves an attribute unmanaged, so the platform default applies.

variable "worker_memory" {
  type        = string
  description = "Worker memory limit, for example \"1Gi\". Default null: unmanaged, the Cloud Run default 512Mi applies. Set only from the M3-00b measurements (D2); applying needs the Owner's separate approval."
  default     = null

  validation {
    condition     = var.worker_memory == null || can(regex("^[1-9][0-9]*(Mi|Gi)$", coalesce(var.worker_memory, "x")))
    error_message = "worker_memory must look like 512Mi or 1Gi."
  }
}

variable "worker_cpu" {
  type        = string
  description = "Worker CPU limit, for example \"1\" or \"2\". Default null: unmanaged (the Cloud Run default applies). Cloud Run allows more than 512Mi only with enough CPU; check the Cloud Run limits before setting it together with worker_memory. Set only from the M3-00b measurements (D2)."
  default     = null

  validation {
    condition     = var.worker_cpu == null || can(regex("^[1-9][0-9]*$", coalesce(var.worker_cpu, "x")))
    error_message = "worker_cpu must be a whole number of CPUs such as 1 or 2."
  }
}

variable "worker_concurrency" {
  type        = number
  description = "Maximum concurrent requests per Worker instance (max_instance_request_concurrency). Default 1 (OPEN-31 D2, from the M3-00b measurements): one ingestion job per 512 MiB instance. With max_instance_count 2, at most two jobs run at once; further deliveries wait or are rejected by Cloud Run and QStash retries them (a rejected delivery uses no processing attempt). Set null to leave it unmanaged (Cloud Run default 80)."
  default     = 1

  validation {
    condition     = var.worker_concurrency == null || (coalesce(var.worker_concurrency, 1) >= 1 && coalesce(var.worker_concurrency, 1) <= 1000 && floor(coalesce(var.worker_concurrency, 1)) == coalesce(var.worker_concurrency, 1))
    error_message = "worker_concurrency must be a whole number from 1 to 1000."
  }
}

variable "worker_request_timeout_seconds" {
  type        = number
  description = "Cloud Run request timeout of the Worker in seconds. Default null: unmanaged (300 s), which the M3-00b measurements keep (D2). It must stay above KS_JOB_HANDLER_TIMEOUT_SECONDS (application default 240; see worker_m3_settings)."
  default     = null

  validation {
    condition     = var.worker_request_timeout_seconds == null || (coalesce(var.worker_request_timeout_seconds, 1) >= 1 && coalesce(var.worker_request_timeout_seconds, 1) <= 3600 && floor(coalesce(var.worker_request_timeout_seconds, 1)) == coalesce(var.worker_request_timeout_seconds, 1))
    error_message = "worker_request_timeout_seconds must be a whole number from 1 to 3600."
  }

  # Also checked while this variable is null: the effective timeout is then the Cloud Run default
  # of 300 s (documented in docs/milestones/M3/plan.md, section 6), so raising the handler timeout
  # in worker_m3_settings to 300 or more requires setting this variable too.
  validation {
    condition     = coalesce(var.worker_request_timeout_seconds, 300) > try(tonumber(lookup(var.worker_m3_settings, "KS_JOB_HANDLER_TIMEOUT_SECONDS", "240")), 240)
    error_message = "The Worker request timeout (this variable, or the Cloud Run default of 300 s while it is null) must exceed KS_JOB_HANDLER_TIMEOUT_SECONDS (application default 240), or Cloud Run cuts the request before the handler's own timeout."
  }
}

############ M4 chat and retrieval (M4-09) ############

variable "chat_secrets_bound" {
  type        = bool
  description = "Stage 2 of M4-09. When true, the API revision gets KS_OPENROUTER_API_KEY and KS_OPENAI_API_KEY as secret references (version latest) and the non-secret chat settings. Default false: no change to the API revision. Set it to true only after the secret openrouter-api-key has an ENABLED version (and openai-api-key still has one), because a Cloud Run revision that references a secret without an enabled version fails to start. Stage 1 (the container and the API's read access) needs no flag."
  default     = false
}

variable "api_m4_settings" {
  type        = map(string)
  description = "Optional overrides of the non-secret M4 chat settings for the API, as KEY = \"value\". Used only when chat_secrets_bound is true. Defaults are in gcp_cloud_run.tf (api_m4_defaults) and equal docs/contracts/config-and-deploy.md. Allow-listed. The providers cannot be set here, and a changed model, price, budget or threshold needs the Owner's approval (ADR 0013, ADR 0014, ADR 0015)."
  default     = {}

  validation {
    condition = alltrue([for k in keys(var.api_m4_settings) : contains([
      "KS_CHAT_MODEL", "KS_CHAT_REASONING_EFFORT", "KS_CHAT_CONVERSATIONAL_REASONING_EFFORT",
      "KS_CHAT_MAX_OUTPUT_TOKENS",
      "KS_CHAT_MAX_QUESTION_CHARS", "KS_CHAT_HISTORY_MESSAGES", "KS_CHAT_MAX_STREAM_SECONDS",
      "KS_CHAT_FIRST_TOKEN_TIMEOUT_SECONDS", "KS_CHAT_KEEPALIVE_SECONDS", "KS_CHAT_REVALIDATE_SECONDS",
      "KS_CHAT_MAX_IN_FLIGHT_GLOBAL", "KS_CHAT_LEASE_GRACE_SECONDS", "KS_RETRIEVAL_TOP_K",
      "KS_RETRIEVAL_MIN_SIMILARITY", "KS_AI_DAILY_BUDGET_USD", "KS_CHAT_PRICE_INPUT_USD_PER_MTOK",
      "KS_CHAT_PRICE_OUTPUT_USD_PER_MTOK", "KS_EMBEDDING_MODEL", "KS_EMBEDDING_DIMENSIONS",
      "KS_EMBEDDING_TIMEOUT_SECONDS",
    ], k)])
    error_message = "api_m4_settings accepts only the documented non-secret M4 chat keys (see variables.tf); providers and secrets cannot be set here."
  }

  validation {
    condition     = try(tonumber(lookup(var.api_m4_settings, "KS_EMBEDDING_DIMENSIONS", "1536")) == 1536, false)
    error_message = "KS_EMBEDDING_DIMENSIONS must be 1536, the width of document_chunks.embedding."
  }

  # Mirrors the application guard: the three timing values must each be below the stream cap.
  validation {
    condition = (
      try(tonumber(lookup(var.api_m4_settings, "KS_CHAT_FIRST_TOKEN_TIMEOUT_SECONDS", "20")) < tonumber(lookup(var.api_m4_settings, "KS_CHAT_MAX_STREAM_SECONDS", "90")), false) &&
      try(tonumber(lookup(var.api_m4_settings, "KS_CHAT_KEEPALIVE_SECONDS", "15")) < tonumber(lookup(var.api_m4_settings, "KS_CHAT_MAX_STREAM_SECONDS", "90")), false) &&
      try(tonumber(lookup(var.api_m4_settings, "KS_CHAT_REVALIDATE_SECONDS", "3")) < tonumber(lookup(var.api_m4_settings, "KS_CHAT_MAX_STREAM_SECONDS", "90")), false)
    )
    error_message = "KS_CHAT_FIRST_TOKEN_TIMEOUT_SECONDS (default 20), KS_CHAT_KEEPALIVE_SECONDS (15) and KS_CHAT_REVALIDATE_SECONDS (3) must each be below KS_CHAT_MAX_STREAM_SECONDS (default 90)."
  }

  validation {
    condition     = try(tonumber(lookup(var.api_m4_settings, "KS_CHAT_MAX_STREAM_SECONDS", "90")) < 300, false)
    error_message = "KS_CHAT_MAX_STREAM_SECONDS must stay under the Cloud Run request timeout (300 s default) and the proxy limit."
  }
}

# Monitoring (MON-06, M3-AC24). Off by default: no new always-on resource.

variable "enable_m3_alerts" {
  type        = bool
  description = "Create two log-based metrics (application ERROR logs of knowserve-worker and knowserve-api), two alert policies on them and one email notification channel (MON-06, M3-AC24). Default false: nothing is created. Needs alert_email. Stuck outbox rows are derived states in the database and are not logged, so they are not covered (see docs/architecture/infrastructure.md)."
  default     = false
}

variable "enable_m4_chat_alerts" {
  type        = bool
  description = "Create the log-based metric knowserve_chat_model_failures and one alert policy that emails when at least 3 chat answers fail in the model phase within 15 minutes (MON-06, M4; see gcp_monitoring_m4.tf and docs/backend/monitoring.md). Default false: nothing is created. Needs alert_email; shares the M3 email channel."
  default     = false
}

variable "enable_api_uptime_check" {
  type        = bool
  description = "Create a Cloud Monitoring uptime check on the API's /health/live (every 5 minutes, 3 regions) and an alert policy that emails when it fails in more than one region (M4 follow-up, see gcp_monitoring_uptime.tf). Default false: nothing is created. Needs alert_email; shares the M3 email channel."
  default     = false
}

variable "alert_email" {
  type        = string
  description = "Address that receives the M3 alerts, the M4 chat-failure alert and the API uptime alert. Required when enable_m3_alerts, enable_m4_chat_alerts or enable_api_uptime_check is true. Put it only in the git-ignored terraform.tfvars."
  default     = null
  sensitive   = true

  validation {
    condition     = !(var.enable_m3_alerts || var.enable_m4_chat_alerts || var.enable_api_uptime_check) || (var.alert_email != null && can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", coalesce(var.alert_email, "x"))))
    error_message = "alert_email must be a valid address when enable_m3_alerts, enable_m4_chat_alerts or enable_api_uptime_check is true."
  }
}

variable "enable_admin_seed_job" {
  type        = bool
  description = "Create the Cloud Run job knowserve-admin-seed that runs the idempotent Admin provisioning command (python -m knowserve_api.admin_seed) with the runtime (DML-only) service account and the `database-url` secret. Default false: enable only for the Owner-run provisioning (D4), then set back to false and apply. KS_ADMIN_FIREBASE_UID / KS_ADMIN_EMAIL are never stored in Terraform; the Owner passes them when executing the job."
  default     = false
}

variable "github_repository" {
  type        = string
  description = "GitHub repository (owner/name) trusted by Workload Identity Federation."

  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repository))
    error_message = "github_repository must look like OWNER/NAME."
  }
}

variable "github_environment" {
  type        = string
  description = "Name of the GitHub Environment whose jobs may authenticate to this project (WIF condition and subject). Use `spike` for the M0 spike project and `production` for the future production project, so each GCP project trusts exactly one environment. Changing it updates the provider condition and replaces the impersonation binding; apply it before the first deploy that uses the new name."
  default     = "production"

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{0,38}$", var.github_environment))
    error_message = "github_environment must be lower-case letters, digits and dashes (it is part of the OIDC subject)."
  }
}

variable "github_repository_id" {
  type        = string
  description = "Immutable numeric GitHub repository ID (not secret): `gh api repos/OWNER/NAME --jq .id`. Required by the WIF condition so a renamed or recreated repo with the same name cannot deploy."

  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_id))
    error_message = "github_repository_id must be a number."
  }
}

variable "github_repository_owner_id" {
  type        = string
  description = "Immutable numeric GitHub owner (user or organization) ID (not secret): `gh api repos/OWNER/NAME --jq .owner.id`."

  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_owner_id))
    error_message = "github_repository_owner_id must be a number."
  }
}

############ Cloudflare ############

variable "cloudflare_account_id" {
  type        = string
  description = "Cloudflare account id."
}

variable "pages_project_name" {
  type        = string
  description = "Cloudflare Pages project name."
}

variable "pages_production_branch" {
  type        = string
  description = "Production branch name recorded on the Pages project."
}

variable "api_origin" {
  type        = string
  description = "Cloud Run API URL (https, no trailing slash) injected as the plain Pages variable API_ORIGIN for the production deployment. Known only after the first apply (see output api_url): apply once, then set it and apply again."

  validation {
    condition     = startswith(var.api_origin, "https://") && !endswith(var.api_origin, "/")
    error_message = "api_origin must be an https:// URL without a trailing slash."
  }
}
