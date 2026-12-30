output "schema_full_name" {
  value = databricks_schema.recon.id
}

output "cases_volume_path" {
  value = "/Volumes/${var.catalog}/${databricks_schema.recon.name}/${databricks_volume.cases.name}"
}
