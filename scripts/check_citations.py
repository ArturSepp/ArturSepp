"""Read-only citation checks for the public ArturSepp repositories."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import quote

import build_publications as master
import yaml
from citation_checks import Catalogue, Result
from workflow_support import DELAYS, backoff, permanent_git_error

REGISTRY = Path(__file__).with_name("public_registry.json")
CFF_EXCLUSIONS = json.loads(
    REGISTRY.with_name("citation_exclusions.json").read_text(encoding="utf8")
)
PROFILE = "ArturSepp"
FORK = "awesome-quant"
ENTRY = re.compile(r"(?im)^[ \t]*@([a-z]+)\s*\{\s*([^,\s{}]+)\s*,")
FIELD = re.compile(r"([a-z][\w-]*)\s*=\s*", re.IGNORECASE)
SKIP = {
    ".github",
    ".githooks",
    "agents",
    "tests",
    "test",
    "drafts",
    "archive",
    "archives",
    "vendor",
    "build",
    "_build",
    "dist",
    "submission",
}


def bib_fields(text, pos):
    """Parse braced, quoted and bare values in the stack's BibTeX examples."""
    fields = {}
    while True:
        pos = re.compile(r"(?:\s|%[^\n]*)*").match(text, pos).end()
        if text[pos : pos + 1] == "}":
            return fields, pos + 1
        match = FIELD.match(text, pos)
        if not match:
            raise ValueError("expected a field name and '='")
        name, pos = match[1].lower(), match.end()
        if name in fields:
            raise ValueError(f"duplicate field {name}")
        opening = text[pos : pos + 1]
        if opening in ('"', "{"):
            start = pos = pos + 1
            depth = 0
            while pos < len(text):
                ch = text[pos]
                if ch == "\\":
                    pos += 2
                    continue
                if not depth and ch == ("}" if opening == "{" else '"'):
                    break
                depth += (ch == "{") - (ch == "}")
                pos += 1
            if pos >= len(text):
                raise ValueError(f"unclosed value for {name}")
            value = text[start:pos]
            pos += 1
        else:
            value = re.compile(r"[^,\s}]+").match(text, pos)
            if value is None:
                raise ValueError(f"empty value for {name}")
            pos, value = value.end(), value[0]
        fields[name] = " ".join(value.split())
        pos = re.compile(r"\s*").match(text, pos).end()
        if text[pos : pos + 1] == ",":
            pos += 1
        elif text[pos : pos + 1] != "}":
            raise ValueError(f"missing comma or closing brace after {name}")


def bibtex(catalogue, result, text, standalone):
    """Mask entries before prose matching, preserving the source line numbers."""
    result_text, start, seen = [], 0, set()
    for header in ENTRY.finditer(text):
        if header.start() < start:
            continue
        kind, label = header[1].lower(), header[2]
        line = text.count("\n", 0, header.start()) + 1
        if standalone and label.lower() in seen:
            result.report(line, label, "duplicate key", label, "unique BibTeX key")
        seen.add(label.lower())
        try:
            fields, end = bib_fields(text, header.end())
        except ValueError as exc:
            result.report(line, label, "BibTeX", str(exc), "valid citation")
            continue
        catalogue.record(result, line, label, kind, fields, "BibTeX")
        result_text.extend([text[start : header.start()], "\n" * text.count("\n", header.start(), end)])
        start = end
    result_text.append(text[start:])
    if standalone:
        masked = "".join(result_text)
        for m in re.finditer(r"(?im)^[ \t]*@(article|unpublished|misc|report)\b", masked):
            result.report(
                masked.count("\n", 0, m.start()) + 1, "-", "BibTeX", m[0], "a complete braced entry"
            )
    return "".join(result_text)


class CffLoader(yaml.SafeLoader):
    """Preserve mapping line numbers without guessing from repeated titles."""

    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise ValueError(f"duplicate CFF field at line {node.start_mark.line + 1}")
        mapping["_line"] = node.start_mark.line + 1
        return mapping


