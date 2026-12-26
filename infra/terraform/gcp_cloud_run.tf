locals {
  # M4 (M4-09 stage 2): the two chat secrets are bound only when chat_secrets_bound is true, which
  # must wait until both secret versions exist and are ENABLED (docs/milestones/M4/infra-apply-runbook.md).
  api_secret_env = concat(
    ["database-url", "qstash-token", "proxy-shared-secret", "r2-access-key-id", "r2-secret-access-key", "ip-hash-pepper"],
    var.chat_secrets_bound ? ["openrouter-api-key", "openai-api-key"] : [],
  )

  # M4 non-secret chat settings (docs/contracts/config-and-deploy.md), applied only with
  # chat_secrets_bound. The defaults are the contract defaults; api_m4_settings may override the
  # allow-listed tunables. The two providers are fixed on purpose: the fake providers are refused
  # in production by the application and must not be selectable through Terraform.
  api_m4_defaults = {
    KS_CHAT_MODEL                           = "openai/gpt-6-luna"
    KS_CHAT_REASONING_EFFORT                = "none"
    KS_CHAT_CONVERSATIONAL_REASONING_EFFORT = "none"
    KS_CHAT_MAX_OUTPUT_TOKENS               = "700"
    KS_CHAT_MAX_QUESTION_CHARS              = "2000"
    KS_CHAT_HISTORY_MESSAGES                = "6"
    KS_CHAT_MAX_STREAM_SECONDS              = "90"
    KS_CHAT_FIRST_TOKEN_TIMEOUT_SECONDS     = "20"
    KS_CHAT_KEEPALIVE_SECONDS               = "15"
    KS_CHAT_REVALIDATE_SECONDS              = "3"
    KS_CHAT_MAX_IN_FLIGHT_GLOBAL            = "20"
    KS_CHAT_LEASE_GRACE_SECONDS             = "30"
    KS_RETRIEVAL_TOP_K                      = "5"
    KS_RETRIEVAL_MIN_SIMILARITY             = "0.30"
    KS_AI_DAILY_BUDGET_USD                  = "0.20"
    KS_CHAT_PRICE_INPUT_USD_PER_MTOK        = "0.10"
    KS_CHAT_PRICE_OUTPUT_USD_PER_MTOK       = "0.50"
    KS_EMBEDDING_MODEL                      = "text-embedding-3-small"
    KS_EMBEDDING_DIMENSIONS                 = "1536"
    KS_EMBEDDING_TIMEOUT_SECONDS            = "30"
  }
  api_chat_env = var.chat_secrets_bound ? merge(
    local.api_m4_defaults,
    var.api_m4_settings,
    {
      KS_LLM_PROVIDER       = "openrouter"
      KS_EMBEDDING_PROVIDER = "openai"
    },
  ) : {}
  # M3: the Worker gets its own R2 token (read only in M3; Object Read & Write since M5, for the lifecycle sweep) (same KS_R2_* names, different secrets) and the
  # OpenAI key. It never references r2-access-key-id / r2-secret-access-key (the API's read, write
  # and delete token), and the API never references the three M3 Worker secrets.
  worker_secret_env = [
    "database-url", "qstash-token", "qstash-current-signing-key", "qstash-next-signing-key",
    "r2-worker-access-key-id", "r2-worker-secret-access-key", "openai-api-key",
  ]

  # Secret id -> environment variable name (names fixed by docs/contracts/config-and-deploy.md).
  secret_env_names = {
    "database-url"                = "KS_DATABASE_URL"
    "qstash-token"                = "KS_QSTASH_TOKEN"
    "qstash-current-signing-key"  = "KS_QSTASH_CURRENT_SIGNING_KEY"
    "qstash-next-signing-key"     = "KS_QSTASH_NEXT_SIGNING_KEY"
    "proxy-shared-secret"         = "KS_PROXY_SHARED_SECRET"
    "r2-access-key-id"            = "KS_R2_ACCESS_KEY_ID"
    "r2-secret-access-key"        = "KS_R2_SECRET_ACCESS_KEY"
    "ip-hash-pepper"              = "KS_IP_HASH_PEPPER"
    "r2-worker-access-key-id"     = "KS_R2_ACCESS_KEY_ID"
    "r2-worker-secret-access-key" = "KS_R2_SECRET_ACCESS_KEY"
    "openai-api-key"              = "KS_OPENAI_API_KEY"
    "openrouter-api-key"          = "KS_OPENROUTER_API_KEY"
  }
}

