variable "project_id" {
  description = "Target Google Cloud project ID for provisioning AgentOps security resources."
  type        = string
}

variable "region" {
  description = "Default Google Cloud region."
  type        = string
  default     = "us-central1"
}

variable "agent_service_account_email" {
  description = "Runtime service account email granted least-privilege Secret Manager, DLP, and Trace roles."
  type        = string
  default     = ""
}
