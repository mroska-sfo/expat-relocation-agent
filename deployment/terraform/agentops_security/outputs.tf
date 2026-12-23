output "session_db_secret_name" {
  description = "Secret Manager resource name storing the persistent session DB connection URL."
  value       = google_secret_manager_secret.session_db_url.name
}

output "model_armor_secret_name" {
  description = "Secret Manager resource name storing the Model Armor template identifier."
  value       = google_secret_manager_secret.model_armor_template.name
}
