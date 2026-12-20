"""Read-only audit of a portfolio's external Python root. Never import a scanned package."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

METADATA = (".dist-info", ".egg-info", ".egg-link")
SITE = ("lib", "site-packages")
# Package-owned metadata, only at these exact levels inside an installation.
VENDORS = {("setuptools", "_vendor"), ("pip", "_vendor"), ("py", "_vendored_packages")}


def fingerprint(names):
    """Fingerprint the direct metadata names, including versions, independent of directory order."""
    return hashlib.sha256(
        "\n".join(sorted(n.casefold() for n in names)).encode()
    ).hexdigest()


def distribution(name):
    stem = name.rsplit(".", 1)[0]
    if not name.casefold().endswith(".egg-link"):
        # Legacy egg metadata can also end in a Python tag, e.g. foo-1.0-py3.12.
        stem = re.sub(r"-py\d+(?:\.\d+)*$", "", stem, flags=re.IGNORECASE)
        base, _, version = stem.rpartition("-")
        if base and version[:1].isdigit():
            stem = base
    return re.sub(r"[-_.]+", "-", stem).casefold()


def exceptions(path, registered):
    """Validate optional, exact paths for reviewed environments and package installations."""
    extra, retained = set(), {}
    try:
        entries = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return extra, retained
    if not isinstance(entries, list):
        raise TypeError(f"Expected a list of reviewed paths in {path}")
    for row in entries:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str):
            raise TypeError(f"Invalid path record in {path}")
        parts = tuple(row["path"].casefold().split("/"))
        if (
            any(
                not re.fullmatch(r"[a-z0-9_][a-z0-9_.+-]*", part) or part.endswith(".")
                for part in parts
            )
            or not isinstance(row.get("reason"), str)
            or not row["reason"].strip()
        ):
            raise ValueError(
                f"Expected an exact relative path and reason: {row['path']}"
            )
        if len(parts) == 1:
            if (
                parts[0] in registered | extra
                or parts[0].endswith("check312")
                or set(row) != {"path", "reason"}
            ):
                raise ValueError(f"Invalid additional environment: {row['path']}")
            extra.add(parts[0])
        else:
            digest = row.get("metadata_sha256")
            if (
                parts in retained
                or parts[1:] == SITE
                or not isinstance(digest, str)
                or not re.fullmatch("[a-f0-9]{64}", digest)
                or set(row) != {"path", "reason", "metadata_sha256"}
            ):
                raise ValueError(f"Invalid retained installation: {row['path']}")
            retained[parts] = digest
    if any(parts[0] not in registered | extra for parts in retained):
        raise ValueError(
            "Retained package directory has no approved parent environment"
        )
    return extra, retained


def inventory(root, issues):
    """Walk once, without following directory links or executing discovery hooks."""
    environments, scratch = set(), set()
    installs = defaultdict(list)
    pending = [root]
    while pending:
        folder = pending.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                name = entry.name.casefold()
                if entry.is_symlink() or entry.is_junction():
                    issues.append(f"link not followed, inspect manually: {entry.path}")
                    continue
                is_dir = entry.is_dir(follow_symlinks=False)
                if is_dir:
                    pending.append(Path(entry.path))
                    if folder == root and name.endswith("check312"):
                        scratch.add(Path(entry.path))
                if name == "pyvenv.cfg" and not is_dir:
                    environments.add(folder)
                elif (
                    name == "python.exe"
                    and folder.name.casefold() == "scripts"
                    and not is_dir
                ):
                    environments.add(folder.parent)
                elif name.endswith(METADATA):
                    installs[folder].append(entry.name)
    return environments, scratch, installs


def audit(root, primary, policy):
    registered = {name.casefold(): name for name in primary}
    extra, retained = exceptions(policy, set(registered))
    if root.is_symlink() or root.is_junction():
        raise ValueError(f"Refusing linked Python root: {root}")
    issues = []
    environments, scratch, installs = inventory(root, issues)
    approved = set(registered) | extra
    present = set()
    for folder in sorted(environments | scratch):
        if folder in scratch:
            issues.append(f"temporary check directory remains: {folder}")
        elif folder.parent != root:
            issues.append(f"nested or misplaced Python environment: {folder}")
        elif folder.name.casefold() not in approved:
            issues.append(f"unregistered top-level Python environment: {folder}")
        else:
            present.add(folder.name.casefold())
    for missing in sorted(registered.keys() - present):
        issues.append(
            f"registered environment is missing: {root / registered[missing]}"
        )

    # Compare unapproved targets only with their own interpreter's installed versions.
    normal = {
        path.parent.parent: {marker.casefold() for marker in markers}
        for path, markers in installs.items()
        if path.name.casefold() == "site-packages"
        and path.parent.name.casefold() == "lib"
        and path.parent.parent in environments
    }
    retained_count = 0
    for folder, metadata in sorted(installs.items()):
        parts = tuple(p.casefold() for p in folder.relative_to(root).parts)
        if parts[-2:] in VENDORS:
            owner = installs.get(folder.parent.parent, ())
            if any(distribution(marker) == parts[-2] for marker in owner):
                continue
        names = defaultdict(list)
        for marker in metadata:
            names[distribution(marker)].append(marker)
        for pkg, markers in sorted(names.items()):
            if len(markers) > 1:
                issues.append(
                    f"duplicate distribution {pkg} in {folder}: {', '.join(sorted(markers))}"
                )
        if parts[-2:] == SITE and folder.parent.parent in environments:
            continue  # An unapproved or nested environment was already reported above.
        digest = fingerprint(metadata)
        if retained.get(parts) == digest:
            retained_count += 1
            continue
        problem = "changed retained" if parts in retained else "unexpected"
        owner = root / folder.relative_to(root).parts[0] if parts else root
        same = normal.get(owner, set()).intersection(m.casefold() for m in metadata)
        sample = ", ".join(sorted(metadata)[:3])
        issues.append(
            f"{problem} package installation: {folder} (metadata markers: {len(metadata)}, "
            f"{len(same)} also in primary site-packages, sample: {sample}, metadata_sha256={digest})"
        )
    summary = (
        f"{len(present)} top-level environments, {retained_count} retained package "
        f"directories, {len(installs)} metadata locations under {root}"
    )
    return summary, sorted(issues)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--registry", type=Path, required=True)
    cli.add_argument("--exceptions", type=Path, required=True)
    args = cli.parse_args()
    try:
        registry = json.loads(args.registry.read_text(encoding="utf-8-sig"))
        root = Path(registry["external_environment_root"])
        names = [entry["python_environment"] for entry in registry["repositories"]]
        summary, issues = audit(root, names, args.exceptions)
    except (OSError, TypeError, ValueError, KeyError) as exc:
        print(f"Python inventory incomplete: {exc}")
        return 1
    print(f"Python inventory: {summary}")
    for problem in issues:
        print(f" - {problem}")
    if issues:
        print(
            "Review references and reproduction requirements before any cleanup. No files were removed."
        )
    return int(bool(issues))


if __name__ == "__main__":
    sys.exit(main())
