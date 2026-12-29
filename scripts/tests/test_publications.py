"""Check the shared paper catalogue and the exact BibTeX shown on GitHub."""

import importlib.util
import json
import re
import shutil
import struct
import tempfile
import unittest
from datetime import date
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

SPEC = importlib.util.spec_from_file_location(
    "build_publications", Path(__file__).resolve().parents[1] / "build_publications.py"
)
catalogue = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(catalogue)


# Parser tests need a standalone entry, independent of annotations on the first real paper.
EXAMPLE_ARTICLE = """@article{example2027,
  author = {Sepp, Artur},
  title = {An example paper},
  journal = {Example Journal},
  year = {2027},
  note = {Forthcoming},
  url = {https://example.org/article}
}"""


class PublicationTests(unittest.TestCase):
    def test_page_matches_source_and_keys(self):
        source = catalogue.SOURCE.read_text(encoding="utf-8")
        page = catalogue.PAGE.read_text(encoding="utf-8")
        self.assertEqual(catalogue.render(source), page)
        for key, _, block in catalogue.read_entries(source):
            with self.subTest(key=key):
                self.assertEqual(page.count(f'<a name="{key}"></a>'), 1)
                self.assertEqual(page.count(f"```bibtex\n{block}\n```"), 1)

    def test_bad_input_cannot_silently_change_references(self):
        key, data, block = catalogue.read_entries(EXAMPLE_ARTICLE)[0]
        for bad in (
            "% A stray @article in a comment\n\n" + block,
            block + "\n\n" + block,
            block + "\n\n" + block.replace(key, "anotherkey", 1),
            block.replace("},\n", "}\n", 1),
            block.replace(data["year"], "TBD"),
            block.replace(data["title"], "{Unclosed"),
            block.replace(data["url"], "invalid"),
            block.replace("@article", "@unpublished"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                catalogue.read_entries(bad)

    def test_publication_preserves_link(self):
        block = EXAMPLE_ARTICLE
        block = "\n".join(line for line in block.splitlines() if not line.strip().startswith("note "))
        key = catalogue.read_entries(block)[0][0]
        self.assertIn("**Published**", catalogue.render(block))
        self.assertIn("**Forthcoming**", catalogue.render(block.replace(
            "\n  url ", "\n  note = {Forthcoming},\n  url "
        )))
        self.assertIn(f"](#{key})", catalogue.render(block))

    def test_site_and_markdown_have_the_same_records(self):
        source = catalogue.SOURCE.read_text(encoding="utf-8")
        files = catalogue.site_files(source)
        self.assertEqual(set(files), {
            "index.html", "sitemap.xml", "publications/index.html", "publications/publications.bib",
            "publications/og.png",
        })
        self.assertEqual(files["publications/publications.bib"], source)
        self.assertIn('href="publications/"', files["index.html"])
        sitemap = ElementTree.fromstring(files["sitemap.xml"])
        self.assertEqual(sitemap.findtext(".//{*}loc"), catalogue.SITE_URL)
        self.assertIsInstance(date.fromisoformat(sitemap.findtext(".//{*}lastmod")), date)
        site = files["publications/index.html"]
        self.assertIn(f'property="og:image" content="{catalogue.SITE_URL}og.png"', site)
        self.assertIn('name="twitter:card" content="summary_large_image"', site)
        image = files["publications/og.png"]
        self.assertTrue(image.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(struct.unpack(">II", image[16:24]), (1200, 630))
        self.assertIn(f'rel="canonical" href="{catalogue.SITE_URL}"', site)
        self.assertIn('href="publications.bib" download', site)
        markdown = catalogue.render(source)
        self.assertIn(catalogue.SITE_URL, markdown)
        keys = re.findall(r'<a name="([^"]+)"></a>\n\n\*\*[^\n]+\*\* · \[\d{4}\]', markdown)
        self.assertEqual(re.findall(r'<article id="([^"]+)"', site), keys)
        blocks = [unescape(text) for text in re.findall(r"<pre><code>(.*?)</code></pre>", site, re.DOTALL)]
        self.assertEqual(blocks, re.findall(r"```bibtex\n(.*?)\n```", markdown, re.DOTALL))
        self.assertEqual(len(blocks), len(keys))
        records = {k: d for k, d, _ in catalogue.read_entries(source)}
        schema = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', site)[1])
        graph = {node["@type"]: node for node in schema["@graph"]}
        self.assertEqual(graph["ProfilePage"]["mainEntity"], {"@id": graph["Person"]["@id"]})
        self.assertEqual(graph["Person"]["@id"], catalogue.PERSON_ID)
        self.assertEqual(graph["Person"]["sameAs"], [url for _, url in catalogue.PROFILES])
        self.assertEqual(graph["ProfilePage"]["about"]["@id"], graph["ItemList"]["@id"])
        items = graph["ItemList"]["itemListElement"]
        self.assertEqual(len(items), len(keys))
        for key, item in zip(keys, items, strict=True):
            self.assertIn(f'href="#{key}"', site)
            paper = item["item"]
            self.assertEqual(paper["url"], records[key]["url"])
            self.assertEqual(paper["name"], catalogue.plain(records[key]["title"]))
            data = records[key]
            self.assertIn({"@id": catalogue.PERSON_ID}, paper["author"])
            self.assertEqual(paper["@id"], catalogue.SITE_URL + "#" + key)
            self.assertTrue(data["topics"])
            self.assertEqual(paper["keywords"], [catalogue.TOPICS[t] for t in data["topics"].split()])
            title = catalogue.plain(data["title"])
            primary = "https://doi.org/" + data["doi"] if "doi" in data else data["url"]
            self.assertIn(f"**[{title}]({primary})**", markdown)
            self.assertIn(f'href="{escape(primary)}">{escape(title)}</a></h3>', site)
            self.assertIn(f'<a class="permalink" href="#{key}"', site)
            if data["section"] == "Published":
                self.assertEqual(paper["datePublished"], data["year"])
            else:
                self.assertNotIn("datePublished", paper)
            if data["section"] == "Working papers":
                self.assertNotIn("isPartOf", paper)
                self.assertEqual(paper["dateCreated"], data["year"])
                self.assertEqual(paper["creativeWorkStatus"], "Working paper")
            if "doi" in data:
                self.assertEqual(paper["identifier"], "https://doi.org/" + data["doi"])
            else:
                self.assertNotIn("identifier", paper)
            for label, url in catalogue.source_links(data):
                self.assertIn(f"[{label}]({url})", markdown)
                self.assertIn(f'href="{url}">{label}</a>', unescape(site))
            if doi := catalogue.doi_link(data):
                self.assertIn(f"[{doi[0]}]({doi[1]})", markdown)
                self.assertIn(f'href="{doi[1]}">{doi[0]}</a>', site)

    def test_profile_links_and_download_follow_the_title(self):
        source = catalogue.SOURCE.read_text(encoding="utf-8")
        markdown = catalogue.render(source).split("<!-- Generated", 1)[0]
        html = catalogue.site_files(source)["publications/index.html"]
        header = html.split("<header>", 1)[1].split("</header>", 1)[0]
        self.assertLess(header.index("</h1>"), header.index("Profile"))
        self.assertLess(header.index("</nav>"), header.index("Download all citations (BibTeX)"))
        self.assertTrue(markdown.startswith("**[Artur Sepp](https://artursepp.com/) / Research publications**"))
        self.assertIn("<br>\n[Download all citations (BibTeX)](../publications.bib)", markdown)
        profile_row = markdown.split("**Profile**", 1)[1].splitlines()[0]
        nav = unescape(header.split("<nav ", 1)[1].split("</nav>", 1)[0])
        self.assertNotIn("arxiv.org/user/", nav)
        self.assertTrue(nav.rstrip().endswith('href="https://artursepp.com/research/">Personal Website</a>'))
        self.assertTrue(profile_row.endswith("[Personal Website](https://artursepp.com/research/)<br>"))
        for label, url in catalogue.HEADER_LINKS:
            self.assertIn(f' href="{url}">{label}</a>', nav)
            self.assertIn(f"[{label}]({url})", profile_row)

    def test_new_tabs_preserve_download_home_and_in_page_navigation(self):
        class Links(HTMLParser):
            def __init__(self):
                super().__init__()
                self.links = []

            def handle_starttag(self, tag, attrs):
                if tag == "a":
                    self.links.append(dict(attrs))

        source = catalogue.SOURCE.read_text(encoding="utf-8")
        parser = Links()
        html = catalogue.site_files(source)["publications/index.html"]
        parser.feed(html)
        self.assertNotIn("window.open", html)
        self.assertNotIn("noreferrer", html)
        self.assertNotIn('content="no-referrer"', html)
        self.assertTrue(parser.links)
        for link in parser.links:
            with self.subTest(url=link["href"]):
                if link["href"].startswith("#") or link["href"] == "https://artursepp.com/" or "download" in link:
                    self.assertNotIn("target", link)
                else:
                    self.assertEqual(link.get("target"), "_blank")
                    self.assertIn("noopener", link.get("rel", "").split())

    def test_working_papers_are_separate_and_can_be_promoted(self):
        source = catalogue.SOURCE.read_text(encoding="utf-8")
        sections = catalogue.group_entries(source)
        working = sections["Working papers"]
        self.assertTrue(working)
        self.assertIn(f"[Working papers ({len(working)})](#working-papers)", catalogue.render(source))
        site = catalogue.site_files(source)["publications/index.html"]
        self.assertIn('data-status="working-papers"', site)
        for label, rows in sections.items():
            anchor = catalogue.section_id(label)
            segment = site.split(f'<section class="group" id="{anchor}"', 1)[1].split("</section>", 1)[0]
            self.assertEqual(re.findall(r'<article id="([^"]+)"', segment), [row[0] for row in rows])
        key, _, block = working[0]
        published = block.replace("@unpublished", "@article").replace(
            "note    = {Working paper}", "journal = {Journal of Finance}"
        )
        published = re.sub(r'  doi +.*\n', '', published)
        self.assertEqual(catalogue.group_entries(published)["Published"][0][0], key)

    def test_online_article_keeps_its_supplement_separate(self):
        source = """% supplement: https://ssrn.com/abstract=1234567
@article{test2027,
  title = {Example},
  author = {Sepp, Artur},
  year = {2026},
  journal = {Example Journal},
  doi = {10.1234/example},
  note = {Published online 24 December 2026. Supplement DOI 10.2139/ssrn.1234567},
  url = {https://example.org/article}
}"""
        key, data, block = catalogue.read_entries(source)[0]
        self.assertEqual((key, data["section"]), ("test2027", "Published"))
        self.assertEqual(catalogue.primary_url(data), "https://doi.org/10.1234/example")
        self.assertEqual(list(catalogue.source_links(data)), [
            ("Publisher", "https://example.org/article"),
            ("SSRN supplement", "https://ssrn.com/abstract=1234567"),
        ])
        for page in (catalogue.render(source), catalogue.paper_html(key, data, block)):
            self.assertIn("SSRN supplement", page)
            self.assertNotIn("SSRN preprint", page)
            self.assertIn("10.1234/example", page)
        for invalid in (source.split("\n", 1)[1], source.replace("=1234567", "=7654321"),
                        source.replace("December 2026", "December 2027"),
                        source.replace("  doi = {10.1234/example},\n", "")):
            with self.assertRaises(ValueError):
                catalogue.read_entries(invalid)

    def test_forthcoming_article_keeps_issue_year_with_earlier_doi(self):
        source = """% supplement: https://ssrn.com/abstract=1234567
@article{example,
  author = {Sepp, Artur},
  title = {Example},
  journal = {Example Journal},
  year = {2027},
  doi = {10.1234/example.2026.1},
  note = {Forthcoming. Supplement DOI 10.2139/ssrn.1234567},
  url = {https://doi.org/10.1234/example.2026.1}
}"""
        _, data, _ = catalogue.read_entries(source)[0]
        self.assertEqual((data["section"], data["year"]), ("Forthcoming", "2027"))
        self.assertEqual(catalogue.primary_url(data), "https://doi.org/10.1234/example.2026.1")
        self.assertEqual(list(catalogue.source_links(data)), [
            ("Publisher", "https://doi.org/10.1234/example.2026.1"),
            ("SSRN supplement", "https://ssrn.com/abstract=1234567"),
        ])
        for invalid in (source.replace("=1234567", "=7654321"),
                        source.replace("Supplement DOI", "Preprint DOI")):
            with self.assertRaises(ValueError):
                catalogue.read_entries(invalid)

    def test_online_supplement_is_distinct_from_preprint_and_article(self):
        source = """@article{examplekey,
  title = {Example},
  author = {Sepp, Artur},
  year = {2027},
  journal = {Example Journal},
  note = {Forthcoming. Supplement DOI 10.2139/ssrn.1234567},
  url = {https://ssrn.com/abstract=1234567}
}"""
        key, data, block = catalogue.read_entries(source)[0]
        self.assertEqual(data["section"], "Forthcoming")
        self.assertNotIn("doi", data)
        self.assertNotIn("preprintdoi", data)
        self.assertEqual(data["supplementdoi"], "10.2139/ssrn.1234567")
        self.assertIn(data["supplementdoi"], catalogue.search_text(key, data))
        for rendered in (catalogue.render(source), catalogue.paper_html(key, data, block)):
            self.assertIn("SSRN supplement", rendered)
            self.assertIn("Supplement DOI 10.2139/ssrn.1234567", rendered)
            self.assertNotIn("SSRN preprint", rendered)
        for invalid in (source.replace("=1234567", "=7654321"),
                        source.replace("https://ssrn.com/abstract=1234567", "https://example.org/paper")):
            with self.assertRaises(ValueError):
                catalogue.read_entries(invalid)

    def test_distinguish_publication_doi_from_preprint_doi(self):
        journal = """@article{articlekey,
  author = {Sepp, Artur},
  title = {Example},
  journal = {Journal},
  year = {2027},
  doi = {10.1234/example},
  url = {https://example.org/article/10.1234/example}
}"""
        working = """@unpublished{manuscript,
  author = {Sepp, Artur},
  title = {Example manuscript},
  year = {2026},
  note = {Working paper},
  doi = {10.2139/ssrn.1234567},
  url = {https://ssrn.com/abstract=1234567}
}"""
        forthcoming = working.replace("@unpublished", "@article").replace(
            "note = {Working paper},\n  doi = {", "journal = {Journal},\n  note = {Forthcoming. Preprint DOI "
        )
        self.assertIn("[Preprint DOI 10.2139/ssrn.1234567]", catalogue.render(forthcoming))
        self.assertIn("[Publisher](https://example.org/article/", catalogue.render(journal))
        for bad in (
            journal.replace("10.1234/example", "10.2139/ssrn.1234567"),
            journal.replace("10.1234/example", "10.1234/wrong", 1),
            journal.replace("https://example.org/article/10.1234/example", "https://doi.org/10.1234/other"),
            working.replace("https://ssrn.com/abstract=1234567", "https://doi.org/10.2139/ssrn.1234567"),
            journal.replace("10.1234/example", "not-a-doi"),
            working.replace("1234567", "1234568", 1),
            working.replace("Working paper", "Forthcoming"),
            working.replace("@unpublished", "@article"),
            forthcoming.replace("1234567", "1234568", 1),
            journal + "\n\n" + journal.replace("articlekey", "otherkey").replace(
                "Example", "Another paper").replace("example.org", "another.org"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                catalogue.read_entries(bad)

    def test_compact_citation_and_annotated_links(self):
        block = """@article{example,
  author = {Sepp, Artur and Rakhmonov, Parviz},
  title = {Log-normal stochastic volatility model with quadratic drift},
  journal = {International Journal of Theoretical and Applied Finance},
  year = {2023},
  volume = {26},
  number = {8},
  pages = {2450003},
  url = {https://example.org/paper}
}"""
        source = ("% preprint: https://ssrn.com/abstract=2522425\n"
                  "% replication: https://github.com/ArturSepp/StochVolModels/tree/main/papers/example\n"
                  + block)
        _, data, raw = catalogue.read_entries(source)[0]
        self.assertEqual(raw, block)
        self.assertEqual([label for label, _ in catalogue.source_links(data)],
                         ["Publisher", "SSRN preprint", "Replication code"])
        authors = "Sepp, A. and Rakhmonov, P."
        venue = "International Journal of Theoretical and Applied Finance, 26(8), 2450003"
        for page in (catalogue.render(source), catalogue.site_files(source)["publications/index.html"]):
            self.assertIn(authors, page)
            self.assertIn(venue, page)
            self.assertNotIn("% replication:", page)
        data["author"] = "Sepp, Artur and Hansen, Emilie H. and Kastenholz, Mika"
        self.assertEqual(catalogue.author_line(data), "Sepp, A., Hansen, E. H. and Kastenholz, M.")
        for bad in (source.replace("ssrn.com", "example.org"),
                    source.replace("github.com/ArturSepp", "example.org"),
                    "% software: https://github.com/ArturSepp/Example\n" + source,
                    "% preprint: https://arxiv.org/abs/2510.21297\n" + source):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                catalogue.read_entries(bad)

    def test_multiple_preprints_keep_publisher_and_ssrn_first(self):
        article = """@article{example,
  author = {Lipton, Alex and Sepp, Artur},
  title = {Example},
  journal = {Wilmott},
  year = {2022},
  doi = {10.1234/example},
  url = {https://doi.org/10.1234/example}
}"""
        ssrn = "% preprint: https://ssrn.com/abstract=1234567\n"
        arxiv = "% arxiv: https://arxiv.org/abs/2202.07849\n"
        _, data, block = catalogue.read_entries(arxiv + ssrn + article)[0]
        self.assertEqual(block, article)
        self.assertEqual([label for label, _ in catalogue.source_links(data)],
                         ["Publisher", "SSRN preprint", "arXiv preprint"])
        self.assertEqual(catalogue.person_ref("Alex Lipton"), catalogue.person_ref("Alexander Lipton"))
        preprint = """@unpublished{exampletwo,
  author = {Sepp, Artur},
  title = {Example two},
  year = {2026},
  note = {Working paper},
  url = {https://arxiv.org/abs/2601.12345}
}"""
        _, data, _ = catalogue.read_entries(ssrn + preprint)[0]
        self.assertEqual([label for label, _ in catalogue.source_links(data)],
                         ["SSRN preprint", "arXiv preprint"])
        for bad in (arxiv + preprint, ssrn.replace("preprint:", "arxiv:") + article,
                    ssrn + article + "\n\n" + ssrn + preprint):
            with self.assertRaises(ValueError):
                catalogue.read_entries(bad)

    def test_topics_and_search_exclude_accidental_url_matches(self):
        source = catalogue.SOURCE.read_text(encoding="utf-8")
        page = catalogue.site_files(source)["publications/index.html"]
        for tag in catalogue.TOPICS:
            self.assertIn(f'data-topic="{tag}"', page)
        for key, data, _ in catalogue.read_entries(source):
            index = catalogue.search_text(key, data)
            self.assertIn(f'data-search="{escape(index)}"', page)
            self.assertIn(key, index)
            self.assertNotIn("https://", index)
            self.assertNotIn("risk.net", index)
            for value in [*catalogue.author_names(data), *data["aliases"].split()]:
                self.assertIn(value, index)
        block = catalogue.read_entries(source)[0][2]
        for tags in ("vol vol", "digital unknown", "vol,credit"):
            with self.assertRaises(ValueError):
                catalogue.read_entries(f"% topics: {tags}\n" + block)

    def test_github_working_paper_links_manuscript_and_earlier_ssrn_separately(self):
        source = """% preprint: https://ssrn.com/abstract=1234567
@unpublished{revision,
  author = {Sepp, Artur},
  title = {A revised working paper},
  year = {2026},
  note = {Working paper},
  url = {https://github.com/ArturSepp/Example/blob/main/paper.pdf}
}"""
        _, data, _ = catalogue.read_entries(source)[0]
        self.assertEqual(catalogue.primary_url(data), data["url"])
        self.assertEqual(list(catalogue.source_links(data)), [
            ("Manuscript", data["url"]), ("Earlier SSRN version", data["preprint"]),
        ])
        for page in (catalogue.render(source), catalogue.site_files(source)["publications/index.html"]):
            self.assertIn("Earlier SSRN version", page)
            self.assertNotIn("Publisher", page)

    def test_aliases_resolve_without_duplicate_citations(self):
        key, _, block = catalogue.read_entries(EXAMPLE_ARTICLE)[0]
        source = "% aliases: LegacyKey\n" + block
        html = catalogue.site_files(source)["publications/index.html"]
        self.assertIn(f'id="{key}" data-aliases="LegacyKey"', html)
        self.assertEqual(html.count("<article "), 1)
        for invalid in (key.upper(), "twice Twice", "unsafe/alias"):
            with self.assertRaises(ValueError):
                catalogue.read_entries(source.replace("LegacyKey", invalid))

    def test_html_escapes_title_and_script_boundaries(self):
        _, record, block = catalogue.read_entries(EXAMPLE_ARTICLE)[0]
        source = block.replace(record["title"], "Rates < 1 & volatility </script>")
        html = catalogue.site_files(source)["publications/index.html"]
        self.assertIn("Rates &lt; 1 &amp; volatility &lt;/script&gt;", html)
        self.assertIn(r"Rates \u003c 1 & volatility \u003c/script>", html)

    def test_reviewed_openalex_badges_are_scoped_to_the_correct_article(self):
        source = catalogue.SOURCE.read_text(encoding="utf-8")
        entries = catalogue.read_entries(source)
        badges = catalogue.reviewed_badges(entries, require_all=True)
        site = catalogue.site_files(source, require_all=True)
        page = site["publications/index.html"]
        self.assertEqual(page.count('class="openalex-impact"'), len(badges))
        self.assertEqual(source, site["publications/publications.bib"])
        self.assertNotIn("openalex-impact", catalogue.render(source))
        for key, _, _ in entries:
            article = page.split(f'<article id="{key}"', 1)[1].split("</article>", 1)[0]
            if key in badges:
                self.assertIn(badges[key], article.split("</details>", 1)[1])
            else:
                self.assertNotIn("openalex-impact", article)

    def test_openalex_review_checks_version_thresholds_and_peer_year(self):
        rows = [("example", {"section": "Published", "doi": "10.1234/Example"}, "")]
        item = {"key": "example", "doi": "10.1234/example", "work": "W123", "year": 2021,
                "subfield": "Finance", "percentile": .9834, "fwci": 12.31, "top10": True}

        def make(*items):
            snapshot = {"observed": "2024-12-24", "articles": list(items)}
            return catalogue.openalex_badges(rows, snapshot, require_all=True)["example"]

        badge = make(item)
        self.assertIn("Top 1.7% of 2021 Finance articles", badge)
        self.assertIn("12.3× expected citations", badge)
        self.assertIn("Provisional", badge)
        self.assertIn("24 Dec 2024", badge)
        self.assertIn("https://openalex.org/W123", badge)
        self.assertNotIn("Provisional", make(dict(item, year=2020)))
        self.assertIn("A &amp; B", make(dict(item, subfield="A & B")))
        for change in ({"work": 'W123" onclick="'}, {"key": "other"}, {"doi": "10.1234/other"},
                       {"top10": False}, {"percentile": .899999}, {"fwci": float("nan")},
                       {"year": 2025}, {"unexpected": "data"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                make({**item, **change})
        with self.assertRaises(ValueError):
            make(item, item)
        rows[0][1]["section"] = "Working papers"
        with self.assertRaises(ValueError):
            make(item)

    def test_statcounter_is_optional_and_scoped_to_the_publications_page(self):
        source = catalogue.SOURCE.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as temp:
            templates = shutil.copytree(catalogue.TEMPLATES, Path(temp) / "templates")
            config = templates / "statcounter.json"
            with patch.object(catalogue, "TEMPLATES", templates):
                config.write_text('{"sc_project":null,"sc_security":null}', encoding="utf-8")
                disabled = catalogue.site_files(source)
                config.write_text('{"sc_project":123456,"sc_security":"ab1234cd"}', encoding="utf-8")
                enabled = catalogue.site_files(source)
        page = "publications/index.html"
        self.assertNotIn("statcounter", disabled[page].lower())
        self.assertEqual({name for name in enabled if enabled[name] != disabled[name]}, {page})
        self.assertEqual(enabled[page].count("https://www.statcounter.com/counter/counter.js"), 1)
        self.assertIn(f'location.origin + location.pathname !== "{catalogue.SITE_URL}"', enabled[page])
        self.assertIn("window.sc_project = 123456;", enabled[page])
        self.assertIn('window.sc_security = "ab1234cd";', enabled[page])
        self.assertIn("Statcounter privacy", enabled[page])
        self.assertEqual(enabled["publications/publications.bib"], source)

    def test_statcounter_rejects_incomplete_and_unsafe_config(self):
        for config in ({"sc_project": 11}, {"sc_project": 11, "sc_security": None},
                       {"sc_project": None, "sc_security": "ab1234cd"},
                       {"sc_project": 11, "sc_security": "</script>"},
                       {"sc_project": True, "sc_security": "ab1234cd"},
                       {"sc_project": 11, "sc_security": "ab1234cd", "api_key": "unused"}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                catalogue.statcounter_assets(config)

    def test_build_detects_stale_or_unexpected_site_files(self):
        with tempfile.TemporaryDirectory() as temp:
            site, page = Path(temp) / "site", Path(temp) / "page.md"
            with (patch.object(catalogue, "SITE", site), patch.object(catalogue, "PAGE", page),
                  patch("sys.argv", ["build_publications.py"]) as args,
                  patch("sys.stdout"), patch("sys.stderr")):
                catalogue.main()
                args.append("--check")
                catalogue.main()
                image = site / "publications/og.png"
                png = image.read_bytes()
                image.write_bytes(b"stale")
                with self.assertRaises(SystemExit):
                    catalogue.main()
                image.write_bytes(png)
                (site / "publications/index.html").write_text("stale", encoding="utf-8")
                with self.assertRaises(SystemExit):
                    catalogue.main()
                args.pop()
                (site / "private.txt").touch()
                with self.assertRaises(SystemExit):
                    catalogue.main()
