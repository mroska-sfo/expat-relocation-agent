terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 5.30.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  agentops_apis = toset([
    "aiplatform.googleapis.com",
    "secretmanager.googleapis.com",
    "dlp.googleapis.com",
    "cloudtrace.googleapis.com",
    "logging.googleapis.com",
  ])
}

resource "google_project_service" "agentops_apis" {
  for_each           = local.agentops_apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_secret_manager_secret" "session_db_url" {
  project   = var.project_id
  secret_id = "expat-relocation-session-db-url"

  replication {
    auto {}
  }

  depends_on = [google_project_service.agentops_apis]
}

resource "google_secret_manager_secret" "model_armor_template" {
  project   = var.project_id
  secret_id = "expat-relocation-model-armor-template"

  replication {
    auto {}
  }

  depends_on = [google_project_service.agentops_apis]
}

resource "google_secret_manager_secret_iam_member" "session_db_accessor" {
  count     = var.agent_service_account_email != "" ? 1 : 0
  project   = var.project_id
  secret_id = google_secret_manager_secret.session_db_url.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${var.agent_service_account_email}"
}

resource "google_project_iam_member" "dlp_user" {
  count   = var.agent_service_account_email != "" ? 1 : 0
  project = var.project_id
  role    = "roles/dlp.user"
  member  = "serviceAccount:${var.agent_service_account_email}"
}

resource "google_project_iam_member" "trace_agent" {
  count   = var.agent_service_account_email != "" ? 1 : 0
  project = var.project_id
  role    = "roles/cloudtrace.agent"
  member  = "serviceAccount:${var.agent_service_account_email}"
}
