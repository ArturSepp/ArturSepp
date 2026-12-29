"""Compare identified research citations with build_publications' parsed master records."""

from __future__ import annotations

import calendar
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from urllib.parse import parse_qs, urlsplit

import build_publications as master


def words(value):
    """Fold layout, BibTeX protection, accents and dash conventions for identification."""
    text = unicodedata.normalize("NFKD", master.plain(str(value))).casefold()
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def address(url):
    """Accept alternate SSRN landing-page spellings, never a different abstract."""
    parsed = urlsplit(str(url).strip())
    host = (parsed.hostname or "").lower()
    if host in {"ssrn.com", "www.ssrn.com", "papers.ssrn.com"}:
        query = parse_qs(parsed.query.lower())
        number = query.get("abstract_id", [""])[0] or parsed.path.removeprefix("/abstract=")
        if number.isdigit():
            return "ssrn:" + number
    return parsed._replace(netloc=parsed.netloc.lower(), path=parsed.path.rstrip("/")).geturl()


def doi(value):
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", str(value).strip().lower())


def names(author):
    """Return family names and given names in publication order."""
    result = []
    for person in re.split(r"\s+and\s+", master.plain(author), flags=re.IGNORECASE):
        family, sep, given = person.partition(",")
        if not sep:
            given, _, family = person.rpartition(" ")
        result.append((words(family), words(given)))
    return result


def same_authors(author, expected):
    actual = names(author)
    wanted = names(expected)
    if len(actual) != len(wanted):
        return False
    for (family, given), (surname, full) in zip(actual, wanted):
        if family != surname or len(given.split()) != len(full.split()):
            return False
        if any(a not in {b, b[0]} for a, b in zip(given.split(), full.split())):
            return False
    return True


def month(value):
    text = str(value).lower()
    for i in range(1, 13):
        if text in (str(i), calendar.month_abbr[i].lower(), calendar.month_name[i].lower()):
            return str(i)
    return text


@dataclass
class Result:
    repo: str
    revision: str = ""
    files: int = 0
    checks: Counter = field(default_factory=Counter)
    keys: set = field(default_factory=set)
    findings: list = field(default_factory=list)
    path: str = ""
    reviewed_exclusions: list = field(default_factory=list)

    def checked(self, kind, key):
        self.checks[kind] += 1
        self.keys.add(key)

    def report(self, line, key, field_name, found, expected, *, level="error"):
        def compact(value):
            return " ".join(str(value).split())[:240] if value not in (None, "") else "(missing)"

        item = {
            "path": self.path,
            "line": line,
            "level": level,
            "key": key,
            "field": field_name,
            "found": compact(found),
            "expected": compact(expected),
        }
        if item not in self.findings:
            self.findings.append(item)

    def export(self):
        return {
            "repository": self.repo,
            "revision": self.revision,
            "files": self.files,
            "checks": dict(self.checks),
            "keys": sorted(self.keys),
            "findings": self.findings,
            "reviewed_exclusions": self.reviewed_exclusions,
        }


# These short bylines refer to several studies. Only resolve them in the indicated
# topic-specific contexts. All authors, years, venues and identifiers come from the master.
SHORT_FORMS = {
    "seppkastenholz2026convexity": (
        "*/docs/convexity_premium.md",
        "*/docs/regime_conditional_performance.md",
        "*/docs/app_smart_diversification_overlays.md",
        "*/docs/overlay_tail_floor.md",
        "*/docs/conventions.md",
        "*/src/qis/regimes/*.py",
        "*/src/qis/portfolio/smart_diversification/*.py",
        "*/src/qis/plots/derived/regime_premium.py",
    ),
    "sepprakhmonov2023": (
        "StochVolModels/src/stochvolmodels/models/logsv/*.py",
        "StochVolModels/src/stochvolmodels/models/regime_logsv/*.py",
        "StochVolModels/src/stochvolmodels/pricers/logsv_pricer.py",
    ),
    "sepphansenkastenholz2027": (
        "factorlasso/docs/*.md",
        "OptimalPortfolios/examples/docs/app_cma_strategic_allocation.py",
        "GoalBasedAllocation/README.md",
    ),
}
YEAR = r"(?:19|20)\d{2}"
DOI = re.compile(master.DOI, re.IGNORECASE)
TITLE_PUNCT = r"[\W_]+"


