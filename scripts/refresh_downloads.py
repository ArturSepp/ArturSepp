"""Publish public Pepy dashboard totals as daily profile badge snapshots.

Read exact counts from Pepy's dashboard and retain them in counts.json.
Display total downloads rounded to thousands (K), keeping counts below 1,000 exact.
An unindexed new project may report a pending count on HTTP 404. Other failures
abort the refresh before any output is written.
The workflow publishes only profile-downloads/ on automation/reports; main and
the generated conformance reports are never changed by this collector.
"""
import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from build_stats import PEPY_BOOTSTRAP, REPOS
from workflow_support import retry_read

INTEGER = r"([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)"
MONTH_LABEL = re.compile(r"(?:in the )?last 30 days(?: · ([0-9]|[12][0-9]|30)/30 reported)?")
DETAIL_DATE = r"[A-Z][a-z]{2} [0-9]{1,2}, [0-9]{4}"
DETAIL_MONTH = re.compile(
    rf"Last 30 days {DETAIL_DATE} – {DETAIL_DATE}"
    r"(?: \(([0-9]|[12][0-9]|30)/30 days reported\))?"
)


class PepyDashboard(HTMLParser):
    """Collect the dashboard's exact values and the older plain-text summary."""

    def __init__(self, slug: str):
        super().__init__()
        self.slug = slug
        self.parts = []
        self.hidden = 0
        self.canonical_urls = []
        self.label_start = None
        self.label = None
        self.value_start = None
        self.rows = None
        self.detail_tables = []
        self.card_values = []
        self.month_days_reported = None
        self.stat = None
        self.counts = {}

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif tag == "link":
            attributes = dict(attrs)
            if attributes.get("rel") == "canonical":
                self.canonical_urls.append(attributes.get("href"))
        elif tag == "dl":
            self.rows = []
        elif tag == "dt":
            self.label_start = len(self.parts)
            self.label = None
        elif tag == "dd":
            # Pepy can omit the tooltip on days with incomplete reporting.
            # Use the adjacent term, never the order of the dashboard cards.
            self.value_start = len(self.parts)
            month = MONTH_LABEL.fullmatch(self.label or "")
            title = dict(attrs).get("title")
            tooltip = re.fullmatch(
                rf"{INTEGER} downloads in (total on PyPI|the last 30 days)",
                title or "",
            )
            self.stat = None
            if month:
                if title is not None and (not tooltip or tooltip[2] != "the last 30 days"):
                    raise ValueError(f"{self.slug}: inconsistent Pepy 30-day label")
                self.stat = ("month", tooltip[1] if tooltip else None)
                if month[1] is not None:
                    self.month_days_reported = int(month[1])
            elif tooltip:
                key = "total" if tooltip[2] == "total on PyPI" else "month"
                self.stat = (key, tooltip[1])
            if tooltip:
                self.card_values.append((self.stat[0], int(tooltip[1].replace(",", ""))))
        elif tag == "data" and (self.stat or self.label == "downloads, all time"):
            # A total without its tooltip can corroborate a breakdown, never replace it.
            key, number = self.stat or ("total", None)
            value = dict(attrs).get("value") or ""
            if (key in self.counts or not re.fullmatch(r"[0-9]+", value)
                    or (number is not None and value != number.replace(",", ""))):
                raise ValueError(f"{self.slug}: duplicate or inconsistent Pepy {key} downloads")
            self.card_values.append((key, int(value)))
            if self.stat:
                self.counts[key] = int(value)

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden -= 1
        elif tag == "dt" and self.label_start is not None:
            self.label = " ".join("".join(self.parts[self.label_start:]).split())
            self.label_start = None
        elif tag == "dd":
            if self.rows is not None and self.label and self.value_start is not None:
                value = "".join(self.parts[self.value_start:]).strip()
                self.rows.append((self.label, value))
            self.label = self.value_start = self.stat = None
        elif tag in {"div", "dl"}:
            self.label = None
            if tag == "dl" and self.rows is not None:
                if any(label == "All time" for label, _ in self.rows):
                    self.detail_tables.append(self.rows)
                self.rows = None

    def recover_counts(self):
        """Use one complete, dated breakdown when the summary cards are incomplete."""
        if len(self.detail_tables) != 1:
            raise ValueError(f"{self.slug}: expected one Pepy download breakdown")
        details = {}
        for label, value in self.detail_tables[0]:
            period = DETAIL_MONTH.fullmatch(label)
            if not period and label != "All time":
                continue
            key = "month" if period else "total"
            if key in details or not re.fullmatch(INTEGER, value):
                raise ValueError(f"{self.slug}: duplicate or invalid Pepy {key} detail")
            details[key] = int(value.replace(",", ""))
            if period and period[1] is not None:
                days = int(period[1])
                if self.month_days_reported not in (None, days):
                    raise ValueError(f"{self.slug}: conflicting Pepy reporting days")
                self.month_days_reported = days
        if details.keys() != {"month", "total"}:
            raise ValueError(f"{self.slug}: incomplete Pepy download breakdown")
        if any(details[key] != count for key, count in self.card_values):
            raise ValueError(f"{self.slug}: conflicting Pepy download counts")
        self.counts = details

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def legacy_counts(text: str, slug: str) -> dict:
    matches = re.findall(
        rf"(?<![\w-]){re.escape(slug)}\s+has been downloaded\s+{INTEGER}"
        rf"\s+times in total on PyPI\s*,?\s*including\s+{INTEGER}"
        r"\s+in the last 30 days", text, flags=re.IGNORECASE,
    )
    if len(matches) != 1:
        raise ValueError(f"{slug}: expected one Pepy download summary, found {len(matches)}")
    total, month = (int(value.replace(",", "")) for value in matches[0])
    return {"month": month, "total": total}


