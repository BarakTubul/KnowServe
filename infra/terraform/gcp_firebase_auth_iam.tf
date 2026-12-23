# M6-08 / OPEN-37 point 4: the API re-checks a signed-in user's Firebase account (disabled,
# deleted, password reset) at sign-in and at most once per 5 minutes per user per instance,
# through the Admin SDK `get_user` with Application Default Credentials.
#
# Read-only: roles/firebaseauth.viewer can read Firebase Auth users and nothing else; it cannot
# create, change or delete accounts. Without this grant every lookup fails and the check fails
# open (sessions last until their 24 h), so the feature does nothing.
#
# Granted on the Firebase project, which is the GCP project named by var.firebase_project_id.
resource "google_project_iam_member" "api_firebase_auth_viewer" {
  project = var.firebase_project_id
  role    = "roles/firebaseauth.viewer"
  member  = "serviceAccount:${google_service_account.api.email}"
}
