# M4 follow-up (Owner decision 2026-12-15): an uptime check on the API, so an outage with no chat
# traffic still sends an email (the chat-failure and error-log alerts only see failing requests).
# Behind `enable_api_uptime_check` (default false): with the flag off, no resource exists. It
# reuses the M3 email channel and needs `alert_email`.
#
#   * The check calls the API's `/health/live` on its Cloud Run URL every 5 minutes from 3 regions.
#     `/health/live` needs no proxy secret (proxy_guard OPEN_PATHS) and does not touch the
#     database, so it never wakes the Neon Free compute; `/health/ready` would, around the clock.
#   * The 30 s timeout covers a cold start. A side effect is that the pings usually keep an API
#     instance warm, which also shortens cold starts for users.
#   * The alert fires when more than one region fails, so one flaky probe location stays quiet.
#
# Cost: about 25,920 runs a month (3 regions x 12 an hour), against Cloud Monitoring's 1 million
# free uptime-check runs per project; alerting on uptime metrics is not charged. Check the billing
# one week after enabling and lower the frequency or turn it off above $1 a month (M4 handoff).
# Limits: it shows the API answers, not that OpenRouter, the embeddings or the database work.

locals {
  api_host = trimsuffix(trimprefix(google_cloud_run_v2_service.api.uri, "https://"), "/")
}

resource "google_monitoring_uptime_check_config" "api_live" {
  count        = var.enable_api_uptime_check ? 1 : 0
  project      = var.project_id
  display_name = "KnowServe API /health/live"
  period       = "300s"
  timeout      = "30s"

  selected_regions = ["EUROPE", "USA_VIRGINIA", "ASIA_PACIFIC"]

  http_check {
    path           = "/health/live"
    port           = 443
    use_ssl        = true
    validate_ssl   = true
    request_method = "GET"
    accepted_response_status_codes {
      status_class = "STATUS_CLASS_2XX"
    }
  }

  monitored_resource {
    type = "uptime_url"
    labels = {
      project_id = var.project_id
      host       = local.api_host
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_monitoring_alert_policy" "api_uptime" {
  count        = var.enable_api_uptime_check ? 1 : 0
  project      = var.project_id
  display_name = "KnowServe API: /health/live not answering"
  combiner     = "OR"

  conditions {
    display_name = "Uptime check failing in more than one region"

    condition_threshold {
      filter          = "metric.type=\"monitoring.googleapis.com/uptime_check/check_passed\" AND metric.label.check_id=\"${google_monitoring_uptime_check_config.api_live[0].uptime_check_id}\" AND resource.type=\"uptime_url\""
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "60s"

      aggregations {
        alignment_period     = "1200s"
        per_series_aligner   = "ALIGN_NEXT_OLDER"
        cross_series_reducer = "REDUCE_COUNT_FALSE"
        group_by_fields      = ["resource.label.*"]
      }

      trigger {
        count = 1
      }
    }
  }

  alert_strategy {
    auto_close = "1800s"
  }

  notification_channels = [google_monitoring_notification_channel.m3_email[0].id]

  depends_on = [google_project_service.apis]
}
