"""Read-only public-surface checks; unavailable network data is never a clean bill of health."""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import re
import shlex
import subprocess
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import license_policy
from release_template_variants import render_guard, render_workflow
from workflow_support import retry_read

REGISTRY = Path(__file__).with_name("public_registry.json")
AGENT_MANIFEST = Path(__file__).with_name("agent_core_manifest.json")
URL_KEYS = {"Homepage", "Documentation", "Repository", "Changelog", "Issues"}


def documentation_url(package: dict, *, distribution: bool = False) -> str:
    """Resolve the profile link, allowing package metadata to pin a different channel."""
    url = package.get("documentation_url", f"https://{package['rtd']}.readthedocs.io/en/latest/")
    if distribution:
        url = package.get("distribution_documentation_url", url)
    if not isinstance(url, str) or re.search(r"\s", url):
        raise ValueError("documentation_url must be an absolute HTTPS URL")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("documentation_url must be an absolute HTTPS URL without credentials")
    return url


def normalized(name: str) -> str:
    """Apply the distribution-name normalization used by package indexes."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement: str) -> str:
    """Read only the leading package name, leaving markers and extras untouched."""
    match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", requirement)
    if not match:
        raise ValueError(f"Invalid requirement: {requirement!r}")
    return normalized(match[0])


def load_registry(path: Path = REGISTRY) -> dict:
    """Load a unique, closed and acyclic approved dependency graph."""
    registry = json.loads(path.read_text(encoding="utf-8"))
    packages = registry["packages"]
    for field in ("repo", "dist", "import", "rtd"):
        if len({p[field].lower() for p in packages}) != len(packages):
            raise ValueError(f"Duplicate registry {field}")
    for package in packages:
        documentation_url(package)
        documentation_url(package, distribution=True)
    graph = {p["import"]: set(p["core"]) | {x for xs in p["extras"].values() for x in xs}
             for p in packages}
    visited, active = set(), set()

    def visit(node: str) -> None:
        if node in active:
            raise ValueError(f"Dependency cycle at {node}")
        if node not in graph:
            raise ValueError(f"Unknown stack module {node}")
        if node in visited:
            return
        active.add(node)
        for child in graph[node]:
            visit(child)
        active.remove(node)
        visited.add(node)

    for node in graph:
        visit(node)
    return registry


def git(root: Path, *args: str) -> str:
    """Run a bounded read-only Git query without refreshing the index."""
    command = ["git", "-c", f"safe.directory={root.resolve().as_posix()}",
               "--no-optional-locks", "-C", str(root), *args]
    return subprocess.run(command, check=True, text=True, encoding="utf-8",
                          capture_output=True, timeout=60).stdout.strip()


def fetch_json(url: str, attempts: int = 3) -> dict | list:
    """Fetch public JSON; retry transport/rate errors and surface failure explicitly."""
    def fetch():
        request = urllib.request.Request(url, headers={"User-Agent": "ArturSepp-conformance/1",
                                                      "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    return retry_read(fetch, attempts=attempts)


def finding(check: str, state: str, detail: str) -> dict:
    """Create a report cell with a stable machine-readable identifier."""
    return {"check": check, "state": state, "detail": detail}


def historical_backlog(package: dict, registry: dict) -> list[dict]:
    """Keep recorded provenance defects visible when current public data is unavailable."""
    return [finding("historical_provenance", "known-gap", f"{version}: {record['reason']} (recorded {record['recorded']}; not refreshed)")
            for version, record in registry.get("historical_release_gaps", {}).get(package["dist"], {}).items()]


def agent_block_digest(source: str) -> str:
    """Hash the generated block including its markers; a current stamp alone is insufficient."""
    blocks = re.findall(r"<!-- ===== SHARED AGENT CORE .*?<!-- ===== SHARED AGENT CORE — end ===== -->", source, re.DOTALL)
    if len(blocks) != 1:
        raise ValueError("Expected exactly one generated agent-core block")
    return hashlib.sha256(blocks[0].encode("utf-8")).hexdigest()


def render_release_template(name: str, package: dict) -> str:
    """Render reviewed registry variances identically for generation and checking."""
    content = (Path(__file__).with_name("templates") / name).read_text(encoding="utf-8")
    profile = package.get("release_test_profile")
    if profile not in (None, "windows-numerical", "op-riskbudget"):
        raise ValueError(f"Unknown release test profile: {profile}")
    if profile == "op-riskbudget" and package["import"] != "optimalportfolios":
        raise ValueError("The riskbudget release profile belongs to optimalportfolios")
    timezone = package.get("release_timezone")
    if timezone not in (None, "Europe/Zurich"):
        raise ValueError(f"Unreviewed release timezone: {timezone}")
    navigation = package.get("release_navigation_check", False)
    if not isinstance(navigation, bool) or (navigation and package["import"] != "factormodels"):
        raise ValueError("The reviewed navigation check belongs to factormodels")
    if name == "release_guard.py":
        return render_guard(content, package["import"], timezone)
    if name != "release.yml":
        return content

    def sdk_install(interpreter: str) -> str:
        sdk = package.get("release_external_sdk")
        if not sdk:
            return ""
        return (
            f"          uv pip install --python {interpreter} "
            f"--index-url={shlex.quote(sdk['index_url'])} {shlex.quote(sdk['requirement'])}\n"
        )

    numerical = profile == "windows-numerical"
    replacements = {
        "PROJECT_SDK": sdk_install(".venv"),
        "DOCS_SDK": sdk_install('"$UV_PROJECT_ENVIRONMENT/bin/python"'),
        "WHEEL_SDK": sdk_install('"$RUNNER_TEMP/release-wheel-env/bin/python"'),
        "PROJECT_NAVIGATION": (
            "      - name: Verify advertised navigation against the tagged source\n"
            "        run: python tools/check_navigation_refs.py --require-current-source\n"
        ) if navigation else "",
        "PYTEST_ARGS": ' -m "not slow"' if numerical else "",
        "NUMERICAL_JOB": (
            Path(__file__).with_name("templates") / "release_windows_numerical.yml"
        ).read_text(encoding="utf-8") if numerical else "",
        "PUBLISH_NEEDS": "[validate, windows-numerical]" if numerical else "validate",
        "RELEASE_NEEDS": "[validate, windows-numerical, publish]" if numerical else "[validate, publish]",
        "RELEASE_GATE": " && needs.windows-numerical.result == 'success'" if numerical else "",
        "PROJECT_ENV": "  TZ: Europe/Zurich\n" if timezone else "",
        "PROJECT_EXTRA_TESTS": (
            Path(__file__).with_name("templates") / "release_op_riskbudget.yml"
        ).read_text(encoding="utf-8") if profile == "op-riskbudget" else "",
    }
    for key, value in replacements.items():
        content = content.replace("{{" + key + "}}", value)
    for key, value in (("DIST", package["dist"]), ("IMPORT", package["import"]), ("TIER", package["tier"])):
        content = content.replace("{{" + key + "}}", value)
    return render_workflow(content, package["import"])


# VolTradingStrats v0.4.0 builds and tests the tagged source and verifies its
# artifacts in one workflow. No separate tag publisher is part of that release.
VTS_RELEASE_FILES = {
    ".github/workflows/release.yml": "eb1fb3063ddc108bd426fe6803d8f7d40a417d931bfac434b55fc06a23812059",
    ".github/scripts/release_guard.py": "f779a99854df256da5c68eb078bc46ca1175528d56314b212fcd04cc6c8b21e2",
    ".github/scripts/publish_tag.py": None,
}


def generated_release_drift(root: Path, package: dict) -> list[str]:
    """Compare generated source content, including edits which preserve an old stamp."""
    errors = []
    if package["import"] == "vol_trading_strats":
        for relative, expected in VTS_RELEASE_FILES.items():
            path = root / relative
            if path.is_symlink() or (expected is None and path.exists()):
                errors.append(relative)
            elif expected is not None:
                if not path.is_file() or hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest() != expected:
                    errors.append(relative)
        return errors
    for name, relative in (("release.yml", ".github/workflows/release.yml"),
                           ("release_guard.py", ".github/scripts/release_guard.py"),
                           ("publish_tag.py", ".github/scripts/publish_tag.py")):
        expected = render_release_template(name, package)
        target = root / relative
        if not target.exists() or target.read_text(encoding="utf-8") != expected:
            errors.append(relative)
    return errors


def offline_checks(root: Path, package: dict, registry: dict) -> list[dict]:
    """Check source metadata, approved graph, import bans and tracked hygiene."""
    # Metadata collectors import this module in a standard-library-only environment.
    from harden_public_workflows import workflow_retry_drift

    result = []
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    metadata = project["project"]
    mismatches = []
    if normalized(metadata["name"]) != normalized(package["dist"]):
        mismatches.append("distribution name")
    if metadata["description"] != package["summary"]:
        mismatches.append("summary")
    if set(metadata.get("urls", {})) != URL_KEYS | set(package.get("extra_url_keys", [])):
        mismatches.append("URL key set")
    expected_docs = documentation_url(package, distribution=True).rstrip("/")
    if metadata.get("urls", {}).get("Documentation", "").rstrip("/") != expected_docs:
        mismatches.append("canonical Documentation URL")
    result.append(finding("source_metadata", "fail" if mismatches else "pass", ", ".join(mismatches) or "registry matches"))
    imports = {normalized(p["dist"]): p["import"] for p in registry["packages"]}
    own = package["import"]

    def edges(requirements: list[str]) -> set[str]:
        return {imports[requirement_name(req)] for req in requirements
                if requirement_name(req) in imports and imports[requirement_name(req)] != own}

    errors = []
    if edges(metadata.get("dependencies", [])) != set(package["core"]):
        errors.append("core dependency edges differ from approved registry")
    extras = metadata.get("optional-dependencies", {})
    for extra in extras.keys() | package["extras"].keys():
        if edges(extras.get(extra, [])) != set(package["extras"].get(extra, [])):
            errors.append(f"extra {extra}: dependency edges differ")
    allowed = set(package["core"]) | {x for xs in package["extras"].values() for x in xs}
    expected_bans = set(imports.values()) - allowed - {own}
    lint = project.get("tool", {}).get("ruff", {}).get("lint", {})
    actual_bans = set(lint.get("flake8-tidy-imports", {}).get("banned-api", {}))
    missing = expected_bans - actual_bans
    if missing:
        errors.append("missing import bans: " + ", ".join(sorted(missing)))
    # Independently inspect core source: a stale Ruff stamp or a broad ignore cannot hide an edge.
    for path in sorted((root / "src" / own).rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        except (SyntaxError, UnicodeError) as error:
            errors.append(f"{path.relative_to(root)}: cannot inspect syntax: {error}")
            continue
        parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
        for node in ast.walk(tree):
            names = ([a.name.split('.')[0] for a in node.names] if isinstance(node, ast.Import)
                     else [node.module.split('.')[0]] if isinstance(node, ast.ImportFrom) and node.module and not node.level
                     else [])
            for name in set(names) & expected_bans:
                exceptions = [entry for entry in package.get("development_imports", [])
                              if entry["path"] == path.relative_to(root).as_posix() and name in entry["modules"]]
                scopes, parent = [], parents.get(node)
                while parent is not None:
                    if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        scopes.append(parent.name)
                    parent = parents.get(parent)
                if any("function" not in entry or entry["function"] in scopes for entry in exceptions):
                    continue
                errors.append(f"{path.relative_to(root)}:{node.lineno}: forbidden import {name}")
    result.append(finding("dependency_graph", "fail" if errors else "pass", "; ".join(errors) or "declared and imported stack edges allowed"))
    tracked = git(root, "ls-files").splitlines()
    hygiene = ["tracked IDE files" for x in tracked if x.startswith(".idea/")][:1]
    if not (root / ".gitattributes").exists():
        hygiene.append("missing .gitattributes")
    agent = (root / "AGENTS.md").read_text(encoding="utf-8") if (root / "AGENTS.md").exists() else ""
    version = package.get("agent_core_version", registry["agent_core_version"])
    if f"agent core v{version}" not in agent:
        hygiene.append(f"agent core stamp differs from v{version}")
    manifest = json.loads(AGENT_MANIFEST.read_text(encoding="utf-8"))
    try:
        if manifest["version"] != registry["agent_core_version"] or agent_block_digest(agent) != manifest["sha256"][package["local_dir"]]:
            hygiene.append("agent core content differs from reviewed manifest")
    except ValueError as error:
        hygiene.append(str(error))
    for name in ("AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "CITATION.cff", "CHANGELOG.md"):
        if not (root / name).exists():
            hygiene.append(f"missing {name}")
    result.append(finding("hygiene", "fail" if hygiene else "pass", "; ".join(hygiene) or "required source files present"))
    workflows = []
    for path in sorted((root / ".github/workflows").glob("*.y*ml")):
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r"""(?m)^[ \t]*(?:-[ \t]+)?uses:[ \t]*["']?([^\s#"'\r\n]+)""", source):
            action = match[1]
            if not action.startswith("./") and not re.fullmatch(r"[^@]+@[0-9a-f]{40}", action):
                workflows.append(f"{path.name}: mutable action {action}")
    result.append(finding("action_pins", "fail" if workflows else "pass", "; ".join(workflows) or "external actions pinned to full SHA"))
    retry_problems = workflow_retry_drift(root)
    result.append(finding("workflow_retries", "fail" if retry_problems else "pass",
                          "; ".join(retry_problems) or "bounded HTTP and artifact reads configured"))
    generated = generated_release_drift(root, package)
    result.append(finding("release_templates", "fail" if generated else "pass", ", ".join(generated) or "release files match reviewed content"))
    return result


def release_checks(root: Path, package: dict, pypi: dict, since: str, known_gaps: dict | None = None) -> list[dict]:
    """Check every recent PyPI release against its tag; main may intentionally be ahead."""
    result = []
    known_gaps = known_gaps or {}
    for version, files in pypi.get("releases", {}).items():
        if not files or (version not in known_gaps and max(f.get("upload_time_iso_8601", f.get("upload_time", "")) for f in files)[:10] < since):
            continue
        if version in known_gaps:
            # An existing version tag alone cannot close documented artifact-provenance gaps.
            result.append(finding("historical_provenance", "known-gap", f"{version}: {known_gaps[version]['reason']}"))
            continue
        tag = f"v{version}"
        if not re.fullmatch(r"v\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?(?:\.post\d+)?(?:\.dev\d+)?", tag):
            result.append(finding("published_tag", "unknown", f"{version}: unsupported historical version syntax"))
            continue
        try:
            tagged = tomllib.loads(git(root, "show", f"refs/tags/{tag}:pyproject.toml"))["project"]
        except (subprocess.SubprocessError, ValueError):
            result.append(finding("published_tag", "fail", f"{version}: missing or unreadable {tag}"))
            continue
        if tagged["version"] != version or normalized(tagged["name"]) != normalized(package["dist"]):
            result.append(finding("published_tag", "fail", f"{tag}: metadata identifies {tagged['name']} {tagged['version']}"))
        else:
            result.append(finding("published_tag", "pass", f"{tag}: matches published version"))
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    current = project["version"]
    published = bool(pypi.get("releases", {}).get(current))
    result.append(finding("development_state", "pass", f"main/source {current}: " + ("published" if published else "prepared/unpublished; GitHub Release page optional")))
    return result


def network_checks(root: Path, package: dict, registry: dict, fetch=fetch_json) -> list[dict]:
    """Collect independent services so an unavailable API does not hide other findings."""
    result = []
    try:
        data = fetch(f"https://pypi.org/pypi/{package['dist']}/json")
        if not isinstance(data, dict) or not isinstance(data.get("releases"), dict) or not isinstance(data.get("info"), dict):
            raise ValueError("unexpected PyPI response")
        result.extend(release_checks(root, package, data, registry["history_since"],
                                     registry.get("historical_release_gaps", {}).get(package["dist"], {})))
        info = data["info"]
        urls = info.get("project_urls") or {}
        expected_docs = documentation_url(package, distribution=True).rstrip("/")
        stale = (info.get("summary") != package["summary"]
                 or set(urls) != URL_KEYS | set(package.get("extra_url_keys", []))
                 or urls.get("Documentation", "").rstrip("/") != expected_docs)
        result.append(finding("pypi_metadata", "fail" if stale else "pass", "latest published metadata differs; requires next release" if stale else "latest published summary and URL keys match"))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        result.append(finding("pypi", "unknown", str(error)))
        result.extend(historical_backlog(package, registry))
    try:
        data = fetch(f"https://api.github.com/repos/{registry['owner']}/{package['repo']}")
        if not isinstance(data, dict) or "description" not in data or "topics" not in data:
            raise ValueError("unexpected GitHub response")
        errors = []
        if data["description"] != package["summary"]:
            errors.append("description")
        if (data.get("homepage") or "").rstrip("/") != documentation_url(package).rstrip("/"):
            errors.append("homepage")
        if not set(package["topics"]).issubset(data["topics"]):
            errors.append("required topics")
        result.append(finding("github_about", "fail" if errors else "pass", ", ".join(errors) or "description, homepage and required topics match"))
    except (OSError, ValueError, KeyError) as error:
        result.append(finding("github", "unknown", str(error)))
    return result


def write_reports(report: dict, output: Path) -> None:
    """Write timestamped JSON plus readable Markdown without hiding unknowns."""
    output.mkdir(parents=True, exist_ok=True)
    (output / "CONFORMANCE.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = ["# Public package conformance", "", f"Observed: {report['observed_at']} · mode: {report['mode']}", "",
             "GitHub Release pages are optional. Unpublished source versions are preparation states.", "",
             "| Package | Pass | Fail | Known gap | Unknown | Findings |", "|---|---:|---:|---:|---:|---|"]
    for package in report["packages"]:
        checks = package["checks"]
        counts = [sum(c["state"] == state for c in checks) for state in ("pass", "fail", "known-gap", "unknown")]
        notes = "; ".join(f"{c['check']}: {c['detail']}" for c in checks if c["state"] != "pass") or "checked contracts pass"
        lines.append(f"| {package['dist']} | {counts[0]} | {counts[1]} | {counts[2]} | {counts[3]} | {notes.replace('|', '/').replace(chr(10), ' ')} |")
    if "runtime_license" in report:
        licence = report["runtime_license"]
        lines += ["", f"Recorded runtime licence review: **{licence['state']}** — {licence['detail']}"]
        lines.extend(f"- {item}" for item in licence.get("receipt", {}).get("qualifications", []))
    lines += ["", "This report checks the implemented contracts only; it does not certify numerical correctness, live docs, or release artifact provenance.", ""]
    (output / "CONFORMANCE.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    """Inspect existing local clones; network collection is explicit."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repos-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("."))
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--fail-on-drift", action="store_true")
    parser.add_argument("--license-inspect", type=Path, help="Saved runtime-only pip inspect JSON")
    parser.add_argument("--license-review", type=Path, help="Independently reviewed exact-runtime evidence JSON")
    parser.add_argument("--license-site", type=Path, help="Matching installation's site-packages directory")
    args = parser.parse_args()
    licence_inputs = (args.license_inspect, args.license_review, args.license_site)
    if any(licence_inputs) and not all(licence_inputs):
        parser.error("--license-inspect, --license-review and --license-site must be supplied together")
    registry = load_registry()
    report = {"observed_at": dt.datetime.now(dt.UTC).isoformat(), "mode": "online" if args.online else "offline", "packages": []}
    for package in registry["packages"]:
        root = args.repos_root / package["local_dir"]
        try:
            checks = offline_checks(root, package, registry)
            if args.online:
                checks += network_checks(root, package, registry)
            else:
                checks.append(finding("public_state", "unknown", "network collection disabled"))
                checks.extend(historical_backlog(package, registry))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            checks = [finding("source", "unknown", str(error))]
        report["packages"].append({"dist": package["dist"], "checks": checks})
    licence = finding("recorded_runtime_license", "unknown", "No runtime evidence supplied; source metadata checks do not establish a runtime licence claim.")
    if all(licence_inputs):
        try:
            receipt = license_policy.check_files(*licence_inputs)
            licence = finding("recorded_runtime_license", "pass", f"{receipt['runtime_count']} packages in the exact reviewed runtime; explicit compiler/vendor qualifications retained.")
            licence["receipt"] = receipt
        except (OSError, ValueError, KeyError, TypeError) as error:
            licence = finding("recorded_runtime_license", "fail", str(error))
    report["runtime_license"] = licence
    write_reports(report, args.output)
    failures = sum(c["state"] == "fail" for p in report["packages"] for c in p["checks"])
    unknowns = sum(c["state"] == "unknown" for p in report["packages"] for c in p["checks"])
    known = sum(c["state"] == "known-gap" for p in report["packages"] for c in p["checks"])
    print(f"{len(report['packages'])} packages checked; {failures} failed contracts; {known} known gaps; {unknowns} unknown; reports in {args.output}")
    return int(licence["state"] == "fail" or (args.fail_on_drift and failures > 0))


if __name__ == "__main__":
    raise SystemExit(main())
