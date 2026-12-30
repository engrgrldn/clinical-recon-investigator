"""Static checks on infra/k8s and infra/terraform. Nothing is applied or planned: no cluster or cloud account was available.

They check the files against the Kubernetes schemas (pip install kubernetes-validate pyyaml) and parse the Terraform
(pip install python-hcl2), and pin the security facts the README claims. They skip when those packages are missing.
"""
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
K8S = ROOT / "infra" / "k8s"
TF = ROOT / "infra" / "terraform"


def have(name):
    return importlib.util.find_spec(name) is not None


def manifests():
    import yaml
    out = []
    for f in sorted(K8S.glob("*.yaml")):
        if f.name in ("kind-config.yaml", "kustomization.yaml"):
            continue
        for doc in yaml.safe_load_all(f.read_text(encoding="utf-8")):
            out.append((f.name, doc))
    return out


def pod_specs(docs):
    for name, d in docs:
        if d["kind"] == "Deployment":
            yield name, d["spec"]["template"]["spec"]
        elif d["kind"] == "Job":
            yield name, d["spec"]["template"]["spec"]


@unittest.skipUnless(have("yaml"), "pyyaml missing")
class Kubernetes(unittest.TestCase):
    def test_valid_against_kubernetes_schemas(self):
        if not have("kubernetes_validate"):
            self.skipTest("kubernetes-validate missing")
        import kubernetes_validate
        for name, doc in manifests():
            kubernetes_validate.validate(doc, "1.31", strict=True)

    def test_pods_are_locked_down(self):
        docs = manifests()
        specs = list(pod_specs(docs))
        self.assertEqual({n for n, _ in specs}, {"deployment.yaml", "job-pipeline.yaml"})
        for name, spec in specs:
            sc = spec["securityContext"]
            self.assertTrue(sc["runAsNonRoot"], name)
            self.assertEqual(sc["runAsUser"], 10001, name)  # the UID in the Dockerfile
            self.assertEqual(sc["seccompProfile"]["type"], "RuntimeDefault", name)
            self.assertFalse(spec["automountServiceAccountToken"], name)
            for key in ("hostNetwork", "hostPID", "hostIPC"):
                self.assertFalse(spec.get(key, False), f"{name} {key}")
            for v in spec["volumes"]:
                self.assertNotIn("hostPath", v, name)
            for c in spec.get("initContainers", []) + spec["containers"]:
                s = c["securityContext"]
                self.assertFalse(s["allowPrivilegeEscalation"], f"{name} {c['name']}")
                self.assertEqual(s["capabilities"]["drop"], ["ALL"], f"{name} {c['name']}")
                self.assertNotIn("privileged", s)
                self.assertIn("limits", c["resources"], f"{name} {c['name']}")
                self.assertEqual(c["image"], "clinical-recon:local")

    def test_api_is_read_only_and_matches_the_image(self):
        docs = dict(manifests())
        dep = next(d for n, d in manifests() if d["kind"] == "Deployment")
        spec = dep["spec"]["template"]["spec"]
        api = next(c for c in spec["containers"] if c["name"] == "api")
        self.assertTrue(api["securityContext"]["readOnlyRootFilesystem"])
        data = next(m for m in api["volumeMounts"] if m["name"] == "data")
        self.assertTrue(data["readOnly"])
        self.assertTrue(next(v for v in spec["volumes"] if v["name"] == "data")["persistentVolumeClaim"]["readOnly"])
        self.assertEqual(api["readinessProbe"]["httpGet"]["path"], "/health")
        self.assertEqual(api["ports"][0]["containerPort"], 8000)
        self.assertIn("EXPOSE 8000", (ROOT / "Dockerfile").read_text(encoding="utf-8"))
        self.assertIn("USER recon", (ROOT / "Dockerfile").read_text(encoding="utf-8"))
        self.assertIn("useradd --create-home --uid 10001", (ROOT / "Dockerfile").read_text(encoding="utf-8"))
        self.assertTrue(docs)

    def test_service_port_matches_the_kind_config(self):
        svc = next(d for _, d in manifests() if d["kind"] == "Service")
        node_port = svc["spec"]["ports"][0]["nodePort"]
        kind = (K8S / "kind-config.yaml").read_text(encoding="utf-8")
        self.assertIn(f"containerPort: {node_port}", kind)
        self.assertIn('listenAddress: "127.0.0.1"', kind)  # not reachable from other machines

    def test_no_secret_in_the_folder(self):
        self.assertNotIn("Secret", {d["kind"] for _, d in manifests()})
        for f in K8S.glob("*"):
            text = f.read_text(encoding="utf-8")
            self.assertFalse(re.search(r"(?im)^\s*(api[-_]?key|password|token)\s*:\s*\S", text), f.name)


class Terraform(unittest.TestCase):
    def files(self):
        return sorted(TF.glob("*/*.tf"))

    def test_hcl_parses(self):
        if not have("hcl2"):
            self.skipTest("python-hcl2 missing")
        import hcl2
        self.assertGreaterEqual(len(self.files()), 8)
        for f in self.files():
            with open(f, encoding="utf-8") as fh:
                hcl2.load(fh)

    def test_storage_and_key_vault_settings(self):
        main = (TF / "azure" / "main.tf").read_text(encoding="utf-8")
        for needle in ('min_tls_version                 = "TLS1_2"', "allow_nested_items_to_be_public = false",
                       "shared_access_key_enabled       = false", "https_traffic_only_enabled      = true",
                       "rbac_authorization_enabled = true", "purge_protection_enabled   = var.key_vault_purge_protection"):
            self.assertIn(needle, main)
        self.assertIn("storage_use_azuread = true", (TF / "azure" / "versions.tf").read_text(encoding="utf-8"))

    def test_no_secret_values_or_secret_resources(self):
        for f in self.files() + [TF / "README.md"]:
            text = f.read_text(encoding="utf-8")
            self.assertNotIn('resource "azurerm_key_vault_secret"', text, f.name)
            self.assertNotRegex(text, r'(?im)^\s*(password|secret_value|client_secret|access_key|token)\s*=\s*"', f.name)
        ex = (TF / "azure" / "terraform.tfvars.example").read_text(encoding="utf-8")
        self.assertIn("00000000-0000-0000-0000-000000000000", ex)

    def test_state_and_variable_files_are_ignored(self):
        gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for needle in ("*.tfstate", "terraform.tfvars", ".terraform/"):
            self.assertIn(needle, gi)


if __name__ == "__main__":
    unittest.main()