class Catalogue:
    def __init__(self, source):
        self.entries = {key: row for key, row, _ in master.read_entries(source)}
        self.keys, self.titles, self.ids = {}, {}, {}
        self.byline = {}
        for key, row in self.entries.items():
            for label in [key, *row["aliases"].split()]:
                self.keys[label.casefold()] = key
            title = words(row["title"])
            self.titles[title] = key
            prefix, colon, _ = master.plain(row["title"]).partition(":")
            if colon and len(words(prefix).split()) >= 7:
                self.titles.setdefault(words(prefix), key)
            if title.startswith("the "):
                self.titles.setdefault(title[4:], key)
            for name in ("url", "preprint", "arxiv", "supplement"):
                if name in row:
                    self.ids[address(row[name])] = key
            for name in ("doi", "preprintdoi", "supplementdoi"):
                if name in row:
                    self.ids[doi(row[name])] = key
            families = [re.escape(family) for family, _ in names(row["author"])]
            suffix = r"(?:,?\s+(?:[A-Z]\.\s*){1,3})?"
            join = r"\s*(?:,\s*(?:(?:and|&)\s+)?|\s+(?:and|&)\s+)"
            pattern = join.join(f + suffix for f in families)
            self.byline[key] = re.compile(
                rf"\b{pattern}\s*,?\s*\(?\s*(?P<year>{YEAR})\b", re.IGNORECASE
            )
        titles = sorted(self.titles, key=len, reverse=True)
        self.title_re = re.compile(
            r"\b(?:" + "|".join(TITLE_PUNCT.join(t.split()) for t in titles) + r")\b", re.IGNORECASE
        )

    def identify(self, label, fields):
        # Stable keys take precedence. Conflicting title/ID evidence will then be
        # reported against the selected record, rather than silently rematching it.
        return (
            self.keys.get(label.casefold())
            or self.titles.get(words(fields.get("title", "")))
            or self.ids.get(doi(fields.get("doi", "")))
            or self.ids.get(address(fields.get("url", "")))
        )

    def record(self, result, line, label, kind, fields, source):
        """Check one reusable BibTeX or CFF record. Never infer a year from its key."""
        if kind in {"software", "manual", "dataset"}:
            return
        key = self.identify(label, fields)
        if "sepp2026qisjoss" in self.entries and (result.repo, result.path, label) == (
            "OptimalPortfolios",
            "paper.bib",
            "sepp2026qis",
        ):
            key = "sepp2026qisjoss"
        if not key:
            if re.search(r"\bsepp\b", fields.get("author", ""), re.IGNORECASE) and kind in {
                "article",
                "unpublished",
                "report",
                "inproceedings",
            }:
                result.report(
                    line,
                    label or "unmatched",
                    "catalogue match",
                    fields.get("title"),
                    "Review separately if this is a catalogue paper",
                    level="review",
                )
            return
        row = self.entries[key]
        result.checked(source, key)
        target = "unpublished" if row["section"] == "Working papers" else "article"

        def check(name, value, expected, comparable=str):
            if comparable(value or "") != comparable(expected or ""):
                result.report(line, key, name, value, expected)

        check("type", kind, target)
        check("title", fields.get("title"), row["title"], words)
        if not same_authors(fields.get("author", ""), row["author"]):
            result.report(line, key, "authors", fields.get("author"), master.plain(row["author"]))
        for name in ("year", "number", "volume"):
            check(name, fields.get(name), row.get(name))
        check("journal", fields.get("journal"), row.get("journal"), words)
        if source == "BibTeX" or "month" in row:
            check("month", fields.get("month"), row.get("month"), month)
        note = fields.get("note", "")
        pages = fields.get("pages")
        if source == "CFF" and not pages:
            article = re.search(r"\barticle\s+(\d+)", note, re.IGNORECASE)
            if article:
                pages = article[1]
        check("pages", pages, row.get("pages"), words)

        # The released rough-volatility manuscript is intentionally cited by version.
        pinned = (
            result.repo == "StochVolModels"
            and result.path == "paper.bib"
            and label == "sepp2026rough"
            and target == "unpublished"
            and re.fullmatch(
                r"https://github\.com/ArturSepp/StochVolModels/blob/"
                r"(?:v\d+\.\d+\.\d+|[0-9a-f]{40})/papers/"
                r"rough_volterra_lognormal_sv_model_2026/paper/rough_volterra_lognormal\.pdf",
                fields.get("url", ""),
            )
        )
        if pinned:
            result.checks["pinned"] += 1
            if "doi" in fields:
                check("doi", fields["doi"], row.get("doi"), doi)
            return
        check("doi", fields.get("doi"), row.get("doi"), doi)
        check("url", fields.get("url"), row["url"], address)
        required = row.get("note", "").split(".")[0]
        if required and not re.search(r"\b" + re.escape(required) + r"\b", note, re.IGNORECASE):
            result.report(line, key, "note", note, required)
        for role in ("preprint", "supplement"):
            if identifier := row.get(role + "doi"):
                # An archive number or year may intervene between the role and DOI.
                tokens = {doi(token.rstrip(".,")) for token in DOI.findall(note)}
                if identifier.lower() not in tokens or not re.search(rf"\b{role}\b", note, re.IGNORECASE):
                    expected = f"{role.capitalize()} DOI {identifier}"
                    result.report(line, key, role + " DOI in note", note, expected)
        self.status(result, line, key, note)
        if "eprint" in fields and fields.get("archiveprefix", "").lower() == "arxiv":
            for server, url in master.preprint_links(row):
                if server.startswith("arXiv"):
                    check("arXiv eprint", fields["eprint"], url.rsplit("/", 1)[-1])

    def status(self, result, line, key, text):
        row = self.entries[key]
        invalid = [r"\b(?:under review|under revision|DOI placeholder|[a-z_]+doi_pending)\b"]
        if row["section"] == "Published":
            invalid.append(r"\bforthcoming\b")
        if row["section"] != "Working papers":
            invalid.append(r"\bworking paper\b")
        text = re.sub(
            r"\b(?:original|earlier|previous)(?: public)? working paper\b",
            "",
            text,
            flags=re.IGNORECASE,
        )
        if match := re.search("|".join(invalid), text, re.IGNORECASE):
            result.report(line, key, "status", match[0], row["section"])

    def inventory(self, result, line, fields, snapshot=False):
        """Compare current ledger metadata, retaining dated version and acceptance facts."""
        key = self.identify("", fields)
        if not key:
            return
        row = self.entries[key]
        if snapshot:
            if "journal_year" in fields or (
                row["section"] == "Forthcoming" and "accepted" in fields.get("status", "")
            ):
                result.checked("journal year", key)
                if str(fields.get("journal_year")) != row["year"]:
                    result.report(line, key, "journal_year", fields.get("journal_year"), row["year"])
            return
        result.checked("inventory", key)
        for name, normal in (
            ("title", words),
            ("year", str),
            ("doi", doi),
            ("preprint_doi", doi),
            ("supplement_doi", doi),
        ):
            expected = row.get(name.replace("_", ""))
            if name in fields and normal(fields[name]) != normal(expected or ""):
                result.report(line, key, name, fields[name], expected)
        if "authors" in fields and words(fields["authors"]) != words(master.author_line(row)):
            result.report(line, key, "authors", fields["authors"], master.author_line(row))
        # JPM also accepts a public volume/issue/first-page URL for its eprints.
        targets = {address(row["url"])}
        if (
            urlsplit(row["url"]).hostname == "eprints.pm-research.com"
            and "pages" in row
            and "number" in row
        ):
            targets.add(
                "https://www.pm-research.com/content/iijpormgmt/"
                f"{row['volume']}/{row['number']}/{row['pages'].split('--')[0]}"
            )
        if fields.get("url") and address(fields["url"]) not in targets:
            result.report(line, key, "url", fields["url"], row["url"])
        if (
            "replication" in row
            and fields.get("source", "").startswith("OptimalPortfolios/")
            and result.repo != "OptimalPortfolios"
        ):
            result.report(line, key, "public source", fields["source"], row["url"])
        venue = fields.get("venue") or fields.get("status", "")
        text = " ".join([venue, fields.get("status", ""), fields.get("citation", "")])
        self.status(result, line, key, text)
        if row["section"] == "Forthcoming" and not re.search(
            r"forthcoming|accepted", text, re.IGNORECASE
        ):
            result.report(line, key, "status", venue, "Forthcoming")
        if row.get("journal") and words(row["journal"]) not in words(venue):
            result.report(line, key, "venue", venue, row["journal"])
        if "number" in row:
            issue = f"{row['volume']}({row['number']})"
            if issue not in venue or issue in fields.get("retired_strings", []):
                result.report(line, key, "volume and issue", venue, issue)
        if "year" not in fields and row["year"] not in text and row["section"] == "Forthcoming":
            result.report(line, key, "year", venue, row["year"])
        if fields.get("citation"):
            self.prose(result, line, fields["citation"])
        if row["section"] == "Working papers" and "doi" in row and not fields.get("doi"):
            result.report(line, key, "doi", None, row["doi"])

    def prose(self, result, line, text):
        """Resolve full titles or a scoped byline, never a bare year or key suffix."""
        if not re.search(
            r"sepp|10\.\d{4}|ssrn|arxiv", text, re.IGNORECASE
        ) and not self.title_re.search(text):
            return
        self.linked_byline(result, line, text)
        visible = re.sub(r"\]\([^\s)]+\)", "]", text)
        visible = re.sub(r"https?://[^\s)>\]]+", "", visible)
        visible = re.sub(r"[*_\[\]]", "", visible)
        visible = re.sub(r"\s+", " ", visible)
        self.forthcoming_year(result, line, visible)
        seen = set()
        titles = list(self.title_re.finditer(visible))
        single = len({self.titles[words(t[0])] for t in titles}) == 1
        for i, match in enumerate(titles):
            key = self.titles[words(match[0])]
            row = self.entries[key]
            left = visible[max(titles[i - 1].end() if i else 0, match.start() - 125) : match.start()]
            right = visible[
                match.end() : min(
                    titles[i + 1].start() if i + 1 < len(titles) else len(visible), match.end() + 160
                )
            ]
            if key == "sepprakhmonov2023" and re.search(r"rough\s*$", left, re.IGNORECASE):
                continue
            cited = list(self.byline[key].finditer(left))
            journal = row.get("journal", "")
            has_venue = journal and words(journal.split(",")[0]) in words(right)
            linked = re.search(r"ssrn\.com|arxiv\.org", text, re.IGNORECASE)
            paper_index = result.path == "papers/README.md" and visible.lstrip().startswith("|")
            formal = bool(cited or has_venue or linked or paper_index or "submitted" in visible.lower())
            if not formal:
                continue
            seen.add(key)
            result.checked("prose", key)
            # A dated arXiv derivation can legitimately predate the journal paper.
            if (
                cited
                and not has_venue
                and "supplementdoi" not in row
                and row["section"] != "Working papers"
                and re.search(r"\b(?:preprint|arxiv)\b", right, re.IGNORECASE)
                and "working paper" not in right.lower()
            ):
                continue
            if cited and (year := cited[-1]["year"]) != row["year"]:
                result.report(line, key, "year", year, row["year"])
            if cited or has_venue:
                self.status(result, line, key, right)
            if has_venue:
                printed_year = re.search(
                    re.escape(journal) + rf"\s*[,]?\s*\(({YEAR})\)", right, re.IGNORECASE
                )
                if printed_year and printed_year[1] != row["year"]:
                    result.report(line, key, "year", printed_year[1], row["year"])
                if "number" in row:
                    expected = f"{row['volume']}({row['number']})"
                    issue = re.search(r"\b\d+\(\d+\)", right)
                    if issue and issue[0] != expected:
                        result.report(line, key, "volume and issue", issue[0], expected)
                    elif not issue and (cited or re.search(r"\b\d+:\d+", right)):
                        result.report(line, key, "volume and issue", None, expected, level="review")
                self.pagination(result, line, key, right)
            if single and i == len(titles) - 1:
                self.identifiers(result, line, key, text)
                links = re.findall(r"https?://[^\s)>\]]+", text)
                if journal and row["section"] == "Published" and (cited or linked or has_venue):
                    if linked and not any(
                        urlsplit(u).hostname in {urlsplit(row["url"]).hostname, "doi.org", "dx.doi.org"}
                        for u in links
                    ):
                        result.report(
                            line, key, "publisher link", "preprint only", row["url"], level="review"
                        )
                    elif (
                        not links
                        and cited
                        and has_venue
                        and not result.path.endswith(".json")
                        and doi(row.get("doi", "absent")) not in text.lower()
                    ):
                        result.report(line, key, "publisher link", None, row["url"], level="review")
                if row["section"] == "Working papers" and (cited or paper_index or "submitted" in visible.lower()):
                    if urlsplit(row["url"]).hostname == "github.com":
                        # The earlier SSRN record alone cannot identify a revised manuscript.
                        missing = row["url"] not in links
                    else:
                        missing = row.get("doi") and not linked and row["doi"].lower() not in text.lower()
                    if missing:
                        result.report(line, key, "working paper link", None, row["url"], level="review")
        location = f"{result.repo}/{result.path}"
        for key, patterns in SHORT_FORMS.items():
            if key in seen or key not in self.entries:
                continue
            if not any(fnmatchcase(location, pat) for pat in patterns):
                continue
            if re.search(
                r"smart diversification in the long run|arxiv|preprint|ssrn", visible, re.IGNORECASE
            ):
                continue
            for match in self.byline[key].finditer(visible):
                if re.search(
                    r"(?:companion study|long.run)[^()]{0,30}\(?$",
                    visible[: match.start()],
                    re.IGNORECASE,
                ):
                    continue
                result.checked("short byline", key)
                if match["year"] != self.entries[key]["year"]:
                    result.report(line, key, "year", match["year"], self.entries[key]["year"])

    def forthcoming_year(self, result, line, visible):
        """A venue plus an unambiguous byline also identifies short journal references."""
        if "/paper/" in result.path or not re.search(r"accepted|forthcoming", visible, re.IGNORECASE):
            return
        # Years inside code paths or a previous arXiv version do not date the journal issue.
        visible = re.sub(r"`[^`]*`", "", visible)
        folded = words(visible)
        for key, row in self.entries.items():
            if row["section"] != "Forthcoming" or words(row["journal"]) not in folded:
                continue
            if not all(family in folded.split() for family, _ in names(row["author"])):
                continue
            cited = self.byline[key].search(visible)
            if cited and cited["year"] != row["year"]:
                result.report(line, key, "year", cited["year"], row["year"])
            elif not cited and row["year"] not in visible:
                result.report(line, key, "journal year", None, row["year"], level="review")

    def pagination(self, result, line, key, text):
        """Check explicitly printed page intervals and article numbers."""
        pages = self.entries[key].get("pages", "")
        if not pages:
            return
        if "--" in pages:
            found = re.search(r"(?<!\d)(\d{1,5})\s*[-–]{1,2}\s*(\d{1,5})(?!\d)", text)
            if found and found[1] + "--" + found[2] != pages and not re.fullmatch(YEAR, found[1]):
                result.report(line, key, "pages", found[0], pages)
        else:
            found = re.search(r"\barticle\s+(\d+)", text, re.IGNORECASE)
            if not found:
                found = re.search(r"\b\d+\(\d+\)\s*[,:]\s*(\d+)\b", text)
            if found and found[1] != pages:
                result.report(line, key, "article number", found[1], pages)

    def linked_byline(self, result, line, text):
        for m in re.finditer(r"\[([^\[\]]{1,90})\]\((https://[^\s)]+)\)", text):
            label, url = m.groups()
            key = self.ids.get(address(url))
            if not key or not re.fullmatch(rf"(?i)[\w .,;&-]*\bsepp\b[\w .,;&-]*{YEAR}", label):
                continue
            row = self.entries[key]
            result.checked("linked byline", key)
            for family, _ in names(row["author"]):
                if family not in words(label):
                    result.report(line, key, "authors", label, master.author_line(row))
            if url == row["url"] and label[-4:] != row["year"]:
                result.report(line, key, "year", label[-4:], row["year"])

    def identifiers(self, result, line, key, text):
        row = self.entries[key]
        allowed = {doi(row.get(x, "")) for x in ("doi", "preprintdoi", "supplementdoi")} - {""}
        for _, url in master.preprint_links(row):
            if "ssrn.com" in url:
                allowed.add("10.2139/ssrn." + url.split("=")[-1])
            if "arxiv.org" in url:
                allowed.add("10.48550/arxiv." + url.split("/")[-1])
        if "supplementdoi" in row and re.search(r"\b(?:SSRN|arXiv) preprint\b", text, re.IGNORECASE):
            result.report(line, key, "source type", "preprint", "supplement")
        known = {address(row[f]) for f in ("url", "preprint", "arxiv", "supplement") if f in row}
        for url in re.findall(r"https?://[^\s)>\]]+", text):
            link = address(url.rstrip(".,;"))
            if link in known:
                continue
            if link in self.ids:
                result.report(line, key, "source link", link, row["url"])
            elif link.startswith("ssrn:") or re.fullmatch(r"https://arxiv\.org/abs/[\d.]+", link):
                server = "ssrn:" if link.startswith("ssrn:") else "https://arxiv.org/abs/"
                target = next((item for item in known if item.startswith(server)), None)
                if target:
                    result.report(line, key, "preprint link", link, target)
        for token in DOI.findall(text):
            found = doi(token.rstrip(".,")).removesuffix(".pdf")
            if found.startswith("10.5281/zenodo."):
                continue
            if found not in allowed and (allowed or found in self.ids):
                result.report(line, key, "DOI", found, ", ".join(sorted(allowed)) or row["url"])