def reviewed_reference(catalogue, result, item):
    """Only an exact CFF reference at the reviewed location can leave the advisory queue."""
    for rule in CFF_EXCLUSIONS:
        if (result.repo, result.path) != (rule["repository"], rule["path"]):
            continue
        reference = rule["reference"]
        if item.get("title") != reference["title"]:
            continue
        if catalogue.identify("", item):
            return False
        # Discard only the source positions inserted by CffLoader. Extra fields,
        # including a newly assigned DOI or public URL, must trigger another review.
        record = {k: v for k, v in item.items() if k != "_line"}
        record["authors"] = [
            {k: v for k, v in author.items() if k != "_line"} for author in item.get("authors", [])
        ]
        if record != reference or any(
            ex["title"] == item["title"] for ex in result.reviewed_exclusions
        ):
            result.report(
                item["_line"],
                "unmatched",
                "reviewed reference",
                item["title"],
                "Review changed or repeated reference",
                level="review",
            )
        else:
            result.reviewed_exclusions.append(
                {
                    "path": result.path,
                    "line": item["_line"],
                    "title": item["title"],
                    "reason": rule["reason"],
                }
            )
        return True
    return False


def cff(catalogue, result, text):
    data = yaml.load(text, Loader=CffLoader)
    if not isinstance(data, dict) or "cff-version" not in data:
        raise ValueError("expected CITATION.cff metadata")
    records = [(item, False) for item in data.get("references", [])]
    if "preferred-citation" in data:
        records.append((data["preferred-citation"], True))
    for item, preferred in records:
        if not isinstance(item, dict):
            raise TypeError("invalid CFF reference")
        if not preferred and reviewed_reference(catalogue, result, item):
            continue
        if item.get("type") in {"software", "dataset"}:
            continue
        values = {k: str(v) for k, v in item.items()}
        values["author"] = " and ".join(
            f"{a.get('family-names', a.get('name', ''))}, {a.get('given-names', '')}"
            for a in item.get("authors", [])
        )
        values["note"] = values.get("notes", "")
        values["number"] = values.get("issue", "")
        if "start" in values:
            values["pages"] = values["start"]
            if values.get("end") and values["end"] != values["start"]:
                values["pages"] += "--" + values["end"]
        catalogue.record(result, item["_line"], "", item.get("type"), values, "CFF")


def scan_file(catalogue, result, path, text):
    result.path = path
    result.files += 1
    if path.lower().endswith(".cff"):
        return cff(catalogue, result, text)
    if path.endswith(".json"):
        doc = json.loads(text)
        snapshot = path.endswith("research_impact.json")
        records = doc["records"] if snapshot else doc.get("papers", {}).values()
        for item in records:
            title = item.get("title", "")
            offset = text.find(json.dumps(title, ensure_ascii=False))
            line = text.count("\n", 0, max(offset, 0)) + 1
            catalogue.inventory(result, line, item, snapshot)
        return
    if path.lower().endswith(".ipynb"):
        text = "\n\n".join(
            "".join(cell["source"])
            for cell in json.loads(text)["cells"]
            if cell.get("cell_type") in {"markdown", "code"}
        )
    standalone = path.lower().endswith(".bib")
    if standalone or "@" in text:
        text = bibtex(catalogue, result, text, standalone)
    if standalone or (
        not re.search(r"sepp|10\.\d{4}|arxiv|ssrn", text, re.IGNORECASE)
        and not catalogue.title_re.search(text)
    ):
        return
    # Keep list items and table rows separate. Continuation lines belong to the same item.
    if text.startswith("---\n") and "\n---\n" in text:
        header, text = text[4:].split("\n---\n", 1)
        text = "\n" * (header.count("\n") + 3) + text
    chunk = []
    lines = text.splitlines()
    for line, value in enumerate([*lines, ""], 1):
        if (
            not value.strip()
            and chunk
            and line < len(lines)
            and re.match(r"(?i)^(?:working paper · |published version: |publisher: )", lines[line])
        ):
            chunk.append("")
            continue
        if chunk and (
            not value.strip()
            or len(chunk) >= 10
            or re.match(r"^\s*(?:[-*+] |\d{1,2}\. |\||#|>>> )", value)
        ):
            catalogue.prose(result, line - len(chunk), "\n".join(chunk))
            chunk = []
        if value.strip():
            chunk.append(value)