resource "google_cloud_run_v2_service" "api" {
  project  = var.project_id
  name     = "knowserve-api"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.api.email

    # Cost cap: scale to zero, at most 2 instances.
    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }

    containers {
      # Bootstrap image only; the deploy workflow rolls real revisions.
      image = var.api_image

      env {
        name  = "KS_ENV"
        value = "production"
      }
      env {
        name  = "KS_LOG_LEVEL"
        value = var.log_level
      }
      env {
        name  = "KS_API_ALLOWED_ORIGINS"
        value = join(",", var.api_allowed_origins)
      }
      env {
        name  = "KS_ENABLE_SPIKE_ENDPOINTS"
        value = var.enable_spike_endpoints ? "true" : "false"
      }
      env {
        name  = "KS_QSTASH_URL"
        value = var.qstash_url
      }
      env {
        name  = "KS_WORKER_PUBLIC_URL"
        value = var.worker_public_url
      }
      # M1 authentication: the audience of verified Firebase ID tokens (public, not a secret).
      env {
        name  = "KS_FIREBASE_PROJECT_ID"
        value = var.firebase_project_id
      }
      # M2 document object store (docs/contracts/config-and-deploy.md): Cloudflare R2 over the S3 API.
      # The credentials and the pepper arrive as secret references below; endpoint and bucket are not secrets.
      env {
        name  = "KS_OBJECT_STORE"
        value = "r2"
      }
      env {
        name  = "KS_R2_ENDPOINT"
        value = var.r2_endpoint
      }
      env {
        name  = "KS_R2_BUCKET"
        value = var.r2_bucket
      }
      # Optional non-secret M1 overrides; empty map = application defaults.
      dynamic "env" {
        for_each = var.api_m1_settings
        content {
          name  = env.key
          value = env.value
        }
      }

      # M3 (OPEN-31 D14): stop switch for new uploads. Changing it needs a Terraform apply (or
      # `gcloud run services update --update-env-vars`, which Terraform would then report as drift).
      env {
        name  = "KS_UPLOADS_ENABLED"
        value = var.uploads_enabled ? "true" : "false"
      }
      # Optional non-secret M3 overrides (upload limits, SSE timing); empty map = the OPEN-31 D1
      # defaults compiled into the application.
      dynamic "env" {
        for_each = var.api_m3_settings
        content {
          name  = env.key
          value = env.value
        }
      }

      # M4 chat settings (non-secret). Empty unless chat_secrets_bound, so the default plan does
      # not change the API revision.
      dynamic "env" {
        for_each = local.api_chat_env
        content {
          name  = env.key
          value = env.value
        }
      }

      # Spike operator job surface: plain non-secret settings, only when enabled.
      dynamic "env" {
        for_each = var.enable_spike_job_ops ? {
          KS_ENABLE_SPIKE_JOB_OPS  = "true"
          KS_SPIKE_OPERATOR_EMAILS = google_service_account.spike_operator[0].email
          KS_SPIKE_OIDC_AUDIENCE   = var.api_origin
        } : {}
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = var.enable_spike_failure_hooks ? { KS_ENABLE_SPIKE_FAILURE_HOOKS = "true" } : {}
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.api_secret_env
        content {
          name = local.secret_env_names[env.value]
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.secrets[env.value].secret_id
              version = "latest"
            }
          }
        }
      }

      # Cold starts (M4 follow-up, Owner decision 2026-12-15): the default probe checks every 10 s,
      # so a ready instance waited up to 10 s for traffic (a logged start: 6.6 s of startup, then
      # 3.7 s until the next check). Check every second; 30 failures keep the same 30 s window.
      startup_probe {
        period_seconds    = 1
        timeout_seconds   = 1
        failure_threshold = 30
        http_get {
          path = "/health/live"
        }
      }

      # Same 1 vCPU / 512 MiB as the Cloud Run default this service ran on, plus extra CPU while
      # the instance starts (billed only for the startup seconds).
      resources {
        limits = {
          cpu    = "1000m"
          memory = "512Mi"
        }
        # Keep request-based billing (CPU only while a request runs). Once a
        # resources block is set, the provider no longer defaults this to true.
        cpu_idle          = true
        startup_cpu_boost = true
      }
    }
  }

  lifecycle {
    ignore_changes = [
      template[0].containers[0].image,
      client,
      client_version,
      # Service-level scaling: Cloud Run returns {min 0, manual 0} after creation, which the
      # provider would otherwise try to remove on every plan (0 -> null). We scale through
      # template[0].scaling only (min 0, max 2).
      scaling,
    ]
  }

  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.api_access,
  ]
}

