# Small Azure set-up for the reconciliation pilot: a resource group, an ADLS Gen2 storage account with two containers,
# and a Key Vault. Optionally an Azure Databricks workspace. Synthetic or public data only. No secret values are created here.

data "azurerm_client_config" "current" {}

resource "random_string" "suffix" {
  length  = 5
  upper   = false
  special = false
}

locals {
  base_name = "${var.project}-${var.environment}"
  suffix    = random_string.suffix.result
  # Storage account names: 3 to 24 lowercase letters and digits. Key Vault names: 3 to 24 letters, digits and hyphens.
  storage_name   = substr("st${var.project}${var.environment}${local.suffix}", 0, 24)
  key_vault_name = substr("kv-${local.base_name}-${local.suffix}", 0, 24)
  tags = merge({
    project     = "clinical-recon-investigator"
    environment = var.environment
    data        = "synthetic-or-public-only"
    managed_by  = "terraform"
  }, var.tags)
  has_ip_rules = length(var.allowed_ip_cidrs) > 0
}

resource "azurerm_resource_group" "this" {
  name     = "rg-${local.base_name}"
  location = var.location
  tags     = local.tags
}

# ---------------------------------------------------------------- storage

resource "azurerm_storage_account" "this" {
  name                = local.storage_name
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location

  account_kind             = "StorageV2"
  account_tier             = "Standard"
  account_replication_type = "LRS"
  is_hns_enabled           = true # ADLS Gen2

  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false # Azure AD sign-in only
  default_to_oauth_authentication = true

  blob_properties {
    delete_retention_policy {
      days = 7
    }
    container_delete_retention_policy {
      days = 7
    }
  }

  network_rules {
    default_action = local.has_ip_rules ? "Deny" : "Allow"
    ip_rules       = var.allowed_ip_cidrs
    bypass         = ["AzureServices"]
  }

  tags = local.tags
}

# The person or service running Terraform needs data-plane rights to create the containers.
resource "azurerm_role_assignment" "deployer_storage" {
  scope                = azurerm_storage_account.this.id
  role_definition_name = "Storage Blob Data Owner"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "deployer_key_vault" {
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

# Role assignments take a while to reach the data plane. Without this wait the first apply can fail with 403.
resource "time_sleep" "role_propagation" {
  create_duration = "90s"
  depends_on      = [azurerm_role_assignment.deployer_storage, azurerm_role_assignment.deployer_key_vault]
}

resource "azurerm_storage_data_lake_gen2_filesystem" "cases" {
  name               = "cases"
  storage_account_id = azurerm_storage_account.this.id
  depends_on         = [time_sleep.role_propagation]
}

resource "azurerm_storage_data_lake_gen2_filesystem" "delta" {
  name               = "delta"
  storage_account_id = azurerm_storage_account.this.id
  depends_on         = [time_sleep.role_propagation]
}

# ---------------------------------------------------------------- key vault

resource "azurerm_key_vault" "this" {
  name                = local.key_vault_name
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = "standard"

  rbac_authorization_enabled = true
  purge_protection_enabled   = var.key_vault_purge_protection
  soft_delete_retention_days = 7

  network_acls {
    default_action = local.has_ip_rules ? "Deny" : "Allow"
    ip_rules       = var.allowed_ip_cidrs
    bypass         = "AzureServices"
  }

  tags = local.tags
}

# The API key for the read-only API is NOT created here, so it never lands in Terraform state. Set it yourself:
#   az keyvault secret set --vault-name <key_vault_name> --name recon-api-key --value "<a long random value>"

# ---------------------------------------------------------------- optional Databricks workspace

resource "azurerm_databricks_workspace" "this" {
  count = var.create_databricks_workspace ? 1 : 0

  name                        = "dbw-${local.base_name}-${local.suffix}"
  resource_group_name         = azurerm_resource_group.this.name
  location                    = azurerm_resource_group.this.location
  sku                         = "premium"
  managed_resource_group_name = "rg-${local.base_name}-dbw-managed"
  tags                        = local.tags
}
