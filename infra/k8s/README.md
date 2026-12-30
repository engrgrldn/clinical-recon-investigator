# Kubernetes (local, kind or minikube)

**Status: written, not run.** No Docker daemon, `kubectl` or `kind` was available where this was written, so the image was never built and nothing was applied to a cluster. The manifests were checked against the Kubernetes schemas only (`tests/test_infra.py`). The pipeline Job is the likeliest thing to need a fix: the image was never built, and dbt may want to write somewhere the non-root user cannot. Treat the first run as the test.

Synthetic data only. The read-only API serves the warehouse from a volume mounted read-only.

## What it creates (namespace `clinical-recon`)

| File | Resource |
|---|---|
| `pvc.yaml` | 1 GiB volume for the DuckDB warehouse |
| `job-pipeline.yaml` | Job: generates the synthetic cases and builds the warehouse, then exits |
| `deployment.yaml` | The API. An init container waits for the warehouse. Non-root, read-only root filesystem, no capabilities, volume mounted read-only |
| `service.yaml` | NodePort 30080 |
| `namespace.yaml` | Namespace with the `restricted` Pod Security level |

## kind

```
docker build -t clinical-recon:local .
kind create cluster --name recon --config infra/k8s/kind-config.yaml
kind load docker-image clinical-recon:local --name recon
kubectl apply -k infra/k8s
kubectl -n clinical-recon wait --for=condition=complete job/recon-pipeline --timeout=300s
kubectl -n clinical-recon rollout status deploy/recon-api
curl http://127.0.0.1:8000/health          # docs at http://127.0.0.1:8000/docs
```

## minikube

```
minikube start
minikube image build -t clinical-recon:local .      # or: eval $(minikube docker-env) && docker build -t clinical-recon:local .
kubectl apply -k infra/k8s
kubectl -n clinical-recon port-forward svc/recon-api 8000:8000
```

## Optional API key

```
kubectl -n clinical-recon create secret generic recon-api-key --from-literal=api-key="$(openssl rand -hex 24)"
kubectl -n clinical-recon rollout restart deploy/recon-api
```

The key is then required in the `X-API-Key` header on every endpoint except `/health`. Never put the key in a file in this folder.

## Clean up

```
kind delete cluster --name recon          # or: kubectl delete -k infra/k8s
```

## Limits

- One replica. DuckDB takes one writer or many readers, so the Job must finish before the API reads. A shared warehouse server removes this limit.
- The `local` image tag is for a local cluster only. A real cluster needs a pushed, versioned image and a pull secret.
- No Ingress, TLS or NetworkPolicy. kind's default network plugin does not enforce NetworkPolicy.
- The PySpark job is not in the image (it needs a Java runtime). It runs on Databricks.
- The reconciliation of real CDISC data is not part of this deployment, and the data must not be baked into an image.
