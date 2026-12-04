"""Apply the existing package-specific release safeguards to shared rendering."""

QIS_TIMEOUT = r'''    # The full, unsharded source suite plus docs and packaging exceeds 45 minutes.
    timeout-minutes: 90
'''

QIS_LOCK_CHECK = r'''      - name: Reconcile the tagged root package version in the lockfile
        run: |
          uv lock
          python - <<'PY'
          import subprocess
          import tomllib
          from pathlib import Path

          original = tomllib.loads(subprocess.check_output(["git", "show", "HEAD:uv.lock"], text=True))
          updated = tomllib.loads(Path("uv.lock").read_text(encoding="utf-8"))
          version = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
          original_root = next(package for package in original["package"] if package["name"] == "qis" and package["source"] == {"editable": "."})
          updated_root = next(package for package in updated["package"] if package["name"] == "qis" and package["source"] == {"editable": "."})
          if updated_root["version"] != version:
              raise SystemExit("The lockfile does not match the tagged project version")
          original_root["version"] = version
          if original != updated:
              raise SystemExit("The lockfile changed beyond the root package version")
          changed = subprocess.check_output(["git", "diff", "--name-only"], text=True).splitlines()
          if changed not in ([], ["uv.lock"]):
              raise SystemExit(f"Unexpected tagged source changes: {changed}")
          PY
'''

QIS_WHEEL_SMOKE = r'''          "$RUNNER_TEMP/release-wheel-env/bin/python" -I - <<'PY'
          import qis
          import qis.portfolio.stress._figures
          from qis.portfolio.stress import (
              InstrumentPortfolio, StressReportConfig, generate_portfolio_stress_report,
          )
          assert qis.InstrumentPortfolio is InstrumentPortfolio
          assert qis.StressReportConfig is StressReportConfig
          assert qis.generate_portfolio_stress_report is generate_portfolio_stress_report
          print(qis.__file__)
          PY
'''

QIS_SETTINGS_GUARD = r'''# Hash of the reviewed portable defaults, with LF line endings. Changing the
# distributed configuration requires an explicit review and a new digest here.
SETTINGS_SHA256 = "43e0474cc21b0824ab3a96ce52da01816a6d24d2d465419befdfd83016420cd5"


def validate_package_configuration(files: list[tuple[str, bytes]]) -> None:
    """Allow only the reviewed YAML template; never include values in diagnostics."""
    if len(files) != 1 or files[0][0] != "settings.yaml":
        raise ValueError("Package configuration must contain only one settings.yaml template")
    content = files[0][1].replace(b"\r\n", b"\n")
    if hashlib.sha256(content).hexdigest() != SETTINGS_SHA256:
        raise ValueError(
            "Package configuration differs from the reviewed portable defaults; "
            "restore src/qis/settings.yaml before building or publishing"
        )


'''

QIS_TOMLLIB_IMPORT = r'''    # Publication runs on Python 3.12. The configuration build guard is also
    # imported on supported Python 3.10, which has no stdlib tomllib.
    import tomllib

'''

QIS_WHEEL_SETTINGS = r'''        if import_name == "qis":
            validate_package_configuration([
                (info.filename.removeprefix("qis/"), wheel.read(info))
                for info in wheel.infolist()
                if info.filename.startswith("qis/")
                and PurePosixPath(info.filename).suffix.lower() in {".yaml", ".yml"}
            ])
'''

QIS_SDIST_SETTINGS = r'''        if import_name == "qis":
            prefix = f"{sdist_root}/src/qis/"
            settings = []
            for member in archive.getmembers():
                if (
                    member.name.startswith(prefix)
                    and PurePosixPath(member.name).suffix.lower() in {".yaml", ".yml"}
                ):
                    if not member.isfile():
                        raise ValueError("Package configuration must be a regular file")
                    settings.append((
                        member.name.removeprefix(prefix), archive.extractfile(member).read()
                    ))
            validate_package_configuration(settings)
'''

OP_PUBLICATION_DATE = r'''    # CFF records a calendar date. The publishing workflow sets TZ explicitly;
    # use that publication date rather than rejecting local dates after UTC midnight.
    if intended > dt.datetime.now().date():
'''


def render_guard(content: str, module: str, timezone: str | None) -> str:
    """Preserve QIS package configuration and the OP publication calendar."""
    if module == "qis":
        content = content.replace("import tomllib\n", "")
        content = content.replace(
            "\n\n\ndef version_from_tag", "\n" + QIS_SETTINGS_GUARD + "def version_from_tag",
        )
        content = content.replace(
            "    version = version_from_tag(tag)\n",
            QIS_TOMLLIB_IMPORT + "    version = version_from_tag(tag)\n",
            1,
        )
        content = content.replace(
            '    with tarfile.open(sdists', QIS_WHEEL_SETTINGS + '    with tarfile.open(sdists',
        )
        content = content.replace("    source_paths =", QIS_SDIST_SETTINGS + "    source_paths =")
    if timezone:
        content = content.replace(
            "    if intended > dt.datetime.now(dt.timezone.utc).date():\n", OP_PUBLICATION_DATE,
        )
    return content


def render_workflow(content: str, module: str) -> str:
    """Keep package checks that are already required by the live release workflows."""
    if module == "qis":
        content = content.replace("    timeout-minutes: 45\n", QIS_TIMEOUT)
        step = "      - name: Run the tagged source test suite\n"
        content = content.replace(step, QIS_LOCK_CHECK + step)
        content = content.replace(
            '          "$RUNNER_TEMP/release-wheel-env/bin/python" -I -c "import qis; print(qis.__file__)"\n',
            QIS_WHEEL_SMOKE,
        )
    if module == "factormodels":
        content = content.replace(
            "          uv sync --locked --group test\n",
            "          uv sync --locked --group test --group lint\n",
        )
    if module == "factorlasso":
        step = "      - name: Import the installed wheel outside the checkout\n"
        content = content.replace(
            step, '          python .github/scripts/check_paper_policy.py --artifacts "$RUNNER_TEMP/release-dist"\n' + step,
        )
    return content
