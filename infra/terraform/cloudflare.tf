# The app is served from the default https://<name>.pages.dev host and proxies /api/* to the
# Cloud Run API through a Pages Function (docs/contracts/proxy.md). No custom domain is used.
resource "cloudflare_pages_project" "app" {
  account_id        = var.cloudflare_account_id
  name              = var.pages_project_name
  production_branch = var.pages_production_branch

  deployment_configs = {
    # Cloudflare requires `fail_open` to be identical for production and preview (the first apply
    # was rejected with error 8000066 when it was left unset). It is false (fail closed) so that,
    # if the Function cannot run (for example the free request quota is exhausted), /api/* returns
    # an error instead of silently serving the static single-page app in place of an API response.
    #
    # `enable_request_signal`: the project's compatibility date (2026-10-31) is before the date
    # this became the default (2026-11-17), so without the flag the incoming `request.signal`
    # never aborts. The proxy passes that signal to the upstream fetch, so with the flag off a
    # user's Stop never reached the API and the model kept generating (M4-AC34 production run,
    # 2026-12-14: three stopped answers were saved complete and counted). Flag rather than a
    # newer date, so no other runtime behavior changes.
    preview = {
      fail_open           = false
      compatibility_flags = ["enable_request_signal"]
    }
    production = {
      fail_open           = false
      compatibility_flags = ["enable_request_signal"]
      # Plain (non-secret) variable only. The Pages secret PROXY_SHARED_SECRET is set manually
      # with `wrangler pages secret put` and is deliberately NOT managed here (it would enter state).
      env_vars = {
        API_ORIGIN = {
          type  = "plain_text"
          value = var.api_origin
        }
      }
    }
  }

  lifecycle {
    # PROXY_SHARED_SECRET is a Pages secret set out of band with `wrangler pages secret put` (its
    # value comes from Secret Manager and must never enter Terraform state). Cloudflare reports
    # it back as an env var with an empty value, so without this Terraform plans to strip it
    # (observed in the first full plan after the secret was set: applying that plan could have
    # removed the secret and broken the proxy). API_ORIGIN stays managed.
    ignore_changes = [
      deployment_configs.production.env_vars["PROXY_SHARED_SECRET"],
    ]
  }
}
