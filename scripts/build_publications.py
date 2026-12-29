"""Generate GitHub Markdown and the GitHub Pages site from publications.bib."""

import argparse
import json
import math
import re
from datetime import UTC, date, datetime
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "publications.bib"
PAGE = ROOT / "docs/publications.md"
SITE = ROOT / "agents/publications_site"
TEMPLATES = ROOT / "scripts/templates/publications"
SITE_URL = "https://artursepp.github.io/ArturSepp/publications/"
PERSON_ID = "https://artursepp.com/author/artursepp/#person"
PROFILES = (
    ("Google Scholar", "https://scholar.google.com/citations?user=UJy2xxMAAAAJ"),
    ("SSRN", "https://ssrn.com/author=1229200"),
    ("arXiv", "https://arxiv.org/a/0000-0002-7038-1748.html"),
    ("ORCID", "https://orcid.org/0000-0002-7038-1748"),
    ("GitHub", "https://github.com/ArturSepp"),
)
HEADER_LINKS = (*PROFILES, ("Personal Website", "https://artursepp.com/research/"))
TOPICS = {
    "vol": "Volatility & derivatives",
    "portfolio": "Portfolio construction",
    "trend": "Trend following",
    "digital": "Digital assets",
    "credit": "Credit",
}
REQUIRED = {"author", "title", "year", "url"}
OPTIONAL = {"journal", "volume", "number", "pages", "month", "doi", "note"}
SECTIONS = ("Forthcoming", "Published", "Working papers")
DOI = r"10\.\d{4,9}/[-._A-Za-z0-9/]+"


def validate_source(key, data, kind):
    """Distinguish a paper's DOI from identifiers of earlier versions."""
    url = urlsplit(data["url"])
    if (url.scheme != "https" or not url.hostname or url.hostname == "dx.doi.org"
            or re.search(r'[\s{}<>"()]', data["url"])):
        raise ValueError(f"{key}: expected an HTTPS source URL")
    if url.hostname == "doi.org" and (
            kind != "article" or not data.get("doi") or data["url"] != "https://doi.org/" + data["doi"]):
        raise ValueError(f"{key}: use the exact publication DOI as a publisher fallback")
    note = data.get("note", "")
    pending = re.fullmatch(rf"Forthcoming(?:\. (Preprint|Supplement) DOI ({DOI}))?", note)
    online = re.fullmatch(rf"Published online \d{{1,2}} [A-Za-z]+ (\d{{4}})\. Supplement DOI ({DOI})", note)
    pending_supplement = pending and pending[1] == "Supplement" and data.get("doi")
    if "supplement" in data and not (online or pending_supplement):
        raise ValueError(f"{key}: expected an article DOI and a supplement note")
    if kind == "unpublished":
        if note != "Working paper" or data.keys() & {"journal", "volume", "number", "pages"}:
            raise ValueError(f"{key}: use the Working paper note without journal details")
        data["section"] = "Working papers"
    else:
        if "journal" not in data:
            raise ValueError(f"{key}: missing journal")
        if online:
            if not data.get("doi") or not data.get("supplement") or online[1] != data["year"]:
                raise ValueError(f"{key}: check the publication DOI, year and supplement link")
            data["supplementdoi"] = online[2]
        elif note and not pending and not re.fullmatch(r"Issue \d+", note):
            raise ValueError(f"{key}: unsupported publication note {note!r}")
        data["section"] = "Forthcoming" if pending else "Published"
        if pending and pending[1]:
            data[pending[1].lower() + "doi"] = pending[2]

    doi = data.get("doi", "")
    if doi and not re.fullmatch(DOI, doi):
        raise ValueError(f"{key}: invalid DOI")
    if kind == "article" and doi.lower().startswith(("10.2139/ssrn.", "10.48550/arxiv.")):
        raise ValueError(f"{key}: a preprint DOI cannot identify a journal article")
    if doi and ("/doi/" in url.path or "/article/10." in url.path) and not url.path.lower().endswith(doi.lower()):
        raise ValueError(f"{key}: publisher URL and DOI disagree")
    identifier = data.get("supplementdoi") or data.get("preprintdoi") or (doi if kind == "unpublished" else "")
    if identifier:
        url = urlsplit(data.get("supplement", data["url"]))
        if url.hostname == "ssrn.com" and url.path.startswith("/abstract="):
            expected = "10.2139/ssrn." + url.path.split("=")[1]
        elif url.hostname == "arxiv.org" and url.path.startswith("/abs/"):
            expected = "10.48550/arxiv." + url.path.removeprefix("/abs/")
        else:
            expected = None
        if expected and identifier.lower() != expected.lower():
            raise ValueError(f"{key}: source URL and DOI disagree")
        if not expected and kind == "article":
            raise ValueError(f"{key}: missing preprint or supplement source URL")


