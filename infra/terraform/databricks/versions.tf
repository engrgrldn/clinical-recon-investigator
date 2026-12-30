terraform {
  required_version = ">= 1.6"

  required_providers {
    databricks = {
      source  = "databricks/databricks"
      version = "~> 1.50"
    }
  }
}

# Authenticate with the Databricks CLI profile or environment variables (DATABRICKS_HOST, DATABRICKS_TOKEN, or OAuth via `databricks auth login`).
# Free Edition and Azure Databricks both work as long as Unity Catalog is on. No token is stored in this folder.
provider "databricks" {
  host = var.workspace_host
}
