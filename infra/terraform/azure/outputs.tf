output "resource_group_name" {
  value = azurerm_resource_group.this.name
}

output "storage_account_name" {
  value = azurerm_storage_account.this.name
}

output "storage_dfs_endpoint" {
  value = azurerm_storage_account.this.primary_dfs_endpoint
}

output "key_vault_name" {
  value = azurerm_key_vault.this.name
}

output "key_vault_uri" {
  value = azurerm_key_vault.this.vault_uri
}

output "databricks_workspace_url" {
  description = "Empty unless create_databricks_workspace is true. Use it as workspace_host in ../databricks."
  value       = try("https://${azurerm_databricks_workspace.this[0].workspace_url}", "")
}
