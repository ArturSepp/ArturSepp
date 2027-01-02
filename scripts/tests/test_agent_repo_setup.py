"""Run the real setup and launcher with only one registered checkout present."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

GOVERNANCE = Path(__file__).resolve().parents[1] / "repo_governance"
SHELLS = [path for name in ("powershell.exe", "pwsh") if (path := shutil.which(name))]


@unittest.skipUnless(os.name == "nt" and SHELLS, "Windows PowerShell is required")
class AgentRepoSetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="agent repo setup ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.repositories = self.root / "repositories"
        self.repo = self.repositories / "Present"
        self.repo.mkdir(parents=True)
        self.worktree = self.root / "linked worktree"
        self.worktree.mkdir()
        self.python_root = self.root / "python"
        interpreter = self.python_root / "Present312/Scripts/python.exe"
        interpreter.parent.mkdir(parents=True)
        interpreter.touch()  # Dry runs only: no environment or interpreter is created.
        self.present = {
            "name": "Present",
            "directory": "Present",
            "python_environment": "Present312",
            "tasks": {"check": {"steps": [{"name": "Fixture check", "kind": "code",
                                           "code": "print('fixture')"}]}},
        }
        self.entries = [dict(self.present, name="MissingBefore", directory="MissingBefore"),
                        self.present,
                        dict(self.present, name="MissingAfter", directory="MissingAfter")]

    @staticmethod
    def quote(value):
        return "'" + str(value).replace("'", "''") + "'"

    def run_script(self, shell, script, *, cwd=None, arguments=""):
        registry = self.root / "registry.json"
        registry.write_text(json.dumps({"external_environment_root": str(self.python_root),
                                        "repositories": self.entries}), encoding="utf-8")
        cwd = cwd or self.repo
        command = f"""
