# M4 / MON-06: alert on repeated chat model failures (backend/monitoring.md, Owner approval of
# 2026-12-08 in principle and 2026-12-14 for the rule). Behind `enable_m4_chat_alerts` (default
# false): with the flag off, no resource exists. It reuses the M3 email channel and needs
# `alert_email`.
#
#   * One log-based metric counts records with the exact message "chat model failed" from the
#     loggers `knowserve.chat.stream` (the pipeline, and model timeouts of both chat designs) and
#     `knowserve.chat.conversational` (provider errors and cut answers of the conversational
#     design, OPEN-51): one per failed answer. A client stop or disconnect logs nothing, so
#     cancellations are excluded by construction. The log contract is pinned by
#     test_m4_mon_chat_failure_log_contract_one_record_per_failed_answer and test_m6_chat_alert.py.
#   * One alert policy fires when at least 3 such failures fall in a 15 minute window and closes
#     after 30 quiet minutes. One or two failures are treated as isolated (a user retrying once
#     stays under the threshold); during an outage every attempt fails.
#
# Limits: with no chat traffic nothing fails, so an outage with no users is silent (a synthetic
# probe would mean paid calls). Embedding and retrieval failures ("chat retrieval failed") are a
# separate event and are not counted here. An alert policy is not a spending cap.

resource "google_logging_metric" "chat_model_failures" {
  count   = var.enable_m4_chat_alerts ? 1 : 0
  project = var.project_id
  name    = "knowserve_chat_model_failures"

  description = "Failed chat answers from the model phase: provider errors and model-phase ANSWER_TIMEOUT (MON-06, M4)."
  filter = join(" AND ", [
    "resource.type=\"cloud_run_revision\"",
    "resource.labels.service_name=\"${google_cloud_run_v2_service.api.name}\"",
    "(log_id(\"run.googleapis.com/stdout\") OR log_id(\"run.googleapis.com/stderr\"))",
    "(jsonPayload.logger=\"knowserve.chat.stream\" OR jsonPayload.logger=\"knowserve.chat.conversational\")",
    "jsonPayload.message=\"chat model failed\"",
  ])

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
    labels {
      key         = "error_class"
      value_type  = "STRING"
      description = "Provider error kind, or answer_timeout."
    }
  }

  label_extractors = {
    "error_class" = "EXTRACT(jsonPayload.error_class)"
  }

  depends_on = [google_project_service.apis]
}

resource "google_monitoring_alert_policy" "chat_model_failures" {
  count        = var.enable_m4_chat_alerts ? 1 : 0
  project      = var.project_id
  display_name = "KnowServe API: repeated chat model failures"
  combiner     = "OR"

  conditions {
    display_name = "At least 3 failed chat answers in 15 minutes"

    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.chat_model_failures[0].name}\" AND resource.type=\"cloud_run_revision\""
      comparison      = "COMPARISON_GT"
      threshold_value = 2
      duration        = "0s"

      aggregations {
        alignment_period     = "900s"
        per_series_aligner   = "ALIGN_SUM"
        cross_series_reducer = "REDUCE_SUM"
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
