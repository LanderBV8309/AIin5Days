# Copyright 2026 LanderBV8309
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# ====================================================================
# Secure Secret Management (Least-Privilege Secret Manager Wiring)
# ====================================================================
# Secret values are NEVER stored in Terraform state or Git. After applying
# Terraform, operators populate a secret version out-of-band via:
#   echo -n "$API_KEY" | gcloud secrets versions add <secret_id> --data-file=-

resource "google_secret_manager_secret" "meal_planner_api_secret" {
  project   = var.project_id
  secret_id = "${var.project_name}-gemini-api-key"

  replication {
    auto {}
  }

  labels = {
    app        = var.project_name
    managed_by = "terraform"
  }

  depends_on = [google_project_service.services]
}

# Grant least-privilege secretAccessor ONLY on this secret to the Agent Identity
# principal (never grant project-wide secretAccessor).
resource "google_secret_manager_secret_iam_member" "agent_identity_secret_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.meal_planner_api_secret.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "principal://${google_vertex_ai_reasoning_engine.app.spec[0].effective_identity}"
}