def eligible(path):
    p = Path(path)
    if set(p.parts) & SKIP or p.name.lower() in {
        "agents.md",
        "changelog.md",
        "changes.md",
        "release_notes.md",
        "paper.md",
    }:
        # docs/paper.md is the trend-following citation guide.
        return path == "docs/paper.md"
    if path.startswith("papers/"):
        return p.name == "README.md"
    if path in {
        "docs/audit/research_impact.json",
        "tools/docs_inventory.json",
        "scripts/docs_inventory.json",
    }:
        return True
    if path.startswith(("docs/audit/", "scripts/templates/")):
        return False
    return p.suffix.lower() in {".md", ".rst", ".py", ".ipynb", ".bib", ".cff"}


def git(root, *args, data=None):
    return subprocess.run(
        ["git", "-C", str(root), *args], input=data, capture_output=True, check=True, timeout=90
    ).stdout


def sources(root, revision):
    """Read regular Git files only. Never import or run code from scanned projects."""
    if revision:
        index = git(root, "ls-tree", "-rz", revision)
    else:
        index = git(root, "ls-files", "--stage", "-z")
    selected = []
    for item in index.split(b"\0"):
        if not item:
            continue
        info, raw = item.split(b"\t", 1)
        name = raw.decode()
        if not eligible(name) or (
            root == master.ROOT and name in {"publications.bib", "docs/publications.md"}
        ):
            continue
        mode, second, third = info.split()
        if not revision and third != b"0":
            raise ValueError(f"unmerged path {name}")
        if mode not in {b"100644", b"100755"}:
            continue
        selected.append((name, third if revision else second))
    if revision:
        payload = b"".join(oid + b"\n" for _, oid in selected)
        objects = git(root, "cat-file", "--batch", data=payload)
        pos = 0
        for name, oid in selected:
            header = objects.index(b"\n", pos)
            sha, kind, length = objects[pos:header].split()
            if sha != oid or kind != b"blob":
                raise ValueError(f"missing Git blob {name}")
            pos = header + 1
            yield name, objects[pos : pos + int(length)]
            pos += int(length) + 1
    else:
        for name, _ in selected:
            file = root / name
            if file.is_symlink() or not file.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"invalid tracked path {name}")
            yield name, file.read_bytes()


def scan(catalogue, result, root, ref):
    if not root.is_dir():
        raise FileNotFoundError(root)
    if git(root, "rev-parse", "--show-prefix").strip():
        raise ValueError("expected a repository root")
    revision = git(root, "rev-parse", "--verify", ref or "HEAD").decode().strip()
    result.revision = revision if ref else f"working tree at {revision}"
    found_cff = False
    for path, raw in sources(root, revision if ref else None):
        found_cff |= path == "CITATION.cff"
        try:
            scan_file(catalogue, result, path, raw.decode("utf-8-sig").replace("\r\n", "\n"))
        except (ValueError, TypeError, AttributeError, KeyError, yaml.YAMLError) as exc:
            result.report(1, "-", "parse", str(exc), "readable citation source")
    if not result.files:
        raise ValueError("no eligible tracked files")
    if result.repo not in (PROFILE, FORK) and not found_cff:
        result.path = "CITATION.cff"
        result.report(1, "-", "missing file", None, "tracked package citation metadata")


def registry():
    packages = json.loads(REGISTRY.read_text(encoding="utf-8"))["packages"]
    repos = {p["repo"]: p["local_dir"] for p in packages}
    if len(repos) != len(packages):
        raise ValueError("duplicate public repository")
    repos.update({PROFILE: PROFILE, FORK: FORK})
    for value in [*repos, *repos.values()]:
        if not re.fullmatch(r"[a-zA-Z0-9][\w.-]*", value):
            raise ValueError(f"unexpected repository name {value!r}")
    return repos