def parse_counts(html: str, slug: str) -> dict:
    parser = PepyDashboard(slug)
    parser.feed(html)
    parser.close()
    if parser.counts or parser.detail_tables:
        if parser.canonical_urls != [f"https://pepy.tech/projects/{slug}"]:
            raise ValueError(f"{slug}: expected the requested Pepy project")
        if parser.counts.keys() != {"month", "total"}:
            parser.recover_counts()
        counts = {"month": parser.counts["month"], "total": parser.counts["total"]}
        if parser.month_days_reported is not None:
            counts["month_days_reported"] = parser.month_days_reported
    else:
        counts = legacy_counts(" ".join(" ".join(parser.parts).split()), slug)
    if counts["month"] > counts["total"]:
        raise ValueError(f"{slug}: last-30-days downloads exceed total downloads")
    return counts


def fetch_counts(slug: str) -> dict:
    source = f"https://pepy.tech/projects/{slug}"
    request = Request(source, headers={"User-Agent": "ArturSepp-profile-downloads/1.0"})
    def fetch():
        with urlopen(request, timeout=30) as response:
            counts = parse_counts(response.read().decode("utf-8"), slug)
        return {"source": source, **counts}
    try:
        return retry_read(fetch, attempts=3)
    except HTTPError as error:
        if error.code != 404 or slug not in PEPY_BOOTSTRAP or error.url != source:
            raise
        return {"source": source, "status": "pending"}


def badge(value: str, title: str, color: str = "#4c1") -> str:
    width = 16 + 7 * len(value)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="20" '
        f'role="img" aria-label="{escape(title, quote=True)}">\n'
        f'<title>{escape(title)}</title>\n'
        f'<rect width="{width}" height="20" rx="3" fill="{color}"/>\n'
        f'<text x="{width / 2:g}" y="14" fill="#fff" text-anchor="middle" '
        f'font-family="DejaVu Sans Mono,monospace" font-size="11">{escape(value)}</text>\n'
        '</svg>\n'
    )


def refresh(output: Path) -> dict:
    slugs = list(REPOS.values())
    with ThreadPoolExecutor(max_workers=4) as pool:
        packages = dict(zip(slugs, pool.map(fetch_counts, slugs)))
    observed = datetime.now(UTC)
    stamp = observed.strftime("%Y-%m-%d %H:%M UTC")
    snapshot = {"observed_at": observed.isoformat(), "packages": packages}
    # Prepare every file before touching the previous successful snapshot.
    files = {"counts.json": json.dumps(snapshot, indent=2) + "\n",
             "updated.svg": badge(observed.strftime("%Y-%m-%d"), f"Downloads checked {stamp}")}
    for slug, counts in packages.items():
        if slug in PEPY_BOOTSTRAP and counts.get("status") == "pending":
            files[f"{slug}-total-blue.svg"] = badge(
                "Pending", f"{slug} awaiting Pepy indexing at {stamp}", color="#666")
            continue
        total = counts["total"]
        value = str(total) if total < 1000 else f"{(total + 500) // 1000}K"
        files[f"{slug}-total-blue.svg"] = badge(
            value, f"{slug}: {total:,} downloads (all time); {stamp}", color="#007ec6")
    output.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (output / name).write_text(content, encoding="utf-8", newline="\n")
    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    snapshot = refresh(args.output)
    print(f"Verified {len(snapshot['packages'])} Pepy pages at {snapshot['observed_at']}")


if __name__ == "__main__":
    main()
