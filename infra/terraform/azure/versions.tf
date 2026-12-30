terraform {
  required_version = ">= 1.6"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
    time = {
      source  = "hashicorp/time"
      version = "~> 0.12"
    }
  }

  # Local state is fine for a trial. For anything shared, keep state in a storage account that is NOT the one created here:
  # backend "azurerm" { resource_group_name = "..." storage_account_name = "..." container_name = "tfstate" key = "clinical-recon.tfstate" use_azuread_auth = true }
}

provider "azurerm" {
  features {
    key_vault {
      purge_soft_delete_on_destroy = false
    }
  }
  subscription_id     = var.subscription_id
  storage_use_azuread = true # the storage account below has shared keys switched off
}
