# Read grants for the ingestion service account on the landing bucket.
resource "landing_bucket_iam" "svc_ingest_read" {
  service_account = "svc-ingest"
  role            = "objectViewer"
  prefixes = [
    "landing/east/",
    "landing/north/",
    "landing/south/",
    "landing/west/",
  ]
}