$ErrorActionPreference = 'Stop'
# Model Git's two read-only responses without creating disposable Git metadata.
function global:git {{
    $global:LASTEXITCODE = 0
    $checkout = $args[1]
    $durable = if ($checkout -eq {self.quote(self.worktree)}) {{ {self.quote(self.repo)} }} else {{ $checkout }}
    if ($args -contains '--git-common-dir') {{ Join-Path $durable '.git'; return }}
    if ($args -contains '--show-toplevel') {{ $checkout; return }}
    throw 'Unexpected Git query in setup regression'
}}
Set-Location -LiteralPath {self.quote(cwd)}
& {self.quote(GOVERNANCE / script)} -RegistryPath {self.quote(registry)} `
    -RepositoriesRoot {self.quote(self.repositories)} {arguments}
"""
        environment = dict(os.environ, LOCALAPPDATA=str(self.root / "local"),
                           PORTFOLIO_PYTHON_ROOT=str(self.python_root))
        return subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                               "-Command", command],
                              capture_output=True, text=True, errors="replace",
                              env=environment, timeout=30, check=False)

    def assert_success(self, script, *, cwd=None, arguments="", expected="Present"):
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_script(shell, script, cwd=cwd, arguments=arguments)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(expected, result.stdout)

    def test_setup_ignores_missing_siblings(self):
        self.assert_success("Enter-AgentRepo.ps1")

    def test_launcher_infers_checkout_with_missing_siblings(self):
        self.assert_success("Invoke-Repo.ps1", arguments="-Task check -DryRun",
                            expected="0 failures")

    def test_sigma_strats_is_retired_from_the_registry(self):
        registry = json.loads((GOVERNANCE / "portfolio_registry.json").read_text(encoding="utf-8"))
        for entry in registry["repositories"]:
            with self.subTest(repository=entry["name"]):
                self.assertNotEqual(entry["name"].casefold(), "sigmastrats")
                self.assertNotEqual(entry["directory"].casefold(), "sigmastrats")
                self.assertNotEqual(entry["python_environment"].casefold(), "sigmastrats312")

    def test_vol_trading_strats_uses_its_own_source_and_separate_offline_suites(self):
        registry = json.loads((GOVERNANCE / "portfolio_registry.json").read_text(encoding="utf-8"))
        entries = [r for r in registry["repositories"] if r["name"] == "VolTradingStrats"]
        self.assertEqual(len(entries), 1)
        vts = entries[0]
        self.assertEqual(vts["directory"], "VolTradingStrats")
        self.assertEqual(vts["python_environment"], "VolTradingStrats312")
        self.assertTrue(vts["use_src_on_pythonpath"])
        self.assertEqual(vts["visibility"], "public-package")
        self.present["tasks"] = vts["tasks"]
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_script(shell, "Invoke-Repo.ps1", arguments="-Task verify -DryRun")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(".github/contracts.py source", result.stdout)
                self.assertNotIn("SigmaStrats", result.stdout)
                steps = [line.partition(" -B -m ")[2].partition(" -o ")[0]
                         for line in result.stdout.splitlines() if line.startswith("[test] ")]
                self.assertEqual(steps, [
                    "pytest -q -rs -m 'not local_data'",
                    "pytest -q -rs -m 'not local_data' papers/crypto_options_qf_2024/replication/tests",
                ])
                self.assertIn("0 failures; 0 unsupported phases", result.stdout)

    def test_registered_source_is_scoped_to_one_repository(self):
        registry = json.loads((GOVERNANCE / "portfolio_registry.json").read_text(encoding="utf-8"))
        rosaa = next(repo for repo in registry["repositories"] if repo["name"] == "Rosaa")
        self.assertEqual(rosaa["python_environment"], "Rosaa312")
        self.assertTrue(rosaa["use_src_on_pythonpath"])
        observed = self.root / "observed.txt"
        second = self.repositories / "Other"
        second.mkdir()
        self.present["tasks"]["check"]["steps"] = [
            {"name": "Record path", "kind": "powershell_script", "path": "probe.ps1"}
        ]
        for root in (self.repo, second):
            (root / "probe.ps1").write_text(
                f"[IO.File]::AppendAllText({self.quote(observed)}, "
                "([string]$env:PYTHONPATH + [Environment]::NewLine))\n"
                "$global:LASTEXITCODE = 0\n", encoding="utf-8")
        self.entries = [dict(self.present, use_src_on_pythonpath=True),
                        dict(self.present, name="Other", directory="Other")]
        for shell in SHELLS:
            with self.subTest(shell=shell):
                observed.write_text("", encoding="utf-8")
                result = self.run_script(shell, "Invoke-Repo.ps1", arguments="-Task check -All")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                first, later = observed.read_text(encoding="utf-8").splitlines()
                expected = str(self.repo / "src")
                self.assertEqual(first, expected + (os.pathsep + later if later else ""))
                self.assertNotIn(expected, later.split(os.pathsep))

    def test_launcher_explicit_checkout_with_missing_siblings(self):
        self.assert_success("Invoke-Repo.ps1", arguments="-Task check -Repo Present -DryRun",
                            expected="0 failures")

    def test_setup_recognises_linked_worktree_with_missing_siblings(self):
        self.assert_success("Enter-AgentRepo.ps1", cwd=self.worktree,
                            expected="Present312")

    def test_launcher_infers_linked_worktree_with_missing_siblings(self):
        self.assert_success("Invoke-Repo.ps1", cwd=self.worktree,
                            arguments="-Task check -DryRun", expected="0 failures")

    def test_unregistered_checkout_is_rejected(self):
        self.entries = [self.entries[0], self.entries[2]]
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_script(shell, "Enter-AgentRepo.ps1")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("does not resolve to exactly one repository", result.stderr)

    def test_explicit_missing_checkout_is_rejected(self):
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_script(shell, "Invoke-Repo.ps1",
                                         arguments="-Task check -Repo MissingBefore -DryRun")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("MissingBefore", result.stderr)

    def test_ambiguous_checkout_is_rejected(self):
        self.entries = [self.present, dict(self.present, name="Duplicate")]
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_script(shell, "Enter-AgentRepo.ps1")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("does not resolve to exactly one repository", result.stderr)
