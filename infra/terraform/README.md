# Terraform for the reconciliation pilot

**Status: written, not run.** Terraform and OpenTofu could not be downloaded where this was written, so `terraform init`, `validate`, `plan` and `apply` were never run. Only the HCL syntax was parsed and checked by tests (`tests/test_infra.py`). The first `terraform validate` is the real test, and the provider arguments below were written from the azurerm 4.x and databricks 1.x documentation as remembered, not from the schemas. Expect to fix small things.

Synthetic or public data only. No secret is created or stored by this code.

| Folder | Creates |
|---|---|
| `azure/` | Resource group, ADLS Gen2 storage account (shared keys off, TLS 1.2, no public blobs, 7-day delete retention) with containers `cases` and `delta`, a Key Vault with Azure RBAC and purge protection, optional Azure Databricks workspace |
| `databricks/` | Unity Catalog schema and managed volume `cases`, and an optional read-only grant to one group |

## Azure

```
cd infra/terraform/azure
cp terraform.tfvars.example terraform.tfvars      # set subscription_id and your public IP in allowed_ip_cidrs
az login
terraform init
terraform validate
terraform plan -out plan.tfplan
terraform apply plan.tfplan
```

Then set the API key without Terraform, so it stays out of state:

```
az keyvault secret set --vault-name "$(terraform output -raw key_vault_name)" --name recon-api-key --value "<a long random value>"
```

Things to know:
- The caller gets `Storage Blob Data Owner` and `Key Vault Secrets Officer`. Role assignments take time to propagate, so a 90 second wait sits before the containers. If the first apply still returns 403, apply again.
- With an empty `allowed_ip_cidrs` the firewalls are open and only Azure sign-in protects the data. Set your IP.
- Purge protection means a destroyed Key Vault name stays reserved for 7 days. The random suffix avoids a clash on re-create.
- `create_databricks_workspace = true` creates a premium workspace, which costs money and is separate from Free Edition.
- State is local. Do not commit `terraform.tfstate` (it is gitignored). Use a remote backend for anything shared.

## Databricks

```
cd infra/terraform/databricks
cp terraform.tfvars.example terraform.tfvars      # workspace_host from the azure output or your Free Edition URL
databricks auth login --host <workspace url>      # or set DATABRICKS_HOST and a token
terraform init && terraform validate && terraform plan
```

The job stays in the asset bundle (`databricks.yml`), which is also not validated. If you use both, point the bundle's `schema` variable at a name that Terraform does not own. The bundle's dev target prefixes its own names, so the defaults do not clash. A prod target would.

Not included: an Azure Key Vault backed secret scope (it needs an Azure AD user token, not a service principal), external locations, storage credentials, clusters, and a remote state backend.