CODE_LABELS = {"replication": "Replication code", "companion": "Companion code", "software": "Source code"}
PREPRINT_HOSTS = {"ssrn.com": "SSRN", "arxiv.org": "arXiv"}


def read_annotations(block):
    """The comments before an entry supply page links without changing BibTeX fields."""
    fields = {}
    while block.startswith("%"):
        line, _, block = block.partition("\n")
        name, _, value = line.removeprefix("% ").partition(": ")
        if name in fields or not value:
            raise ValueError(f"Invalid or repeated annotation: {line}")
        if name == "aliases":
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*(?: [A-Za-z][A-Za-z0-9]*)*", value):
                raise ValueError(f"Invalid search aliases: {line}")
        elif name == "topics":
            tags = value.split()
            if not tags or len(tags) != len(set(tags)) or set(tags) - TOPICS.keys():
                raise ValueError(f"Invalid or repeated topic: {line}")
        elif name == "arxiv":
            if not re.fullmatch(r"https://arxiv\.org/abs/\d{4}\.\d{4,5}", value):
                raise ValueError(f"Expected an arXiv preprint: {line}")
        elif name in {"preprint", "supplement"}:
            if not re.fullmatch(r"https://(?:ssrn\.com/abstract=\d+|arxiv\.org/abs/\d{4}\.\d{4,5})", value):
                raise ValueError(f"Expected an SSRN or arXiv {name}: {line}")
        elif name in CODE_LABELS:
            if fields.keys() & CODE_LABELS.keys() or not re.fullmatch(
                    r"https://github\.com/ArturSepp/[\w.-]+(?:/tree/(?:main|[0-9a-f]{40})/[\w./-]+)?", value):
                raise ValueError(f"Expected one GitHub code link: {line}")
        else:
            raise ValueError(f"Unknown annotation: {name}")
        fields[name] = value
    fields.setdefault("aliases", "")
    fields.setdefault("topics", "")
    return fields, block


def preprint_links(data):
    """Return linked manuscripts or supplements, with one link per server."""
    versions = {}
    for field in ("url", "preprint", "arxiv", "supplement"):
        if field not in data:
            continue
        host = urlsplit(data[field]).hostname
        if host in PREPRINT_HOSTS:
            if host in versions:
                raise ValueError(f"Repeated {PREPRINT_HOSTS[host]} preprint for {data['title']}")
            versions[host] = data[field]
    for host, label in PREPRINT_HOSTS.items():
        if host in versions:
            supplement = "supplementdoi" in data and versions[host] == data.get("supplement", data["url"])
            yield label + (" supplement" if supplement else " preprint"), versions[host]