resource "google_cloud_run_v2_service" "worker" {
  project  = var.project_id
  name     = "knowserve-worker"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.worker.email

    # Cost cap: scale to zero, at most 2 instances.
    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }

    # M3 sizing (OPEN-31 D2), from the M3-00b measurements (docs/milestones/M3/measurements.md):
    # concurrency 1 (the variable default; the platform default of 80 would stack up to 10 jobs on
    # one 512 MiB instance), memory and request timeout left null so 512 MiB and 300 s stay as in
    # M2. Applying needs the Owner's separate approval, and the first large-document run on Cloud
    # Run (M3-AC23) must confirm memory and time.
    timeout                          = var.worker_request_timeout_seconds == null ? null : "${var.worker_request_timeout_seconds}s"
    max_instance_request_concurrency = var.worker_concurrency

    containers {
      image = var.worker_image

      dynamic "resources" {
        for_each = (var.worker_memory != null || var.worker_cpu != null) ? [1] : []
        content {
          limits = merge(
            var.worker_cpu != null ? { cpu = var.worker_cpu } : {},
            var.worker_memory != null ? { memory = var.worker_memory } : {},
          )
        }
      }

      env {
        name  = "KS_ENV"
        value = "production"
      }
      env {
        name  = "KS_LOG_LEVEL"
        value = var.log_level
      }
      env {
        name  = "KS_QSTASH_URL"
        value = var.qstash_url
      }
      env {
        name  = "KS_WORKER_PUBLIC_URL"
        value = var.worker_public_url
      }

      # Optional non-secret M1 overrides (Demo cleanup); empty map = application defaults.
      dynamic "env" {
        for_each = var.worker_m1_settings
        content {
          name  = env.key
          value = env.value
        }
      }

      # M3 ingestion (docs/contracts/config-and-deploy.md). The Worker reads document objects with
      # its own R2 token (Object Read & Write since M5: the lifecycle sweep deletes) (secrets r2-worker-*, wired below) and embeds through OpenAI
      # (openai-api-key). Endpoint and bucket are the same non-secret values the API uses.
      env {
        name  = "KS_OBJECT_STORE"
        value = "r2"
      }
      env {
        name  = "KS_R2_ENDPOINT"
        value = var.r2_endpoint
      }
      env {
        name  = "KS_R2_BUCKET"
        value = var.r2_bucket
      }
      # Fixed on purpose and not a variable: the fake embedder is refused in production by the
      # application and must never be selectable through Terraform either.
      env {
        name  = "KS_EMBEDDING_PROVIDER"
        value = "openai"
      }
      # Optional non-secret M3 overrides (chunking, embedding, extraction timeout, job timing);
      # empty map = the application defaults.
      dynamic "env" {
        for_each = var.worker_m3_settings
        content {
          name  = env.key
          value = env.value
        }
      }

      # The Worker registers the test-only always_fail handler only for the isolated spike.
      dynamic "env" {
        for_each = var.enable_spike_failure_hooks ? { KS_ENABLE_SPIKE_FAILURE_HOOKS = "true" } : {}
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = var.enable_recovery_scheduler ? {
          KS_ENABLE_RECOVERY_DISPATCHER      = "true"
          KS_DISPATCHER_OIDC_AUDIENCE        = var.dispatcher_oidc_audience
          KS_DISPATCHER_OIDC_SERVICE_ACCOUNT = google_service_account.scheduler[0].email
        } : {}
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.worker_secret_env
        content {
          name = local.secret_env_names[env.value]
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.secrets[env.value].secret_id
              version = "latest"
            }
          }
        }
      }

      startup_probe {
        http_get {
          path = "/health/live"
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      template[0].containers[0].image,
      client,
      client_version,
      # Service-level scaling: Cloud Run returns {min 0, manual 0} after creation, which the
      # provider would otherwise try to remove on every plan (0 -> null). We scale through
      # template[0].scaling only (min 0, max 2).
      scaling,
    ]
  }

  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.worker_access,
  ]
}

# Public invoker is REQUIRED for both services: browsers and QStash cannot present Google
# credentials. Each service authenticates its own routes (session cookie for the API;
# QStash signature for the Worker, plus Scheduler OIDC only if the optional recovery dispatcher is enabled, see docs/contracts/jobs-outbox.md).
# Network reachability is not authentication.
resource "google_cloud_run_v2_service_iam_member" "api_public" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.api.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_service_iam_member" "worker_public" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.worker.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# Optional scheduled outbox recovery (disabled by default; M0 has no Scheduler job).
# Recovery in M0 is an admin-initiated manual retry. Enable only after a user decision.
resource "google_cloud_scheduler_job" "outbox_dispatch" {
  count     = var.enable_recovery_scheduler ? 1 : 0
  project   = var.project_id
  region    = var.region
  name      = "knowserve-outbox-dispatch"
  schedule  = var.scheduler_cron
  time_zone = var.scheduler_time_zone

  http_target {
    http_method = "POST"
    uri         = "${google_cloud_run_v2_service.worker.uri}/internal/outbox/dispatch"

    oidc_token {
      service_account_email = google_service_account.scheduler[0].email
      audience              = var.dispatcher_oidc_audience
    }
  }

  depends_on = [google_project_service.apis]
}
