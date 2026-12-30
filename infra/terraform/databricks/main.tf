# Databricks workspace resources for the reconciliation pilot: a schema and a managed volume in Unity Catalog.
# The job itself stays in the asset bundle (../../../databricks.yml), because the bundle builds and uploads the wheel.
# Synthetic or public data only.

resource "databricks_schema" "recon" {
  catalog_name = var.catalog
  name         = var.schema
  comment      = "Clinical reconciliation pilot (synthetic or public data only). Managed by Terraform."
}

resource "databricks_volume" "cases" {
  catalog_name = databricks_schema.recon.catalog_name
  schema_name  = databricks_schema.recon.name
  name         = "cases"
  volume_type  = "MANAGED"
  comment      = "Transfer files, logs and mappings read by the Spark job"
}

# Read-only access for one group, if asked. Writers are whoever runs the job.
resource "databricks_grants" "schema_read" {
  count  = var.reader_group == "" ? 0 : 1
  schema = databricks_schema.recon.id

  grant {
    principal  = var.reader_group
    privileges = ["USE_SCHEMA", "SELECT"]
  }
}