def read_entries(source):
    """Accept the repository's small BibTeX subset. Never silently skip a record."""
    entries = []
    keys, titles, urls, dois = set(), set(), set(), set()
    # Classic BibTeX still looks for entry markers outside braced entries.
    if re.search(r"(?m)^%.*@", source):
        raise ValueError("Do not put entry markers in bibliography comments")
    text = re.sub(r"(?m)^%(?! [a-z]+:).*$", "", source).strip()
    aliases = set()
    for block in re.split(r"\n\s*\n", text):
        annotations, block = read_annotations(block)
        if not block or "\n" not in block:
            raise ValueError("Expected an entry with one field per line")
        header, *fields, end = block.splitlines()
        match = re.fullmatch(r"@(article|unpublished)\{([a-z][a-z0-9]*),", header)
        if not match or end != "}":
            raise ValueError(f"Invalid entry near {header!r}")
        kind, key = match.groups()
        data = {}
        for i, line in enumerate(fields):
            field = re.fullmatch(r"\s+([a-z]+)\s*=\s*\{(.+)\}(,?)", line)
            if not field or (i < len(fields) - 1 and not field[3]):
                raise ValueError(f"{key}: check field syntax and commas near {line!r}")
            name, value = field[1], field[2]
            if name in data or name not in REQUIRED | OPTIONAL or not value.strip():
                raise ValueError(f"{key}: invalid or repeated field {name}")
            if re.search(r"[{}]", re.sub(r"\{[^{}]*\}", "", value)):
                raise ValueError(f"{key}: check braces in {name}")
            data[name] = value
        if missing := REQUIRED - data.keys():
            raise ValueError(f"{key}: missing {sorted(missing)}")
        if not re.fullmatch(r"\d{4}", data["year"]):
            raise ValueError(f"{key}: use a four-digit year")
        if "number" in data and "volume" not in data:
            raise ValueError(f"{key}: use note for a standalone issue number")
        data.update(annotations)
        validate_source(key, data, kind)
        for name in ("doi", "preprintdoi", "supplementdoi"):
            if name in data:
                doi = data[name].casefold()
                if doi in dois:
                    raise ValueError(f"{key}: duplicate DOI {doi}")
                dois.add(doi)
        url = data["url"]
        title = plain(data["title"]).casefold()
        if key in keys or title in titles or url.casefold() in urls:
            raise ValueError(f"{key}: duplicate key, title or source URL")
        for _, preprint in preprint_links(data):
            if preprint.casefold() in urls:
                raise ValueError(f"{key}: duplicate preprint URL")
            urls.add(preprint.casefold())
        for alias in annotations["aliases"].split():
            if alias.lower() in aliases:
                raise ValueError(f"{key}: duplicate alias {alias}")
            aliases.add(alias.lower())
        keys.add(key)
        titles.add(title)
        urls.add(url.casefold())
        entries.append((key, data, block))
    if aliases & keys:
        raise ValueError("Search aliases cannot shadow citation keys")
    return entries


def plain(value):
    """Render case protection, en dashes and the accents used in this bibliography."""
    return (value.replace(r"{\'e}", "é").replace(r'{\"a}', "ä")
            .replace("{", "").replace("}", "").replace("--", "–"))


def author_names(data):
    people = []
    for name in data["author"].split(" and "):
        family, given = plain(name).split(", ", 1)
        people.append(f"{given} {family}")
    return people


def author_line(data):
    """Keep full given names in the source and use initials in the reading list."""
    names = []
    for name in plain(data["author"]).split(" and "):
        family, given = name.split(", ", 1)
        initials = " ".join(letter[0] + "." for letter in given.split())
        names.append(f"{family}, {initials}")
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def venue_line(data):
    parts = [plain(data.get("journal", "Working paper"))]
    if "volume" in data:
        issue = f'({data["number"]})' if "number" in data else ""
        parts.append(data["volume"] + issue)
    elif data.get("note", "").startswith("Issue "):
        parts.append(data["note"])
    if "month" in data and "volume" not in data:
        parts.append(data["month"])
    if "pages" in data:
        parts.append(plain(data["pages"]))
    return ", ".join(parts)


def primary_url(data):
    """Resolve a DOI when available, otherwise use the cited source."""
    return "https://doi.org/" + data["doi"] if "doi" in data else data["url"]


def source_links(data):
    """List the publisher, SSRN, arXiv and code in consistent order."""
    host = urlsplit(data["url"]).hostname
    manuscript = data["section"] == "Working papers" and host == "github.com"
    if host not in PREPRINT_HOSTS:
        yield "Manuscript" if manuscript else "Publisher", data["url"]
    elif data["section"] == "Published" and "doi" in data:
        yield "Publisher", primary_url(data)
    for label, url in preprint_links(data):
        if manuscript and label == "SSRN preprint":
            label = "Earlier SSRN version"
        yield label, url
    for field, label in CODE_LABELS.items():
        if field in data:
            yield label, data[field]


def doi_link(data):
    for field, prefix in (("doi", "DOI"), ("preprintdoi", "Preprint DOI"),
                          ("supplementdoi", "Supplement DOI")):
        if doi := data.get(field):
            return f"{prefix} {doi}", "https://doi.org/" + doi


def reference(key, data, block):
    links = " · ".join(f"[{label}]({url})" for label, url in source_links(data))
    doi = doi_link(data)
    identifier = f"[{doi[0]}]({doi[1]})\n\n" if doi else ""
    return f"""<a name="{key}"></a>

**[{plain(data["title"])}]({primary_url(data)})** · [{data["year"]}](#{key})<br>
{author_line(data)}<br>
{venue_line(data)}<br>
{links}

<details>
<summary>BibTeX</summary>

{identifier}```bibtex
{block}
```

</details>"""


