variable "subscription_id" {
  description = "Azure subscription ID to deploy into."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
  default     = "germanywestcentral"
}

variable "project" {
  description = "Short name used in resource names. Lowercase letters and digits only."
  type        = string
  default     = "reconpilot"

  validation {
    condition     = can(regex("^[a-z0-9]{3,12}$", var.project))
    error_message = "project must be 3 to 12 lowercase letters or digits."
  }
}

variable "environment" {
  description = "Environment label, for example dev."
  type        = string
  default     = "dev"

  validation {
    condition     = can(regex("^[a-z0-9]{2,6}$", var.environment))
    error_message = "environment must be 2 to 6 lowercase letters or digits."
  }
}

variable "allowed_ip_cidrs" {
  description = <<-EOT
    Public IPv4 addresses or ranges allowed to reach the storage account and the Key Vault, for example your own address as "203.0.113.7".
    Storage takes single IPs or CIDR ranges of /30 or wider, not /31 or /32 notation. When the list is empty, the firewalls are open to all networks
    and access is controlled by Azure sign-in only. Set it before using this for anything beyond a trial.
  EOT
  type        = list(string)
  default     = []
}

variable "key_vault_purge_protection" {
  description = "Keep deleted Key Vault data for the retention period and block purging. Recommended. It means a destroyed vault name stays reserved."
  type        = bool
  default     = true
}

variable "create_databricks_workspace" {
  description = "Also create an Azure Databricks workspace (premium, needed for Unity Catalog). This one has a cost. It is separate from Databricks Free Edition."
  type        = bool
  default     = false
}

variable "tags" {
  description = "Extra tags."
  type        = map(string)
  default     = {}
}
