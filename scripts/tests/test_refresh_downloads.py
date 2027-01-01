"""Download-source validation and preservation of the last good snapshot."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import refresh_downloads as downloads


DASHBOARD = """
<link rel="canonical" href="https://pepy.tech/projects/qis"/>
<dl>
  <div><dt>downloads, all time</dt>
    <dd title="269,935 downloads in total on PyPI"><data value="269935">269.94k</data></dd>
  </div>
  <div><dt>in the last 30 days</dt>
    <dd title="22,338 downloads in the last 30 days"><data value="22338">22.3k</data></dd>
  </div>
</dl>
"""

PARTIAL = DASHBOARD.replace(
    'in the last 30 days</dt>', 'last 30 days &middot; 29/30 reported</dt>'
).replace(' title="22,338 downloads in the last 30 days"', '')


DETAILS = """
<dl>
  <div><dt>All time<!-- --> </dt><dd>269,935</dd></div>
  <div><dt>Last 30 days<!-- --> <span>Nov 25, 2026 – Dec 24, 2026 (29/30 days reported)</span></dt>
    <dd>22,338</dd></div>
  <div><dt>Last 7 days</dt><dd>5,974</dd></div>
</dl>
"""


class DownloadTests(unittest.TestCase):
    @mock.patch.object(downloads, "PEPY_BOOTSTRAP", {"vol-trading-strats"})
    def test_only_new_project_404_can_be_pending(self):
        slug = "vol-trading-strats"
        source = f"https://pepy.tech/projects/{slug}"
        with mock.patch.object(downloads, "urlopen", side_effect=HTTPError(source, 404, "", {}, None)):
            pending = downloads.fetch_counts(slug)
        self.assertEqual(pending, {"source": source, "status": "pending"})
        for name, url, code in (("qis", source.replace(slug, "qis"), 404),
                                (slug, source, 403), (slug, source + "/other", 404)):
            with mock.patch.object(downloads, "urlopen", side_effect=HTTPError(url, code, "", {}, None)):
                with self.assertRaises(HTTPError):
                    downloads.fetch_counts(name)
        with mock.patch.object(downloads, "urlopen") as get:
            get.return_value.__enter__.return_value.read.return_value = b"invalid"
            with self.assertRaises(ValueError):
                downloads.fetch_counts(slug)
            get.return_value.__enter__.return_value.read.return_value = DASHBOARD.replace("/qis", "/" + slug).encode()
            self.assertEqual(downloads.fetch_counts(slug)["total"], 269935)

    @mock.patch.object(downloads, "PEPY_BOOTSTRAP", {"vol-trading-strats"})
    def test_pending_badge_keeps_complete_snapshot_and_recovers(self):
        from workflow_support import snapshot

        slug = "vol-trading-strats"
        counts = {name: {"month": 2, "total": 13} for name in downloads.REPOS.values()}
        counts[slug] = {"status": "pending"}
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(
                downloads, "fetch_counts", side_effect=counts.__getitem__):
            root = Path(directory)
            result = downloads.refresh(root)
            self.assertNotIn("total", result["packages"][slug])
            snapshot("downloads", root)
            path = root / f"{slug}-total-blue.svg"
            self.assertIn(">Pending<", path.read_text())
            self.assertIn(">13<", (root / "qis-total-blue.svg").read_text())
            counts[slug] = {"month": 1, "total": 4}
            downloads.refresh(root)
            self.assertIn(">4<", path.read_text())


    def test_incomplete_cards_use_exact_detail_rows_from_one_project(self):
        for html in (
            PARTIAL.replace(' title="269,935 downloads in total on PyPI"', ''),
            PARTIAL.replace("last 30 days &middot; 29/30 reported", "recent downloads"),
            PARTIAL[:PARTIAL.index("<dl>")],
        ):
            with self.subTest(html=html):
                self.assertEqual(downloads.parse_counts(html + DETAILS, "qis"), {
                    "month": 22338, "total": 269935, "month_days_reported": 29,
                })
        complete = DETAILS.replace(" (29/30 days reported)", "")
        self.assertEqual(downloads.parse_counts(DASHBOARD.split("<dl>")[0] + complete, "qis"),
                         {"month": 22338, "total": 269935})

    def test_detail_fallback_rejects_ambiguous_or_inconsistent_counts(self):
        partial = PARTIAL.replace(' title="269,935 downloads in total on PyPI"', '')
        for html in (
            partial.replace("/qis", "/other") + DETAILS,
            partial + DETAILS.replace("22,338", "22,339"),
            partial + DETAILS.replace("269,935", "269,936"),
            PARTIAL.replace('<data value="269935">269.94k</data>', '') +
            DETAILS.replace("269,935", "269,936"),
            partial + DETAILS.replace("269,935", "269.94k"),
            partial + DETAILS.replace("269,935", "10,000"),
            partial + DETAILS.replace("29/30", "28/30"),
            partial + DETAILS.replace("29/30", "31/30"),
            partial + DETAILS.replace("Last 30 days", "Last 7 days"),
            partial + DETAILS.replace("</div>", "</div></dl><dl>", 1),
            partial + DETAILS + DETAILS,
            partial + f"<script>{DETAILS}</script>",
        ):
            with self.subTest(html=html), self.assertRaises(ValueError):
                downloads.parse_counts(html, "qis")

    def test_partial_reporting_uses_exact_month_and_preserves_coverage(self):
        for days in (27, 29, 30):
            html = PARTIAL.replace("29/30", f"{days}/30")
            with self.subTest(days=days):
                self.assertEqual(downloads.parse_counts(html, "qis"), {
                    "month": 22338, "total": 269935, "month_days_reported": days,
                })

    def test_partial_reporting_rejects_unrelated_or_invalid_data(self):
        for html in (
            PARTIAL.replace("29/30", "31/30"),
            PARTIAL.replace("29/30", "29/31"),
            PARTIAL.replace("last 30 days", "last 7 days"),
            PARTIAL.replace('value="22338"', 'value="22.3k"'),
            PARTIAL.replace('value="22338"', 'value="300000"'),
            PARTIAL.replace('value="22338"', 'value="22338"></data><data value="2"'),
            PARTIAL.replace('29/30 reported</dt>', '29/30 reported</dt></div><div><dt>stars</dt>'),
            PARTIAL.replace('<dd><data', '<dd title="1 downloads in the last 30 days"><data'),
        ):
            with self.subTest(html=html), self.assertRaises(ValueError):
                downloads.parse_counts(html, "qis")

    def test_dashboard_uses_exact_values_and_ignores_unrelated_data(self):
        html = f'<script>{DASHBOARD}</script>{DASHBOARD}<data value="59170">59.17k</data>'
        self.assertEqual(downloads.parse_counts(html, "qis"), {"month": 22338, "total": 269935})

    def test_dashboard_rejects_wrong_package_missing_duplicate_and_invalid_counts(self):
        for html in (
            DASHBOARD.replace("/qis", "/other"),
            DASHBOARD[DASHBOARD.index("<dl>"):],
            DASHBOARD.replace("in the last 30 days", "in the last 7 days"),
            DASHBOARD.replace('value="22338"', ""),
            DASHBOARD + DASHBOARD[DASHBOARD.index("<dl>"):],
            DASHBOARD.replace('value="269935"', 'value="269.94k"'),
            DASHBOARD.replace('value="269935"', 'value="269934"'),
            DASHBOARD.replace("269,935", "15,000").replace("269935", "15000"),
        ):
            with self.subTest(html=html), self.assertRaises(ValueError):
                downloads.parse_counts(html, "qis")

    def test_visible_summary_handles_markup_and_ignores_script_copies(self):
        summary = "qis has been downloaded <b>231,050</b> times in total on PyPI, including 19,232 in the last 30 days"
        html = f"<script>{summary}</script><p>{summary}</p>"
        self.assertEqual(downloads.parse_counts(html, "qis"), {"month": 19232, "total": 231050})

    def test_missing_ambiguous_wrong_package_and_invalid_totals_are_rejected(self):
        summary = "qis has been downloaded 20 times in total on PyPI, including 10 in the last 30 days"
        for html in ("Service unavailable", f"<p>{summary}</p><p>{summary}</p>", summary.replace("qis", "other"),
                     summary.replace("including 10", "including 30")):
            with self.subTest(html=html), self.assertRaises(ValueError):
                downloads.parse_counts(html, "qis")

    def test_failed_source_preserves_every_previous_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "counts.json").write_text("previous successful data")
            with mock.patch.object(downloads, "fetch_counts", side_effect=ValueError("source changed")):
                with self.assertRaises(ValueError):
                    downloads.refresh(root)
            self.assertEqual(list(root.iterdir()), [root / "counts.json"])
            self.assertEqual((root / "counts.json").read_text(), "previous successful data")

    def test_snapshot_preserves_exact_counts_and_badge_shows_thousands(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(downloads, "REPOS", {"Example": "qis"}), \
                 mock.patch.object(downloads, "fetch_counts", return_value={
                     "source": "https://pepy.tech/projects/qis", "month": 19232, "total": 231050}):
                snapshot = downloads.refresh(root)
            self.assertEqual(json.loads((root / "counts.json").read_text()), snapshot)
            svg = ET.parse(root / "qis-total-blue.svg").getroot()
            self.assertEqual(svg.find("{http://www.w3.org/2000/svg}text").text, "231K")
            self.assertIn("231,050", svg.get("aria-label"))
            self.assertIn("UTC", svg.get("aria-label"))
            self.assertFalse((root / "qis-month.svg").exists())
            self.assertTrue((root / "updated.svg").exists())


if __name__ == "__main__":
    unittest.main()
