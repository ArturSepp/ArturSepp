"""Exercise the real PowerShell manifest checker against portable source fixtures."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "repo_governance/Update-AgentCoreManifest.ps1"
)
BLOCK = (
    "<!-- ===== SHARED AGENT CORE (builder variant) — begin =====\n"
    "Last synced 2026-09-13, agent core v1.6 -->\n"
    "Never change numerical results.\n"
    "<!-- ===== SHARED AGENT CORE — end ===== -->"
)
FACTOR_MODELS_BLOCK = BLOCK.replace(
    "Last synced 2026-09-13, agent core v1.6 -->",
    "Last synced 2026-10-20, agent core v1.6; scoped FactorModels amendment -->",
)


@unittest.skipUnless(
    shutil.which("pwsh"), "PowerShell 7 is required for the local policy tool"
)
class ManifestLineEndingTests(unittest.TestCase):
    def check_source(self, source, *, factor_models=None, previous=None, baseline=None):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sources = {"Package": source}
            reviewed_blocks = {"Package": BLOCK}
            if baseline and "; scoped Package amendment" in source:
                reviewed_blocks["Package"] = FACTOR_MODELS_BLOCK.replace("FactorModels", "Package")
            packages = [{"local_dir": "Package"}]
            if previous is not None:
                sources["Previous"] = previous
                reviewed_blocks["Previous"] = BLOCK.replace("v1.6", "v1.5").replace("09-13", "08-01")
                packages.append({"local_dir": "Previous", "agent_core_version": "1.5"})
            if factor_models is not None:
                packages.append({"local_dir": "FactorModels"})
                sources["FactorModels"] = factor_models
                reviewed_blocks["FactorModels"] = FACTOR_MODELS_BLOCK
            for name, content in sources.items():
                (root / name).mkdir()
                (root / name / "AGENTS.md").write_bytes(content.encode("utf-8"))
            registry = root / "registry.json"
            registry.write_text(
                json.dumps(
                    {
                        "agent_core_version": "1.6",
                        **({"agent_core_date": baseline} if baseline else {}),
                        "packages": packages,
                    }
                ),
                encoding="utf-8",
            )
            manifest = root / "manifest.json"
            manifest.write_text(
                json.dumps(
                    {
                        "version": "1.6",
                        "date": "2026-09-13",
                        "sha256": {
                            name: hashlib.sha256(block.encode("utf-8")).hexdigest()
                            for name, block in reviewed_blocks.items()
                        },
                    }
                ),
                encoding="utf-8",
            )
            return subprocess.run(
                [
                    "pwsh",
                    "-NoProfile",
                    "-File",
                    str(SCRIPT),
                    "-PublicRegistryPath",
                    str(registry),
                    "-ManifestPath",
                    str(manifest),
                    "-RepositoriesRoot",
                    str(root),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )

    def test_lf_source_matches(self):
        result = self.check_source(BLOCK)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_pinned_version_keeps_its_own_date_and_requires_reviewed_content(self):
        previous = BLOCK.replace("v1.6", "v1.5").replace("09-13", "08-01")
        result = self.check_source(BLOCK, previous=previous)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Previous: digest differs", self.check_source(
            BLOCK, previous=previous.replace("Never", "Always")
        ).stderr)
        self.assertIn("differs from registry version", self.check_source(BLOCK, previous=BLOCK).stderr)

    def test_all_packages_can_have_scoped_amendments_with_a_declared_baseline(self):
        source = FACTOR_MODELS_BLOCK.replace("FactorModels", "Package")
        result = self.check_source(source, baseline="2026-09-13")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(self.check_source(BLOCK, baseline="2026-08-01").returncode, 0)

    def test_crlf_source_matches_the_same_manifest(self):
        result = self.check_source(BLOCK.replace("\n", "\r\n"))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_scoped_amendment_matches_manifest_with_shared_sync_date(self):
        result = self.check_source(BLOCK, factor_models=FACTOR_MODELS_BLOCK)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_scoped_amendment_still_requires_reviewed_digest(self):
        result = self.check_source(
            BLOCK, factor_models=FACTOR_MODELS_BLOCK.replace("Never", "Always")
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FactorModels: digest differs", result.stderr)

    def test_substantive_changes_remain_rejected(self):
        result = self.check_source(BLOCK.replace("Never", "Always"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("digest differs", result.stderr)
