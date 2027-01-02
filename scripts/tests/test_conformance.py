"""Contract tests for graph errors, release history and unavailable external data."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import conformance as c
import update_github_about as about
import build_stats
import generate_release_files


class RegistryTests(unittest.TestCase):
    def test_approved_graph_and_additive_about_updates(self):
        registry = c.load_registry()
        self.assertEqual(len(registry["packages"]), 12)
        vts = registry["packages"][-1]
        self.assertEqual(vts["repo"], "VolTradingStrats")
        self.assertEqual(vts["core"], ["option_chain_analytics", "qis", "vanilla_option_pricers"])
        self.assertEqual(vts["extras"], {})
        fm = next(p for p in registry["packages"] if p["import"] == "factormodels")
        self.assertEqual(fm["core"], ["qis", "factorlasso"])
        op = next(p for p in registry["packages"] if p["import"] == "optimalportfolios")
        self.assertEqual(op["core"], ["qis"])
        self.assertEqual(op["extras"], {})
        command = next(x for x in about.commands(registry) if "ArturSepp/privateassets" in x)
        self.assertIn("cash-flows", command)
        self.assertNotIn("--remove-topic", command)

    def test_direct_documentation_links_for_profile_and_distributions(self):
        registry = c.load_registry()
        for package, command in zip(registry["packages"], about.commands(registry), strict=True):
            with self.subTest(repo=package["repo"]):
                base = f"https://{package['rtd']}.readthedocs.io/en/"
                profile = base + ("stable/" if package["import"] == "qis" else "latest/")
                distribution = base + "stable/" if package["import"] == "factorlasso" else profile
                self.assertEqual(build_stats.DOCS[package["dist"]], profile)
                self.assertEqual(command[command.index("--homepage") + 1], profile)
                self.assertEqual(c.documentation_url(package, distribution=True), distribution)

    def test_invalid_documentation_override_rejected(self):
        for value in ("", "/docs/index.md", "http://example.org/docs", 7):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as temporary:
                registry = c.load_registry()
                registry["packages"][0]["documentation_url"] = value
                path = Path(temporary) / "registry.json"
                path.write_text(json.dumps(registry), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "documentation_url"):
                    c.load_registry(path)

    def test_documentation_override_drives_source_and_remote_checks(self):
        registry = c.load_registry()
        package = next(p for p in registry["packages"] if p["import"] == "factormodels")
        expected = "https://github.com/ArturSepp/FactorModels/blob/main/docs/index.md"
        package["documentation_url"] = expected  # Explicit fixture override stays supported.
        urls = dict.fromkeys(c.URL_KEYS, "https://example.org")
        urls["Documentation"] = expected
        def fetch(url):
            if "pypi.org" in url:
                return {"releases": {}, "info": {"summary": package["summary"], "project_urls": urls}}
            return {"description": package["summary"], "homepage": urls["Documentation"],
                    "topics": package["topics"]}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = (f"[project]\nname={json.dumps(package['dist'])}\nversion='0.1.0'\n"
                      f"description={json.dumps(package['summary'])}\n[project.urls]\n")
            source += "".join(f"{key}={json.dumps(value)}\n" for key, value in urls.items())
            (root / "pyproject.toml").write_text(source, encoding="utf-8")
            with mock.patch.object(c, "git", return_value=""), \
                 mock.patch.object(c, "generated_release_drift", return_value=[]):
                checks = c.offline_checks(root, package, registry)
            self.assertEqual(next(x for x in checks if x["check"] == "source_metadata")["state"], "pass")
            checks = c.network_checks(root, package, registry, fetch=fetch)
            for name in ("pypi_metadata", "github_about"):
                self.assertEqual(next(x for x in checks if x["check"] == name)["state"], "pass")
            urls["Documentation"] = "https://tradablefactors.readthedocs.io"
            checks = c.network_checks(root, package, registry, fetch=fetch)
            for name in ("pypi_metadata", "github_about"):
                self.assertEqual(next(x for x in checks if x["check"] == name)["state"], "fail")

    def test_action_pin_check_ignores_permissions_and_detects_mutable_uses(self):
        registry = c.load_registry()
        package = registry["packages"][0]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "pyproject.toml").write_text(
                "[project]\nname='qis'\nversion='1.0.0'\ndescription='Test'\n",
                encoding="utf-8",
            )
            workflow = root / ".github/workflows/dependabot-merge.yml"
            workflow.parent.mkdir(parents=True)
            prefix = "permissions:\n  statuses: read\njobs:\n  check:\n    steps:\n"
            for ref, expected in (("a" * 40, "pass"), ("main", "fail")):
                with self.subTest(ref=ref):
                    workflow.write_text(
                        prefix + f"      - uses: actions/checkout@{ref}\n",
                        encoding="utf-8",
                    )
                    with mock.patch.object(c, "git", return_value=""), \
                         mock.patch.object(c, "generated_release_drift", return_value=[]):
                        checks = c.offline_checks(root, package, registry)
                    pin = next(item for item in checks if item["check"] == "action_pins")
                    self.assertEqual(pin["state"], expected, pin["detail"])
                    self.assertNotIn("mutable action read", pin["detail"])

    def test_only_qis_release_requires_full_ci_for_the_validated_commit(self):
        for package in c.load_registry()["packages"]:
            workflow = c.render_release_template("release.yml", package)
            if package["import"] != "qis":
                self.assertNotIn("  full-ci:", workflow)
                continue
            self.assertIn("revision: ${{ needs.validate.outputs.sha }}", workflow)
            self.assertEqual(workflow.count("needs.full-ci.result == 'success'"), 2)
            self.assertEqual(workflow.count("needs.full-ci.outputs.verified_sha =="), 2)
            self.assertIn("needs: [validate, full-ci, publish]", workflow)
            self.assertIn('UV_PYTHON: "3.13"', workflow)

    def test_release_rendering_preserves_package_safeguards(self):
        packages = {p["import"]: p for p in c.load_registry()["packages"]}
        qis = c.render_release_template("release.yml", packages["qis"])
        self.assertIn("timeout-minutes: 90", qis)
        self.assertIn("The lockfile changed beyond the root package version", qis)
        self.assertIn("assert qis.InstrumentPortfolio is InstrumentPortfolio", qis)
        guard = c.render_release_template("release_guard.py", packages["qis"])
        self.assertEqual(guard.count("validate_package_configuration("), 3)
        compile(guard, "<generated qis release guard>", "exec")

        fm = c.render_release_template("release.yml", packages["factormodels"])
        self.assertIn("uv sync --locked --group test --group lint", fm)
        fl = c.render_release_template("release.yml", packages["factorlasso"])
        self.assertIn("check_paper_policy.py --artifacts", fl)
        op = c.render_release_template("release_guard.py", packages["optimalportfolios"])
        self.assertIn("if intended > dt.datetime.now().date():", op)

    def test_agent_manifest_matches_registry_version_and_repository_set(self):
        registry = c.load_registry()
        manifest = json.loads(c.AGENT_MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], registry["agent_core_version"])
        self.assertEqual(set(manifest["sha256"]), {p["local_dir"] for p in registry["packages"]})

    def test_generated_content_changes_are_detected_with_unchanged_stamp(self):
        block = "<!-- ===== SHARED AGENT CORE standalone \u2014 begin =====\nagent core v1.6. -->\nUse the public API.\n<!-- ===== SHARED AGENT CORE \u2014 end ===== -->"
        self.assertNotEqual(c.agent_block_digest(block), c.agent_block_digest(block.replace("public API", "private API")))
        package = c.load_registry()["packages"][0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, relative in (("release.yml", ".github/workflows/release.yml"), ("release_guard.py", ".github/scripts/release_guard.py"), ("publish_tag.py", ".github/scripts/publish_tag.py")):
                source = c.render_release_template(name, package)
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(source, encoding="utf-8")
            self.assertEqual(c.generated_release_drift(root, package), [])
            workflow = root / ".github/workflows/release.yml"
            workflow.write_text(workflow.read_text(encoding="utf-8").replace("skip-existing: false", "skip-existing: true"), encoding="utf-8")
            self.assertEqual(c.generated_release_drift(root, package), [".github/workflows/release.yml"])

    def test_release_setup_uv_pin_and_validation_python(self):
        setup = (
            "      - uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2\n"
            "        with:\n"
            '          python-version: "3.12"\n'
        )
        for package in c.load_registry()["packages"]:
            with self.subTest(repo=package["repo"]):
                workflow = c.render_release_template("release.yml", package)
                self.assertEqual(workflow.count(setup), 1)

    def test_release_docs_use_a_separate_python_313_environment(self):
        docs = (
            "      - name: Build the tagged documentation with warnings as errors\n"
            "        env:\n"
            '          UV_PYTHON: "3.13"\n'
            "          UV_PROJECT_ENVIRONMENT: ${{ runner.temp }}/release-docs-env\n"
            "        run: |\n"
            "          uv sync --locked --extra docs\n"
        )
        for package in c.load_registry()["packages"]:
            with self.subTest(repo=package["repo"]):
                workflow = c.render_release_template("release.yml", package)
                self.assertEqual(workflow.count(docs), 1)
                self.assertEqual(workflow.count("UV_PYTHON:"), 1)
                self.assertEqual(workflow.count("UV_PROJECT_ENVIRONMENT:"), 1)

    def test_only_stochvolmodels_limits_release_threads(self):
        for package in c.load_registry()["packages"]:
            workflow = c.render_release_template("release.yml", package)
            for library in ("OPENBLAS", "OMP", "MKL", "NUMBA", "NUMEXPR"):
                with self.subTest(repo=package["repo"], library=library):
                    key = f"{library}_NUM_THREADS"
                    if package["import"] == "stochvolmodels":
                        self.assertIn(f'\n  {key}: "1"\n', workflow.split("\njobs:\n")[0])
                    else:
                        self.assertNotIn(key, workflow)

    def test_release_artifact_policy_is_scoped_and_ordered(self):
        check = 'python .github/scripts/check_paper_policy.py --artifacts "$RUNNER_TEMP/release-dist"'
        for package in c.load_registry()["packages"]:
            with self.subTest(repo=package["repo"]):
                workflow = c.render_release_template("release.yml", package)
                if package["import"] not in ("trendfollowing", "factorlasso"):
                    self.assertNotIn(check, workflow)
                    continue
                self.assertEqual(workflow.count(check), 1)
                self.assertLess(workflow.index("uv build --wheel"), workflow.index(check))
                twine = workflow.index("uvx --from twine twine check")
                if package["import"] == "trendfollowing":
                    self.assertLess(workflow.index(check), twine)
                else:
                    self.assertLess(twine, workflow.index(check))

    def test_bloomberg_release_installs_external_sdk_after_each_environment_sync(self):
        packages = c.load_registry()["packages"]
        package = next(p for p in packages if p["import"] == "bbg_fetch")
        workflow = c.render_release_template("release.yml", package)
        index = "--index-url=https://blpapi.bloomberg.com/repository/releases/python/simple blpapi"
        self.assertEqual(workflow.count(index), 3)
        for sync, interpreter in (
            ("uv sync --locked --group test", ".venv"),
            ("uv sync --locked --extra docs", '"$UV_PROJECT_ENVIRONMENT/bin/python"'),
            ('uv pip install --python "$RUNNER_TEMP/release-wheel-env/bin/python" "$RUNNER_TEMP/release-dist/"*.whl',
             '"$RUNNER_TEMP/release-wheel-env/bin/python"'),
        ):
            self.assertIn(f"{sync}\n          uv pip install --python {interpreter} {index}", workflow)
        for other in packages:
            if other["import"] != "bbg_fetch":
                self.assertNotIn(index, c.render_release_template("release.yml", other))

    def test_factormodels_navigation_gate_is_scoped_and_precedes_release_builds(self):
        packages = c.load_registry()["packages"]
        package = next(p for p in packages if p["import"] == "factormodels")
        workflow = c.render_release_template("release.yml", package)
        command = "python tools/check_navigation_refs.py --require-current-source"
        self.assertEqual(workflow.count(command), 1)
        self.assertLess(workflow.index(command), workflow.index("uv sync --locked"))
        self.assertLess(workflow.index("checkout --tag"), workflow.index(command))
        self.assertIn("id-token: write", workflow)
        self.assertIn("skip-existing: false", workflow)
        self.assertIn("environment:\n      name: pypi", workflow)
        for other in packages:
            if other["import"] != "factormodels":
                self.assertNotIn(command, c.render_release_template("release.yml", other))
        with self.assertRaisesRegex(ValueError, "belongs to factormodels"):
            c.render_release_template("release.yml", dict(packages[0], release_navigation_check=True))

    def test_vts_custom_release_is_checked_and_never_overwritten(self):
        package = next(p for p in c.load_registry()["packages"] if p["repo"] == "VolTradingStrats")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / package["local_dir"]
            root.mkdir()
            (root / "pyproject.toml").write_text("[project]")
            workflow = root / ".github/workflows/release.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text("changed")
            publisher = root / ".github/scripts/publish_tag.py"
            publisher.parent.mkdir(parents=True)
            publisher.touch()
            self.assertEqual(set(c.generated_release_drift(root, package)), set(c.VTS_RELEASE_FILES))
            for options in ([], ["--check"], ["--workflow-only"]):
                args = ["generate_release_files.py", "--repos-root", temp, "--package", package["dist"], *options]
                with mock.patch.object(sys, "argv", args), self.assertRaises(SystemExit):
                    generate_release_files.main()
                self.assertEqual(workflow.read_text(), "changed")
                self.assertFalse((publisher.parent / "release_guard.py").exists())

    def test_vol_trading_profile_group_and_links(self):
        title = "**Volatility and Option Modelling, Volatility Trading Strategies**"
        readme = build_stats.README_PATH.read_text(encoding="utf-8")
        table = build_stats.build_table().splitlines()
        index = table.index(f"| {title} | | | | | |")
        self.assertTrue(table[index + 1].startswith("| [StochVolModels]"))
        row = table[index + 2]
        self.assertTrue(row.startswith("| [VolTradingStrats]"))
        self.assertEqual(row.split("|")[2].strip(), (
            "Option strategy backtests with delta hedging and P&L attribution"
        ))
        for link in (
            "https://github.com/ArturSepp/VolTradingStrats",
            "https://voltradingstrats.readthedocs.io/en/latest/",
            "https://pypi.org/project/vol-trading-strats/",
            "https://github.com/ArturSepp/VolTradingStrats/network/members",
            "https://pepy.tech/projects/vol-trading-strats",
        ):
            self.assertIn(f"]({link})", row)
        self.assertNotIn("Dynamic Option Trading Strategies", readme)
        section = readme.split(f"### {title.strip('*')}\n", 1)[1].split("\n### ", 1)[0]
        headings = [line for line in section.splitlines() if line.startswith("#### [")]
        self.assertTrue(headings[0].startswith("#### [StochVolModels]"))
        self.assertTrue(headings[1].startswith("#### [VolTradingStrats]"))
        self.assertEqual(readme.count("#### [VolTradingStrats]"), 1)

    def test_profile_table_uses_live_metrics_for_each_package(self):
        readme = (Path(c.__file__).parent.parent / "README.md").read_text(encoding="utf-8")
        table = build_stats.build_table()
        self.assertEqual(table.count("[Docs]"), len(c.load_registry()["packages"]))
        self.assertEqual(set(build_stats.REPOS),
                         {p["repo"] for p in c.load_registry()["packages"]})
        self.assertEqual(readme, build_stats.replace_table(readme, table))
        self.assertEqual(table.count("[VolTradingStrats]"), 1)
        self.assertNotIn("vol-trading-strats", build_stats.PEPY_BOOTSTRAP)
        for repo, slug in build_stats.REPOS.items():
            self.assertIn(f"img.shields.io/github/stars/ArturSepp/{repo}", table)
            self.assertIn(f"img.shields.io/github/forks/ArturSepp/{repo}", table)
            self.assertNotIn(f"{slug}-month.svg", table)
            self.assertIn(f"{build_stats.DOWNLOAD_BADGES}/{slug}-total-blue.svg", table)

    def test_profile_render_is_independent_of_working_directory(self):
        source = build_stats.README_PATH.read_text(encoding="utf-8")
        original_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            readme = root / "README.md"
            readme.write_text(source, encoding="utf-8")
            elsewhere = root / "elsewhere"
            elsewhere.mkdir()
            try:
                os.chdir(elsewhere)
                with mock.patch.object(build_stats, "README_PATH", readme), \
                     mock.patch.object(sys, "argv", ["build_stats.py"]):
                    build_stats.main()
            finally:
                os.chdir(original_cwd)
            self.assertEqual(readme.read_text(encoding="utf-8"), source)

    def test_svm_release_gates_upload_and_optional_page_on_tagged_windows_regressions(self):
        packages = c.load_registry()["packages"]
        package = next(p for p in packages if p["import"] == "stochvolmodels")
        workflow = c.render_release_template("release.yml", package)
        self.assertIn('uv run --no-sync pytest -m "not slow"', workflow)
        numerical = workflow.split("  windows-numerical:\n", 1)[1].split("  publish:\n", 1)[0]
        self.assertIn("uses: ./.github/workflows/windows-numerical.yml", numerical)
        self.assertIn("revision: ${{ needs.validate.outputs.sha }}", numerical)
        self.assertNotIn("id-token:", numerical)
        self.assertIn("needs: [validate, windows-numerical]\n", workflow)
        self.assertIn("needs: [validate, windows-numerical, publish]\n", workflow)
        self.assertIn("needs.windows-numerical.result == 'success'", workflow)
        for other in packages:
            if other["import"] != "stochvolmodels":
                self.assertNotIn("windows-numerical", c.render_release_template("release.yml", other))

    def test_op_release_preserves_timezone_and_requires_explicit_backend_lane(self):
        packages = c.load_registry()["packages"]
        package = next(p for p in packages if p["import"] == "optimalportfolios")
        workflow = c.render_release_template("release.yml", package)
        self.assertIn("  TZ: Europe/Zurich\n", workflow)
        self.assertIn("uv sync --locked --group test --extra riskbudget", workflow)
        self.assertIn('OP_REQUIRE_RISKBUDGET: "1"', workflow)
        self.assertIn('pytest -m "riskbudget and not factor_integration"', workflow)
        self.assertLess(workflow.index("uv run --no-sync pytest\n"), workflow.index("--extra riskbudget"))
        self.assertLess(workflow.index("--extra riskbudget"), workflow.index("Build the tagged documentation"))
        self.assertIn("    needs: validate\n", workflow)
        for other in packages:
            if other["import"] != "optimalportfolios":
                rendered = c.render_release_template("release.yml", other)
                self.assertNotIn("riskbudget", rendered)
                self.assertNotIn("\n  TZ: Europe/Zurich\n", rendered)

    def test_op_backend_release_guard_rejects_empty_failed_errored_or_skipped_results(self):
        package = next(p for p in c.load_registry()["packages"] if p["import"] == "optimalportfolios")
        workflow = c.render_release_template("release.yml", package)
        line = next(line for line in workflow.splitlines() if "xml.etree.ElementTree" in line)
        code = line.split('python -c "', 1)[1].removesuffix('"')
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "riskbudget.xml"
            for inner, expected in (("", 1), ("<testcase><failure/></testcase>", 1),
                                    ("<testcase><error/></testcase>", 1),
                                    ("<testcase><skipped/></testcase>", 1), ("<testcase/>", 0)):
                target.write_text("<testsuites><testsuite>" + inner + "</testsuite></testsuites>", encoding="utf-8")
                result = subprocess.run([sys.executable, "-c", code],
                                        env=dict(os.environ, RUNNER_TEMP=temporary), capture_output=True)
                self.assertEqual(result.returncode, expected, result.stderr)

    def test_selected_workflow_generation_preserves_helpers_and_other_repositories(self):
        package = next(p for p in c.load_registry()["packages"] if p["import"] == "optimalportfolios")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / package["local_dir"]
            (target / ".github/scripts").mkdir(parents=True)
            (target / "pyproject.toml").write_text("[project]\nname='optimalportfolios'\n")
            helper = target / ".github/scripts/release_guard.py"
            helper.write_text("# Existing package-specific helper\n")
            arguments = ["generate_release_files.py", "--repos-root", str(root),
                         "--package", "optimalportfolios", "--workflow-only"]
            with mock.patch.object(sys, "argv", arguments), mock.patch("builtins.print"):
                generate_release_files.main()
            self.assertEqual(helper.read_text(), "# Existing package-specific helper\n")
            self.assertEqual((target / ".github/workflows/release.yml").read_text(encoding="utf-8"),
                             c.render_release_template("release.yml", package))
            self.assertEqual(list(root.iterdir()), [target])
            with mock.patch.object(sys, "argv", arguments + ["--check"]), mock.patch("builtins.print"):
                generate_release_files.main()

    def test_cycle_rejected(self):
        registry = c.load_registry()
        registry["packages"][0]["core"] = ["optimalportfolios"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "registry.json"
            path.write_text(json.dumps(registry), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cycle"):
                c.load_registry(path)

    def test_unknown_apis_never_pass(self):
        registry = c.load_registry()
        result = c.network_checks(Path("missing"), registry["packages"][0], registry, fetch=lambda _: {"message": "rate limited"})
        self.assertTrue(result)
        self.assertTrue(any(x["state"] == "unknown" for x in result))
        self.assertTrue(all(x["state"] in {"unknown", "known-gap"} for x in result))

    def test_pypi_documentation_value_is_checked_when_url_keys_match(self):
        registry = c.load_registry()
        package = registry["packages"][0]
        urls = dict.fromkeys(c.URL_KEYS, "https://example.invalid")
        urls["Documentation"] = "https://example.github.io/stale"
        def fetch(url):
            if "pypi.org" in url:
                return {"releases": {}, "info": {"summary": package["summary"], "project_urls": urls}}
            return {"description": package["summary"], "homepage": c.documentation_url(package), "topics": package["topics"]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text('[project]\nname="qis"\nversion="1.0.0"\n')
            checks = c.network_checks(root, package, registry, fetch=fetch)
        self.assertEqual(next(x for x in checks if x["check"] == "pypi_metadata")["state"], "fail")


class ReleaseHistoryTests(unittest.TestCase):
    def test_recorded_gap_does_not_hide_new_untagged_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text('[project]\nname="sample"\nversion="1.0.2"\n')
            releases = {v: [{"upload_time_iso_8601": "2026-09-07T12:00:00Z"}] for v in ("1.0.0", "1.0.1")}
            checks = c.release_checks(root, {"dist": "sample"}, {"releases": releases}, "2026-08-01", {"1.0.0": {"reason": "Recorded ambiguous source"}})
            self.assertEqual(sum(x["state"] == "known-gap" for x in checks), 1)
            self.assertEqual(sum(x["state"] == "fail" for x in checks), 1)

    def test_missing_intermediate_and_wrong_tag_metadata_are_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*args):
                return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
            git("init", "-q")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            project = root / "pyproject.toml"
            project.write_text('[project]\nname = "sample"\nversion = "1.0.0"\n', encoding="utf-8")
            git("add", "pyproject.toml")
            git("commit", "-qm", "initial")
            git("tag", "v1.0.0")
            git("tag", "v1.0.2")
            project.write_text('[project]\nname = "sample"\nversion = "1.1.0"\n', encoding="utf-8")
            releases = {v: [{"upload_time_iso_8601": "2026-09-07T12:00:00Z"}] for v in ("1.0.0", "1.0.1", "1.0.2")}
            checks = c.release_checks(root, {"dist": "sample"}, {"releases": releases}, "2026-08-01")
            self.assertEqual(sum(x["state"] == "fail" for x in checks), 2)
            self.assertEqual(checks[-1]["state"], "pass")
            self.assertIn("prepared/unpublished", checks[-1]["detail"])


if __name__ == "__main__":
    unittest.main()
