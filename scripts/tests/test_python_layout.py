"""External-root policy regression tests. Fixtures contain inert marker files only."""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

GOV = Path(__file__).resolve().parents[1] / "repo_governance"
SPEC = importlib.util.spec_from_file_location("layout", GOV / "check_python_layout.py")
layout = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(layout)


class LayoutTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="inventory checks ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "external root"
        self.policy = self.base / "exceptions.json"
        self.marker("A312/pyvenv.cfg")
        self.site = "A312/Lib/site-packages/"
        self.marker(self.site + "base_pkg-1.0.dist-info/METADATA")

    def marker(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test", encoding="ascii")
        return path

    def allow(self, *rows):
        self.policy.write_text(json.dumps(rows), encoding="utf-8")

    def problems(self):
        return layout.audit(self.root, ["A312"], self.policy)[1]

    def test_separate_environments_can_use_the_same_dependency(self):
        self.marker("Paper312/pyvenv.cfg")
        self.marker("Paper312/lib/SITE-PACKAGES/base_pkg-1.0.dist-info/METADATA")
        self.allow({"path": "paper312", "reason": "historical replay"})
        self.assertEqual(self.problems(), [])

    def test_deeply_nested_and_incomplete_environments(self):
        self.marker("A312/qualification/date/clean/PyVenv.CFG")
        self.marker("A312/qualification/date/clean/Scripts/python.exe")
        self.marker(
            "A312/qualification/date/clean/Lib/site-packages/base_pkg-1.0.dist-info/METADATA"
        )
        self.marker("A312/trial/subfolder/Scripts/Python.exe")
        self.marker(self.site + "tool/inner/pyvenv.cfg")
        self.marker("Unlisted312/child/pyvenv.cfg")
        issues = self.problems()
        self.assertEqual(len(issues), 4, issues)
        self.assertTrue(all("nested" in message for message in issues))

    def test_missing_registered_interpreter_is_reported(self):
        _, messages = layout.audit(self.root, ["A312", "Missing312"], self.policy)
        self.assertEqual(len(messages), 1)
        self.assertIn("Missing312", messages[0])

    def test_unregistered_environment_and_empty_temporary_folder(self):
        self.marker("Other312/pyvenv.cfg")
        (self.root / "ACheck312").mkdir()
        issues = "\n".join(self.problems())
        self.assertIn("unregistered", issues)
        self.assertIn("ACheck312", issues)

    def test_target_installs_group_by_directory_and_keep_files(self):
        self.marker("A312/stage/deps/base_pkg-1.0.dist-info/METADATA")
        self.marker("A312/stage/deps/more-1.0.dist-info/METADATA")
        self.marker("outside/old.egg-info")
        self.marker("A312/leftover/editable.egg-link")
        self.marker("A312/stage/preserved.whl")
        self.marker("A312/cache/plain.pyc")
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        issues = self.problems()
        self.assertEqual(len(issues), 3, issues)
        self.assertTrue(
            any(
                "metadata markers: 2, 1 also in primary" in issue
                and "base_pkg" in issue
                for issue in issues
            )
        )
        self.assertEqual(
            before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        )

    def test_normalized_duplicate_inside_site_packages(self):
        self.marker(self.site + "Base.Pkg-2.0.dist-info/METADATA")
        self.marker(self.site + "base-pkg-1.0-py3.12.egg-info/PKG-INFO")
        (issue,) = self.problems()
        self.assertIn("duplicate distribution base-pkg", issue)
        self.assertIn("base_pkg-1.0", issue)
        self.assertIn("Base.Pkg-2.0", issue)

    def test_vendored_metadata_is_not_a_blanket_exception(self):
        self.marker(self.site + "setuptools-82.dist-info/METADATA")
        vendor = self.site + "setuptools/_vendor/"
        self.marker(vendor + "demo-1.dist-info/METADATA")
        self.assertEqual(self.problems(), [])
        self.marker(vendor + "trial/hidden-2.dist-info/METADATA")
        self.marker(vendor + "cache/pyvenv.cfg")
        self.marker("A312/other/setuptools/_vendor/demo-1.dist-info/METADATA")
        self.assertEqual(len(self.problems()), 3)

    def test_approved_target_covers_only_its_direct_marker_set(self):
        target = "A312/paper/pins"
        digest = hashlib.sha256(b"demo-2.dist-info\nlib-3.dist-info").hexdigest()
        self.allow(
            {"path": target, "reason": "documented pins", "metadata_sha256": digest}
        )
        self.assertEqual(self.problems(), [])  # Optional on other machines.
        self.marker(target + "/Lib-3.dist-info/METADATA")
        self.marker(target + "/demo-2.dist-info/METADATA")
        self.assertEqual(self.problems(), [])
        self.marker(target + "/addon-7.dist-info/METADATA")
        self.marker(target + "/old/demo-2.dist-info/METADATA")
        self.marker(target + "/nested/pyvenv.cfg")
        self.marker(target + "-copy/demo-2.dist-info/METADATA")
        issues = self.problems()
        self.assertEqual(len(issues), 4, issues)
        self.assertEqual(sum("changed retained" in message for message in issues), 1)

    def test_package_copy_below_site_packages_is_still_detected(self):
        self.marker(self.site + "leftovers/other-3.dist-info/METADATA")
        self.marker(
            self.site + "pip/_vendor/extra-2.dist-info/METADATA"
        )  # No pip installed here.
        self.assertEqual(len(self.problems()), 2)

    def test_approved_extra_environment_is_scanned_too(self):
        self.allow({"path": "Paper312", "reason": "historical replay"})
        self.marker("Paper312/pyvenv.cfg")
        self.marker("Paper312/check/pyvenv.cfg")
        self.marker("Paper312/trial/project-2.dist-info/METADATA")
        self.assertEqual(len(self.problems()), 2)

    def test_malformed_policy_cannot_hide_findings(self):
        for path in [
            "A312/*",
            "A312/../other",
            "A312/Lib/site-packages",
            "ACheck312",
            "A312",
            "/absolute",
            "A312/scratch",
            "C:/Python",
            "",
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.allow({"path": path, "reason": "invalid exception"})
                self.problems()
        self.allow({"path": "A312/pinned", "metadata_sha256": "a" * 64, "reason": ""})
        with self.assertRaises(ValueError):
            self.problems()

    def test_scan_error_is_not_a_clean_report(self):
        with (
            patch.object(os, "scandir", side_effect=PermissionError("not readable")),
            self.assertRaises(PermissionError),
        ):
            self.problems()

    def test_links_are_reported_without_following_them(self):
        # No Windows developer-mode privileges or actual filesystem links required.
        for junction in (True, False):
            link = MagicMock(name="linked directory", path=str(self.root / "loop"))
            link.name = "loop"
            link.is_symlink.return_value = not junction
            link.is_junction.return_value = junction
            with self.subTest(junction=junction), patch.object(os, "scandir") as walk:
                walk.return_value.__enter__.return_value = [link]
                issues = []
                layout.inventory(self.root, issues)
                walk.assert_called_once_with(self.root)
                self.assertIn("link not followed", issues[0])
                link.is_dir.assert_not_called()

    def test_cli_status_and_registry_root(self):
        registry = self.base / "registry.json"
        registry.write_text(
            json.dumps(
                {
                    "external_environment_root": str(self.root),
                    "repositories": [{"python_environment": "A312"}],
                }
            ),
            encoding="utf-8",
        )
        command = [
            sys.executable,
            "-I",
            "-B",
            "-S",
            str(GOV / "check_python_layout.py"),
            "--registry",
            str(registry),
            "--exceptions",
            str(self.policy),
        ]

        def run():
            return subprocess.run(command, capture_output=True, text=True, check=False)

        self.assertEqual(run().returncode, 0)
        self.marker("A312/unapproved/copy-1.dist-info/METADATA")
        rejected = run()
        self.assertEqual(rejected.returncode, 1)
        self.assertIn("unapproved", rejected.stdout)
        self.policy.write_text("{", encoding="ascii")
        incomplete = run()
        self.assertEqual(incomplete.returncode, 1)
        self.assertIn("inventory incomplete", incomplete.stdout)