def group_entries(source):
    entries = read_entries(source)
    sections = {}
    for label in SECTIONS:
        rows = [entry for entry in entries if entry[1]["section"] == label]
        if rows:
            sections[label] = sorted(rows, key=lambda e: e[1]["year"], reverse=True)
    return sections


def section_id(label):
    return label.lower().replace(" ", "-")


def render(source):
    sections = group_entries(source)
    nav = " · ".join(f"[{label} ({len(rows)})](#{section_id(label)})" for label, rows in sections.items())
    profiles = " · ".join(f"[{label}]({url})" for label, url in HEADER_LINKS)
    parts = [f"""**[Artur Sepp](https://artursepp.com/) / Research publications**

**Profile** · {profiles}<br>
[Download all citations (BibTeX)](../publications.bib)

[Search publications]({SITE_URL}) · {nav}

<!-- Generated by scripts/build_publications.py. Edit publications.bib and rebuild. -->"""]
    for label, rows in sections.items():
        parts.append(f'<a name="{section_id(label)}"></a>\n\n**{label}**')
        parts.extend(reference(*row) for row in rows)
    parts.append("[Software citations](documentation_standard.md#package-directory)")
    return "\n\n".join(parts) + "\n"


def search_text(key, data):
    """Index citation metadata, excluding URLs, labels and BibTeX syntax."""
    fields = [plain(data["title"]), *author_names(data), author_line(data), venue_line(data),
              data["year"], key, data["aliases"], data.get("doi", ""), data.get("preprintdoi", ""),
              data.get("supplementdoi", "")]
    return " ".join(filter(None, fields))


def openalex_badges(rows, snapshot, *, require_all=False):
    """Render the same reviewed, dated article comparisons on Pages and WordPress."""
    if (not isinstance(snapshot, dict) or snapshot.keys() != {"observed", "articles"}
            or not isinstance(snapshot["articles"], list)):
        raise ValueError("Invalid OpenAlex review")
    observed = date.fromisoformat(snapshot["observed"])
    if observed > datetime.now(UTC).date():
        raise ValueError("OpenAlex observation date is in the future")
    stamp = f"{observed.day} {observed:%b %Y}"
    papers = {key: data for key, data, _ in rows}
    badges, works = {}, set()
    fields = {"key", "doi", "work", "year", "subfield", "percentile", "fwci", "top10"}
    for item in snapshot["articles"]:
        if not isinstance(item, dict) or item.keys() != fields:
            raise ValueError("Expected only public OpenAlex article fields")
        key, work = item["key"], item["work"]
        if key not in papers and not require_all:
            continue  # Rendering an excerpt of the catalogue.
        paper = papers.get(key)
        if (not paper or paper["section"] != "Published" or not paper.get("doi")
                or paper["doi"].casefold() != item["doi"].casefold()):
            raise ValueError(f"{key}: review the journal DOI before displaying a badge")
        if key in badges or work in works or not re.fullmatch(r"W[1-9]\d+", work):
            raise ValueError(f"{key}: duplicate or invalid OpenAlex work")
        works.add(work)
        year, field = item["year"], item["subfield"]
        rank, fwci = item["percentile"], item["fwci"]
        if (type(year) is not int or not 1000 <= year <= observed.year
                or not isinstance(field, str) or not field.strip()
                or item["top10"] is not True or type(rank) not in (int, float) or not .9 <= rank <= 1
                or type(fwci) not in (int, float) or not math.isfinite(fwci) or fwci <= 0):
            raise ValueError(f"{key}: invalid or ineligible OpenAlex comparison")
        top = max(0.1, 100 * (1 - rank))
        provisional = " · Provisional" if observed.year <= year + 3 else ""
        # WordPress uses classic HTML. Keep the badge self-contained on both sites.
        badges[key] = (
            '<div class="openalex-impact" style="margin-top: 0.35em;">'
            f'<a href="https://openalex.org/{work}" target="_blank" rel="noopener" '
            'style="background: #e5f4f0; color: #09584e; border-radius: 0.3em; '
            'padding: 0.08em 0.4em; font-weight: 600;">'
            f'Top {top:.1f}% of {year} {escape(field)} articles</a>'
            f' · {fwci:.1f}× expected citations{provisional} · '
            '<a href="https://help.openalex.org/data/works/citations/" target="_blank" rel="noopener" '
            'title="Citations in the publication year and the following three years, compared with similar articles">'
            f'OpenAlex</a>, {stamp}</div>'
        )
    return badges