def collect(repo, target):
    """Fetch only the current public tree. No credentials, submodules or checkout hooks."""
    url = f"https://github.com/{PROFILE}/{repo}.git"
    for attempt in range(len(DELAYS) + 1):
        location = target / f"{repo}-{attempt}"
        try:
            command = subprocess.run(
                ["git", "clone", "--no-checkout", "--no-tags", "--depth=1", "--", url, str(location)],
                capture_output=True,
                timeout=120,
                text=True,
                check=False,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            )
        except subprocess.TimeoutExpired:
            command = None
        if command and command.returncode == 0:
            return location
        if permanent_git_error(command) or attempt == len(DELAYS):
            break
        backoff(repo, attempt)
    raise OSError(f"could not collect {repo}")


def run(source, repos_root, mode, selected):
    catalogue = Catalogue(source)
    repos = registry()
    unknown = set(selected) - repos.keys()
    if unknown:
        raise ValueError("unknown public repositories: " + ", ".join(sorted(unknown)))
    results = []
    for name, local in repos.items():
        if selected and name not in selected:
            continue
        result = Result(name)
        try:
            if name == PROFILE:
                scan(catalogue, result, master.ROOT, "HEAD" if mode != "worktree" else None)
                page = (
                    master.PAGE.read_text(encoding="utf-8")
                    if mode == "worktree"
                    else git(master.ROOT, "show", "HEAD:docs/publications.md").decode("utf-8")
                )
                if page != master.render(source):
                    result.path = "docs/publications.md"
                    result.report(
                        1,
                        "-",
                        "generated page",
                        "out of date",
                        "regenerate with scripts/build_publications.py",
                    )
            elif mode == "github":
                with tempfile.TemporaryDirectory(prefix="citations-") as tmp:
                    scan(catalogue, result, collect(name, Path(tmp)), "HEAD")
            else:
                root = repos_root / local
                if not root.is_dir():
                    root = repos_root / name
                scan(catalogue, result, root, "HEAD" if mode == "head" else None)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            result.path = ""
            result.report(1, "-", "coverage", str(exc), "complete repository scan", level="incomplete")
        results.append(result.export())
    return {
        "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "catalogue_size": len(catalogue.entries),
        "mode": mode,
        "repositories": results,
    }


def summarize(report):
    totals = Counter()
    for repo in report["repositories"]:
        issues = repo["findings"]
        totals.update(item["level"] for item in issues)
        exclusions = repo.get("reviewed_exclusions", [])
        totals["excluded"] += len(exclusions)
        print(
            f"{repo['repository']}: {repo['files']} files, {len(repo['keys'])} catalogue papers, "
            f"{sum(repo['checks'].values())} checks"
        )
        for ex in exclusions:
            print(f"  excluded {repo['repository']}/{ex['path']}:{ex['line']} {ex['title']}")
        for i in issues:
            print(
                f"  {i['level']} {repo['repository']}/{i['path']}:{i['line']} "
                f"[{i['key']}] {i['field']}: {i['found']} -> {i['expected']}"
            )
    print(
        f"{len(report['repositories'])} repositories, {report['catalogue_size']} papers, "
        f"{totals['error']} errors, {totals['review']} for review, "
        f"{totals['incomplete']} incomplete scan{'s' if totals['incomplete'] != 1 else ''}, "
        f"{totals['excluded']} reviewed exclusion{'s' if totals['excluded'] != 1 else ''}"
    )
    return 2 if totals["incomplete"] else int(bool(totals["error"]))


