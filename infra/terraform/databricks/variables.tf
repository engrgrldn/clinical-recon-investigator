variable "workspace_host" {
  description = "Workspace URL, for example https://adb-1234567890123456.7.azuredatabricks.net or your Free Edition URL."
  type        = string
}

variable "catalog" {
  description = "Existing Unity Catalog catalog. Free Edition workspaces normally have one called workspace."
  type        = string
  default     = "workspace"
}

variable "schema" {
  description = "Schema to create for the reconciliation tables and the cases volume. Keep it different from the schema the asset bundle creates (the bundle's dev target prefixes its own)."
  type        = string
  default     = "clinical_recon_tf"
}

variable "reader_group" {
  description = "Optional workspace group that may read the tables. Leave empty to grant nothing."
  type        = string
  default     = ""
}