def reviewed_badges(rows, *, require_all=False):
    snapshot = json.loads((TEMPLATES / "openalex.json").read_text(encoding="utf-8"))
    return openalex_badges(rows, snapshot, require_all=require_all)


def paper_html(key, data, block, badge=""):
    title = escape(plain(data["title"]))
    links = "\n      ".join(
        f'<a class="source" target="_blank" rel="noopener" href="{escape(url)}">{escape(label)}</a>'
        for label, url in source_links(data)
    )
    doi = doi_link(data)
    identifier = (
        f'<a target="_blank" rel="noopener" href="{escape(doi[1])}">{escape(doi[0])}</a>'
        if doi else ""
    )
    return f"""<article id="{key}" data-aliases="{data['aliases']}" data-year="{data['year']}"
         data-topics="{data['topics']}" data-search="{escape(search_text(key, data))}">
  <a class="permalink" href="#{key}" title="Permalink" aria-label="{data['year']} permalink for {title}">
    <time datetime="{data['year']}">{data['year']}</time>
  </a>
  <div class="citation">
    <h3><a target="_blank" rel="noopener" href="{escape(primary_url(data))}">{title}</a></h3>
    <p>{escape(author_line(data))}</p>
    <p class="venue">{escape(venue_line(data))}</p>
    <div class="links">
      {links}
      <details>
        <summary aria-label="BibTeX for {title}">BibTeX</summary>
        <div class="snippet">
          <div class="tools">
            {identifier}
            <button type="button" class="copy" hidden><span>Copy BibTeX</span></button>
          </div>
          <pre><code>{escape(block)}</code></pre>
        </div>
      </details>
    </div>{badge}
  </div>
</article>"""


def section_html(label, rows, badges):
    anchor = section_id(label)
    body = "\n".join(paper_html(*row, badge=badges.get(row[0], "")) for row in rows)
    return f"""<section class="group" id="{anchor}" aria-labelledby="{anchor}-title">
  <h2 id="{anchor}-title">{label} <span>{len(rows)}</span></h2>
{body}
</section>"""


def filter_buttons(kind, options):
    return "\n        ".join(
        f'<button type="button" data-{kind}="{value}" aria-pressed="{str(value == "all").lower()}">'
        f'{escape(label)} <span></span></button>' for value, label in options.items()
    )


def person_ref(name):
    if name == "Artur Sepp":
        return {"@id": PERSON_ID}
    if name in {"Alex Lipton", "Alexander Lipton"}:
        return {"@id": SITE_URL + "#alexander-lipton", "@type": "Person", "name": "Alexander Lipton"}
    return {"@type": "Person", "name": name}


def structured_data(rows):
    items = []
    for position, (key, data, _) in enumerate(rows, 1):
        paper = {
            "@type": "ScholarlyArticle", "@id": SITE_URL + "#" + key,
            "name": plain(data["title"]),
            "url": data["url"],
            "creativeWorkStatus": "Working paper" if data["section"] == "Working papers" else data["section"],
            "author": [person_ref(name) for name in author_names(data)],
            "keywords": [TOPICS[tag] for tag in data["topics"].split()],
        }
        if "journal" in data:
            paper["isPartOf"] = {"@type": "Periodical", "name": plain(data["journal"])}
        if data["section"] == "Published":
            paper["datePublished"] = data["year"]
        elif data["section"] == "Working papers":
            paper["dateCreated"] = data["year"]
        if "doi" in data:
            paper["identifier"] = "https://doi.org/" + data["doi"]
        items.append({"@type": "ListItem", "position": position, "item": paper})
    title = "Artur Sepp – Research publications"
    return {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "ProfilePage", "@id": SITE_URL + "#page", "url": SITE_URL, "name": title,
             "mainEntity": {"@id": PERSON_ID}, "about": {"@id": SITE_URL + "#papers"}},
            {"@type": "Person", "@id": PERSON_ID, "name": "Artur Sepp", "url": "https://artursepp.com/",
             "sameAs": [url for _, url in PROFILES]},
            {"@type": "ItemList", "@id": SITE_URL + "#papers", "name": title, "itemListElement": items},
        ],
    }