def markdown(report):
    """Build a review with commit-pinned links for immutable sources."""
    repos = report["repositories"]
    findings = [(r, f) for r in repos for f in r["findings"]]
    counts = Counter(f["level"] for _, f in findings)
    lines = [
        "# OSS citation validation",
        "",
        (
            f"**{counts['error']} errors · {counts['review']} advisory items · "
            f"{counts['incomplete']} incomplete scans**"
        ),
        "",
        (
            f"Compared {sum(r['files'] for r in repos):,} tracked sources in {len(repos)} repositories "
            f"with {report['catalogue_size']} master records. Source mode is {report['mode']}."
        ),
        "",
        "| Repository | Commit | Files | Papers | BibTeX | CFF | Inventory | Prose | Errors | Review |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in repos:
        name, rev, stats = r["repository"], r["revision"], Counter(r["checks"])
        url = f"https://github.com/{PROFILE}/{name}"
        tip = (
            f"[{rev[:8]}]({url}/tree/{rev})"
            if re.fullmatch("[0-9a-f]{40}", rev)
            else "local"
            if rev
            else "—"
        )
        count = Counter(f["level"] for f in r["findings"])
        prose = stats["prose"] + stats["short byline"] + stats["linked byline"]
        lines.append(
            f"| {name} | {tip} | {r['files']} | {len(r['keys'])} | {stats['BibTeX']} | "
            f"{stats['CFF']} | {stats['inventory'] + stats['journal year']} | {prose} | "
            f"{count['error'] + count['incomplete']} | {count['review']} |"
        )
    lines.extend(
        [
            "",
            (
                "Counts describe matched references. A paper may be cited in multiple places. "
                "Advisories include shorter citations and other papers or versions that may be intentional. "
                "They do not change the pass or fail result."
            ),
            "",
        ]
    )

    def safe(value):
        return chr(96) + str(value).replace(chr(96), "'").replace("|", "∣").replace("\n", " ") + chr(96)

    def location(repo, item):
        name, rev = repo["repository"], repo["revision"]
        place = safe(f"{name}/{item['path']}:{item['line']}")
        if item["path"] and re.fullmatch(r"[0-9a-f]{40}", rev):
            path = quote(item["path"], safe="/")
            return f"[{place}](https://github.com/{PROFILE}/{name}/blob/{rev}/{path}#L{item['line']})"
        return place

    for level, label in [
        ("incomplete", "Incomplete scans"),
        ("error", "Corrections needed"),
        ("review", "Review separately"),
    ]:
        if not counts[level]:
            continue
        lines.extend(
            [
                "## " + label,
                "",
                "| Location | Record | Field | Found | Expected or suggested |",
                "|---|---|---|---|---|",
            ]
        )
        for r, f in findings:
            if f["level"] != level:
                continue
            place = location(r, f)
            parts = [place, *(safe(f[col]) for col in ("key", "field", "found", "expected"))]
            lines.append("| " + " | ".join(parts) + " |")
        lines.append("")
    excluded = [(r, ex) for r in repos for ex in r.get("reviewed_exclusions", [])]
    if excluded:
        lines.extend(
            ["## Reviewed exclusions", "", "| Location | Reference | Reason |", "|---|---|---|"]
        )
        for repo, item in excluded:
            lines.append(f"| {location(repo, item)} | {safe(item['title'])} | {safe(item['reason'])} |")
        lines.append("")
    lines.append("Master SHA-256 " + safe(report["source_sha256"]))
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repos-root", type=Path, default=master.ROOT.parent)
    parser.add_argument("--repo", action="append", default=[], help="limit to a repository, repeatable")
    parser.add_argument("--source", choices=("worktree", "head", "github"), default="worktree")
    parser.add_argument("--json", type=Path, help="optional JSON report")
    parser.add_argument("--summary", type=Path, help="optional Markdown review")
    args = parser.parse_args()
    try:
        source = (
            master.SOURCE.read_text(encoding="utf-8")
            if args.source == "worktree"
            else git(master.ROOT, "show", "HEAD:publications.bib").decode("utf-8")
        )
        report = run(source, args.repos_root, args.source, args.repo)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    for path, output in (
        (args.json, json.dumps(report, indent=2, ensure_ascii=False) + "\n"),
        (args.summary, markdown(report)),
    ):
        if path is not None:
            if path.resolve() in {master.SOURCE.resolve(), master.PAGE.resolve()}:
                parser.error("refusing to overwrite a publication source")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(output, encoding="utf-8")
    return summarize(report)


if __name__ == "__main__":
    raise SystemExit(main())