def statcounter_assets(config):
    """Use only public installation values. A disabled site makes no analytics requests."""
    if not isinstance(config, dict) or config.keys() != {"sc_project", "sc_security"}:
        raise ValueError("Expected only sc_project and sc_security in statcounter.json")
    project, security = config["sc_project"], config["sc_security"]
    if project is None and security is None:
        return "", ""
    if (type(project) is not int or not 0 < project < 2**53 or
            not isinstance(security, str) or not re.fullmatch(r"[a-zA-Z0-9]+", security)):
        raise ValueError("Supply both public Statcounter fields or set both to null")
    script = Template((TEMPLATES / "statcounter.js").read_text(encoding="utf-8")).substitute(
        page=json.dumps(SITE_URL), project=project, security=json.dumps(security),
    )
    notice = ('<a target="_blank" rel="noopener" href="https://statcounter.com/about/legal/">'
              'Statcounter privacy</a>\n    ')
    return notice, f"  <script>\n{script.rstrip()}\n  </script>\n"


def site_files(source, *, require_all=False):
    """Return the entire deployment. There are no runtime requests for citation data."""
    sections = group_entries(source)
    rows = [entry for group in sections.values() for entry in group]
    badges = reviewed_badges(rows, require_all=require_all)
    years = sorted({d["year"] for _, d, _ in rows}, reverse=True)
    statuses = {"all": "All", **{section_id(label): label for label in SECTIONS}}
    # Use the last input change so --check is stable across midnight and rebuilds.
    inputs = [SOURCE, Path(__file__), *TEMPLATES.glob("*.*")]
    lastmod = datetime.fromtimestamp(max(p.stat().st_mtime for p in inputs), UTC).date()

    def asset(name):
        return (TEMPLATES / name).read_text(encoding="utf-8").strip()

    notice, analytics = statcounter_assets(json.loads(asset("statcounter.json")))
    page = Template(asset("index.html")).substitute(
        privacy=notice, analytics=analytics,
        url=SITE_URL, count=len(rows), statuses=filter_buttons("status", statuses),
        topics=filter_buttons("topic", {"all": "All topics", **TOPICS}),
        profiles="\n      ".join(
            f'<a target="_blank" rel="noopener" href="{escape(url)}">{escape(label)}</a>'
            for label, url in HEADER_LINKS
        ),
        years="".join(f'<option value="{year}">{year}</option>' for year in years),
        papers="\n".join(section_html(label, group, badges) for label, group in sections.items()),
        schema=json.dumps(structured_data(rows), ensure_ascii=False).replace("<", r"\u003c"),
        styles=asset("style.css"), script=asset("search.js"),
    )
    return {
        "publications/index.html": page + "\n",
        "publications/publications.bib": source,
        "publications/og.png": (TEMPLATES / "og.png").read_bytes(),
        "index.html": f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Artur Sepp · Research publications</title>
<link rel="canonical" href="{SITE_URL}"><meta http-equiv="refresh" content="0;url=publications/">
</head><body><a href="publications/">Research publications by Artur Sepp</a></body></html>
""",
        "sitemap.xml": f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>{SITE_URL}</loc><lastmod>{lastmod}</lastmod></url>
</urlset>
""",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="verify Markdown and any existing site")
    modes.add_argument("--wordpress-badges", action="store_true", help="print badge HTML by paper key as JSON")
    args = parser.parse_args()
    source = SOURCE.read_text(encoding="utf-8")
    if args.wordpress_badges:
        print(json.dumps(reviewed_badges(read_entries(source), require_all=True)))
        return
    files = site_files(source, require_all=True)
    targets = {PAGE: render(source)}
    if SITE.is_symlink():
        parser.error("The deployment directory must not be a link")
    if SITE.exists():
        extras = [p for p in SITE.rglob("*") if p.is_symlink() or
                  (p.is_file() and p.relative_to(SITE).as_posix() not in files)]
        if extras:
            parser.error(f"Unexpected files in the deployment folder: {extras}")
    if SITE.exists() or not args.check:
        targets.update({SITE / name: body for name, body in files.items()})
    for path, content in targets.items():
        payload = content.encode("utf-8") if isinstance(content, str) else content
        if args.check:
            if not path.is_file() or path.read_bytes() != payload:
                parser.error(f"Rebuild {path.name} with scripts/build_publications.py")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
    print(f"{'Checked' if args.check else 'Built'} {len(targets)} files from {SOURCE.name}")


if __name__ == "__main__":
    main()
