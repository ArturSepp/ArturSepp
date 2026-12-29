"""Positive, negative and Git snapshot tests for the independent citation audit."""

import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import build_publications as master
import check_citations as audit
from citation_checks import Catalogue, Result

JOIM = "seppkastenholz2026convexity"
JUMPS = "packhamliusepp2026"
BARRIER = "liptonsepp2022"
QIS = "sepp2026qisjoss"

# Synthetic records isolate status-transition tests from later editions of the real catalogue.
SOURCE = """% aliases: sepp2026convexity
@article{seppkastenholz2026convexity,
  author = {Sepp, Artur and Kastenholz, Mika},
  title = {An Example of Portfolio Overlays},
  journal = {Journal of Investment Management},
  volume = {25},
  number = {1},
  year = {2027},
  note = {Forthcoming},
  url = {https://example.org/overlays}
}

% aliases: liu2025jumps
@article{packhamliusepp2026,
  author = {Liu, Francis and Packham, Natalie and Sepp, Artur},
  title = {An Example of Jump Risk},
  journal = {Example Journal of Mathematics},
  year = {2027},
  note = {Forthcoming. Preprint DOI 10.48550/arXiv.2501.12345},
  url = {https://arxiv.org/abs/2501.12345}
}

% preprint: https://ssrn.com/abstract=1234567
@article{liptonsepp2022,
  author = {Lipton, Alexander and Sepp, Artur},
  title = {A Study of Barrier Options},
  journal = {Wilmott},
  year = {2022},
  volume = {2022},
  number = {121},
  pages = {74--88},
  doi = {10.1234/example},
  url = {https://example.org/barriers}
}

@article{sepp2026qisjoss,
  author = {Sepp, Artur},
  title = {An Example in {Python}},
  journal = {Example Software Journal},
  volume = {11},
  number = {126},
  year = {2026},
  pages = {11400},
  doi = {10.1234/software},
  url = {https://example.org/software}
}

@article{sepprakhmonov2025,
  author = {Sepp, Artur and Rakhmonov, Parviz},
  title = {An Example of Factor Models},
  journal = {Example Review},
  year = {2025},
  volume = {28},
  number = {3},
  pages = {12},
  url = {https://example.org/hjm}
}

@article{sepprakhmonov2023,
  author = {Sepp, Artur and Rakhmonov, Parviz},
  title = {An Example of Log Volatility},
  journal = {Example Review},
  year = {2023},
  url = {https://example.org/logsv}
}

% aliases: sepp2026rough
@unpublished{sepprakhmonov2026rough,
  author = {Sepp, Artur and Rakhmonov, Parviz},
  title = {Rough stochastic volatility in a simple model: Tests},
  year = {2026},
  note = {Working paper},
  doi = {10.48550/arXiv.2611.12345},
  url = {https://arxiv.org/abs/2611.12345}
}

@unpublished{sepp2026goalbased,
  author = {Sepp, Artur},
  title = {An Example of Allocation},
  year = {2026},
  note = {Working paper},
  url = {https://example.org/allocation}
}"""
CATALOGUE = Catalogue(SOURCE)
BLOCKS = {k: b for k, _, b in master.read_entries(SOURCE)}


def inspect(text, path="paper.bib", repo="Example", catalogue=CATALOGUE):
    result = Result(repo)
    audit.scan_file(catalogue, result, path, text)
    return result


def errors(result):
    return {f["field"] for f in result.findings if f["level"] == "error"}


class StructuredTest(unittest.TestCase):
    def test_all_master_entries_round_trip(self):
        source = master.SOURCE.read_text(encoding="utf-8")
        catalogue = Catalogue(source)
        for key, row, block in master.read_entries(source):
            for label in [key, *row["aliases"].split()]:
                with self.subTest(key=key, label=label):
                    result = inspect(
                        block.replace("{" + key + ",", "{" + label + ","), catalogue=catalogue
                    )
                    self.assertEqual(result.keys, {key})
                    self.assertEqual(result.findings, [])

    def test_revised_working_paper_checks_year_and_link_even_with_earlier_version(self):
        source = """% preprint: https://ssrn.com/abstract=1234567
@unpublished{sepprakhmonov2023b,
  author = {Sepp, Artur and Rakhmonov, Parviz},
  title = {What Is a Robust Stochastic Volatility Model? A Revision},
  year = {2026},
  note = {Working paper},
  url = {https://github.com/ArturSepp/Example/blob/main/paper.pdf}
}"""
        catalogue = Catalogue(source)
        paper = catalogue.entries["sepprakhmonov2023b"]
        citation = (
            f"Sepp and Rakhmonov (2026), [{paper['title']}]({paper['url']}). "
            f"Earlier version [SSRN]({paper['preprint']})."
        )

        def scan(text):
            return inspect(text, "README.md", catalogue=catalogue)

        self.assertEqual(scan(citation).findings, [])
        self.assertEqual(errors(scan(citation.replace("(2026)", "(2023)"))), {"year"})
        missing = scan(citation.replace(paper["url"], paper["preprint"]))
        self.assertEqual([f["field"] for f in missing.findings], ["working paper link"])

    def test_alias_uses_master_year_even_if_key_has_another_year(self):
        row = BLOCKS[JOIM].replace(JOIM, "sepp2026convexity")
        self.assertFalse(inspect(row).findings)
        year = CATALOGUE.entries[JOIM]["year"]
        changed = row.replace("{" + year + "}", "{1901}")
        before = "Intro\n\n" + chr(96) * 3 + "bibtex\n"
        result = inspect(before + changed + "\n" + chr(96) * 3, "README.md")
        self.assertEqual(errors(result), {"year"})
        issue = result.findings[0]
        self.assertEqual((issue["line"], issue["key"], issue["expected"]), (4, JOIM, year))

    def test_master_edit_propagates_without_an_updated_checker(self):
        old = BLOCKS[JOIM]
        year = CATALOGUE.entries[JOIM]["year"]
        source = SOURCE.replace(old, old.replace("{" + year + "}", "{2035}"))
        self.assertEqual(errors(inspect(old, catalogue=Catalogue(source))), {"year"})

    def test_bibtex_fields_and_case_protection(self):
        block = BLOCKS[BARRIER]
        for field in ("author", "title", "year", "journal", "volume", "number", "pages", "doi", "url"):
            expected = "authors" if field == "author" else field
            altered = re.sub(rf"(?m)^(\s*{field}\s*=\s*)\{{.*\}}", r"\g<1>{incorrect}", block)
            with self.subTest(field=field):
                self.assertIn(expected, errors(inspect(altered)))
        self.assertIn("type", errors(inspect(block.replace("@article", "@misc"))))
        self.assertFalse(errors(inspect(BLOCKS[QIS].replace("{Python}", "Python"))))

    def test_forthcoming_article_and_preprint_are_distinct(self):
        row = CATALOGUE.entries[JUMPS]
        b = BLOCKS[JUMPS].replace(JUMPS, "liu2025jumps")
        self.assertIn("year", errors(inspect(b.replace("{" + row["year"] + "}", "{forthcoming}"))))
        b = b.replace(row["preprintdoi"], "unassigned").replace(
            "\n}", ",\n doi={" + row["preprintdoi"] + "}\n}"
        )
        self.assertTrue({"doi", "preprint DOI in note"} <= errors(inspect(b)))

    def test_supplement_cannot_be_relabelled_as_a_preprint(self):
        new = Catalogue(SOURCE.replace("Preprint DOI", "Supplement DOI"))
        stale = BLOCKS[JUMPS]
        self.assertIn("supplement DOI in note", errors(inspect(stale, catalogue=new)))
        self.assertFalse(
            inspect(stale.replace("Preprint DOI", "Supplement DOI"), catalogue=new).findings
        )
        paper = "Liu, Packham and Sepp (2027). An Example of Jump Risk. "
        link = "[arXiv preprint](https://arxiv.org/abs/2501.12345)"
        self.assertIn("source type", errors(inspect(paper + link, "README.md", catalogue=new)))

    def test_stale_joss_and_software_key_collision(self):
        software = "@software{sepp2026qis, author={Sepp, Artur},doi={10.5281/zenodo.123},year=2026}"
        self.assertFalse(inspect(software, "README.md", "QuantInvestStrats").findings)
        paper = (
            BLOCKS[QIS]
            .replace(QIS, "sepp2026qis")
            .replace(CATALOGUE.entries[QIS]["doi"], "QIS_JOSS_DOI_PENDING")
        )
        self.assertIn("doi", errors(inspect(paper, "paper.bib", "OptimalPortfolios")))
        self.assertFalse(inspect("@article{smith,author={Smith, A.},year=2025}").findings)

    def test_identity_conflict_cannot_reassign_key(self):
        self.assertIn("title", errors(inspect(BLOCKS[JOIM].replace(JOIM, BARRIER))))
        by_title = BLOCKS[JOIM].replace(JOIM, "project_key")
        self.assertEqual(inspect(by_title).keys, {JOIM})
        by_doi = BLOCKS[QIS].replace(QIS, "local").replace(CATALOGUE.entries[QIS]["title"], "Other")
        self.assertIn("title", errors(inspect(by_doi)))

    def test_nested_multiline_quoted_and_inline_fields(self):
        title = CATALOGUE.entries[BARRIER]["title"]
        example = BLOCKS[BARRIER].replace("{" + title + "}", '"' + title.replace(" ", "\n  ", 1) + '"')
        self.assertFalse(inspect(example.replace(",\n  ", ", ")).findings)
        self.assertIn("BibTeX", errors(inspect(example.rstrip()[:-1])))
        self.assertIn("duplicate key", errors(inspect(example + "\n" + example)))
        self.assertIn("BibTeX", errors(inspect("@article{bad,year=1990,year=1991}")))

    def test_working_paper_cannot_masquerade_as_an_article(self):
        entry = BLOCKS["sepp2026goalbased"]
        self.assertFalse(inspect(entry).findings)
        self.assertIn("type", errors(inspect(entry.replace("@unpublished", "@article"))))

    def test_pinned_version_has_narrow_scope(self):
        entry = CATALOGUE.entries["sepprakhmonov2026rough"]
        url = (
            "https://github.com/ArturSepp/StochVolModels/blob/v2.20.0/papers/"
            "rough_volterra_lognormal_sv_model_2026/paper/rough_volterra_lognormal.pdf"
        )
        text = (
            "@unpublished{sepp2026rough,author={"
            + entry["author"]
            + "},title={"
            + entry["title"]
            + "},year={"
            + entry["year"]
            + "},url={"
            + url
            + "}}"
        )
        self.assertFalse(inspect(text, repo="StochVolModels").findings)
        self.assertIn("url", errors(inspect(text.replace("v2.20.0", "main"), repo="StochVolModels")))
        self.assertIn("doi", errors(inspect(text, repo="Elsewhere")))

    def test_cff_preferred_and_reference_metadata(self):
        row = CATALOGUE.entries[QIS]
        rec = {
            "type": "article",
            "title": master.plain(row["title"]),
            "authors": [{"family-names": "Sepp", "given-names": "Artur"}],
            "journal": row["journal"],
            "year": int(row["year"]),
            "volume": int(row["volume"]),
            "issue": int(row["number"]),
            "start": int(row["pages"]),
            "doi": row["doi"],
            "url": row["url"],
        }
        data = {
            "cff-version": "1.2.0",
            "type": "software",
            "year": 1980,
            "doi": "10.5281/zenodo.123",
            "preferred-citation": rec,
            "references": [dict(rec, year=1998)],
        }
        result = inspect(yaml.safe_dump(data), "CITATION.cff")
        self.assertEqual(result.checks["CFF"], 2)
        self.assertEqual(errors(result), {"year"})
        self.assertGreater(result.findings[0]["line"], 1)
        del rec["doi"]
        self.assertIn("doi", errors(inspect(yaml.safe_dump(data), "CITATION.cff")))

    @staticmethod
    def exposure_rule():
        rules = json.loads((SCRIPTS / "citation_exclusions.json").read_text(encoding="utf8"))
        title = "Exposure-budget floors for factor loadings under correlated factors"
        return next(rule for rule in rules if rule["reference"]["title"] == title)

    def test_reviewed_reference_is_separate_from_catalogue_and_advisories(self):
        record = self.exposure_rule()
        ref = record["reference"]
        data = {"cff-version": "1.2.0", "references": [ref]}
        result = inspect(yaml.safe_dump(data), "CITATION.cff", "factorlasso")
        self.assertFalse(result.findings)
        self.assertFalse(result.keys)
        self.assertFalse(result.checks)
        result.revision = "a" * 40
        row = result.export()
        [excluded] = row["reviewed_exclusions"]
        self.assertEqual(excluded["title"], ref["title"])
        report = {
            "mode": "github",
            "repositories": [row],
            "catalogue_size": 1,
            "source_sha256": "f" * 64,
        }
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(audit.summarize(report), 0)
        self.assertIn("1 reviewed exclusion", out.getvalue())
        md = audit.markdown(report)
        self.assertIn("0 advisory items", md)
        self.assertIn("Reviewed exclusions", md)
        self.assertIn("CITATION.cff#L" + str(excluded["line"]), md)
        self.assertIn(record["reason"], md)

    def test_exposure_exclusion_requires_an_exact_reference(self):
        ref = self.exposure_rule()["reference"]

        def check(item, repo="factorlasso", path="CITATION.cff", preferred=False):
            key = "preferred-citation" if preferred else "references"
            text = yaml.safe_dump({"cff-version": "1.2.0", key: item if preferred else [item]})
            result = inspect(text, path, repo)
            self.assertFalse(result.reviewed_exclusions)
            self.assertEqual([f["level"] for f in result.findings], ["review"])

        check(ref, repo="FactorModels")
        check(ref, path="nested/CITATION.cff")
        check(ref, preferred=True)
        for change in (
            {"authors": [{"family-names": "Someone", "given-names": "Else"}]},
            {"type": "article"},
            {"year": 2027},
            {"title": "Another working paper"},
            {"notes": "Accepted"},
            {"doi": "10.1234/new"},
            {"url": "https://example.org/new"},
        ):
            with self.subTest(change=change):
                check(dict(ref, **change))

        # A second copy must be reviewed, even if it matches the first.
        data = {"cff-version": "1.2.0", "references": [ref, dict(ref)]}
        result = inspect(yaml.safe_dump(data), "CITATION.cff", "factorlasso")
        self.assertEqual(len(result.reviewed_exclusions), 1)
        self.assertEqual([f["level"] for f in result.findings], ["review"])

        # A later entry in the master always takes precedence over an old exclusion.
        catalogue = Catalogue(SOURCE.replace("An Example of Allocation", ref["title"]))
        data = {"cff-version": "1.2.0", "references": [ref]}
        result = inspect(yaml.safe_dump(data), "CITATION.cff", "factorlasso", catalogue)
        self.assertEqual(result.checks["CFF"], 1)
        self.assertFalse(result.reviewed_exclusions)
        self.assertIn("type", errors(result))

    def test_cff_duplicate_field(self):
        with self.assertRaisesRegex(ValueError, "duplicate CFF"):
            inspect("cff-version: 1.2.0\nx: 1\nx: 2", "CITATION.cff")

    def test_inventory_detects_a_checker_rejecting_the_canonical_issue(self):
        row = CATALOGUE.entries["sepprakhmonov2025"]
        issue = f"{row['volume']}({row['number']})"
        fields = {
            "title": master.plain(row["title"]),
            "year": row["year"],
            "venue": master.venue_line(row),
            "retired_strings": [issue],
        }
        data = json.dumps({"papers": {"hjm": fields}})
        self.assertEqual(errors(inspect(data, "scripts/docs_inventory.json")), {"volume and issue"})


class ProseTest(unittest.TestCase):
    def test_scope_and_companion_year(self):
        path = "docs/convexity_premium.md"
        year = CATALOGUE.entries[JOIM]["year"]
        text = f"Sepp and Kastenholz ({year}). The companion study (Sepp and Kastenholz, 2026, working paper)."
        self.assertFalse(errors(inspect(text, path, "QuantInvestStrats")))
        self.assertIn("year", errors(inspect(text.replace(year, "1998", 1), path, "QuantInvestStrats")))
        self.assertFalse(inspect("Sepp and Kastenholz (2026).", "other.md").findings)

    def test_multiline_short_reference_in_docstring(self):
        path = "src/stochvolmodels/models/logsv/affine_expansion.py"
        result = inspect('"""As in Sepp and\nRakhmonov (1990)."""', path, "StochVolModels")
        self.assertEqual(errors(result), {"year"})

    def test_acceptance_date_is_not_issue_year(self):
        year = CATALOGUE.entries[JOIM]["year"]
        text = (
            f"Sepp, A., and Kastenholz, M. ({year}). An Example of Portfolio Overlays. "
            "Journal of Investment Management, 25(1), forthcoming. Accepted on 25 September 2026."
        )
        self.assertFalse(errors(inspect(text, "README.md")))
        self.assertIn("volume and issue", errors(inspect(text.replace("25(1)", "25(2)"), "README.md")))
        self.assertIn("year", errors(inspect(text.replace(year, "1980", 1), "README.md")))

    def test_prose_identifiers_and_pages(self):
        row = CATALOGUE.entries[BARRIER]
        text = f"Lipton and Sepp (2022). {row['title']}. Wilmott 2022(121), 74–88. DOI {row['doi']}."
        self.assertFalse(errors(inspect(text, "docs/intro.md")))
        self.assertIn(
            "DOI", errors(inspect(text.replace(row["doi"], "10.1234/wrong"), "docs/intro.md"))
        )
        self.assertIn("pages", errors(inspect(text.replace("74–88", "74–89"), "docs/intro.md")))

    def test_source_links_and_article_numbers(self):
        text = "Lipton and Sepp (2022). A Study of Barrier Options. Wilmott (2022). "
        self.assertIn(
            "year", errors(inspect(text.replace("Wilmott (2022)", "Wilmott (2023)"), "README.md"))
        )
        self.assertIn(
            "source link", errors(inspect(text + "https://example.org/software", "README.md"))
        )
        self.assertIn(
            "preprint link", errors(inspect(text + "https://ssrn.com/abstract=7654321", "README.md"))
        )
        self.assertFalse(
            errors(
                inspect(
                    text + "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1234567", "README.md"
                )
            )
        )
        text = "Sepp (2026). An Example in Python. Example Software Journal, 11(126), 123."
        self.assertIn("article number", errors(inspect(text, "README.md")))

    def test_index_year_inside_a_path_does_not_date_the_article(self):
        text = (
            "| [\x60paper_2027\x60](paper_2027/readme.md) | Liu, Packham and Sepp, "
            "accepted in Example Journal of Mathematics. [2025 preprint](https://arxiv.org/abs/2501.12345) |"
        )
        result = inspect(text, "papers/README.md")
        self.assertEqual(
            [(x["field"], x["level"]) for x in result.findings], [("journal year", "review")]
        )
        self.assertIn(
            "year", errors(inspect(text.replace("Sepp,", "Sepp (2025),"), "papers/README.md"))
        )
        text = "| [Rough stochastic volatility in a simple model](README.md) | Figures |"
        self.assertEqual(inspect(text, "papers/README.md").findings[0]["field"], "working paper link")

    def test_notebook_outputs_are_ignored(self):
        cell = {"cell_type": "code", "source": ["print(42)"], "outputs": [BLOCKS[QIS]]}
        result = inspect(
            json.dumps({"cells": [cell, {"cell_type": "markdown", "source": [BLOCKS[BARRIER]]}]}),
            "demo.ipynb",
        )
        self.assertEqual(result.keys, {BARRIER})

    def test_non_catalogue_title_is_advisory(self):
        report = inspect("@article{local,author={Sepp, Artur},title={Other research},year=2026}")
        self.assertEqual([i["level"] for i in report.findings], ["review"])

    def test_manuscripts_and_history_are_outside_scope(self):
        for name in [
            "papers/p/paper/main.tex",
            "papers/p/paper/refs.bib",
            "paper.md",
            "CHANGELOG.md",
            "docs/audit/old.json",
            "agents/private.md",
            "tests/test_info.py",
        ]:
            self.assertFalse(audit.eligible(name))
        for name in ["paper.bib", "docs/paper.md", "papers/p/README.md", "src/example.py"]:
            self.assertTrue(audit.eligible(name))


class RunnerTest(unittest.TestCase):
    def test_missing_checkout_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = audit.run(SOURCE, Path(tmp), "head", ["FactorModels"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(audit.summarize(report), 2)
        self.assertIn("Incomplete scans", audit.markdown(report))

    def test_git_reads_head_and_worktree_without_running_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "README.md"

            def git(*args):
                return subprocess.check_output(
                    ["git", "-C", str(root), *args], stderr=subprocess.STDOUT
                )

            git("init", "-q")
            path.write_text(BLOCKS[JOIM], encoding="utf8")
            (root / "CITATION.cff").write_text("cff-version: 1.2.0\ntype: software\n", encoding="utf8")
            (root / "script.py").write_text("raise RuntimeError('never import')", encoding="utf8")
            git("add", "--", "README.md", "CITATION.cff", "script.py")
            tree = git("write-tree").strip().decode()
            # A tree is enough to exercise ls-tree and cat-file. No commits or networking.
            path.write_text(BLOCKS[JOIM].replace("{2027}", "{1999}"), encoding="utf8")
            (root / "untracked.md").write_text(BLOCKS[BARRIER], encoding="utf8")
            head = Result("Example")
            audit.scan(CATALOGUE, head, root, tree)
            self.assertFalse(head.findings)
            self.assertEqual(head.files, 3)
            result = inspect(path.read_text(encoding="utf8"), "README.md")
            self.assertEqual(errors(result), {"year"})
            self.assertEqual(
                [n for n, _ in audit.sources(root, None)], ["CITATION.cff", "README.md", "script.py"]
            )

    def test_hosted_scan_uses_public_snapshots_only(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(
                audit.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
            ) as clone,
        ):
            dest = audit.collect("FactorModels", Path(tmp))
            self.assertEqual(dest.parent, Path(tmp))
            command = clone.call_args.args[0]
            self.assertIn("--no-checkout", command)
            self.assertIn("--depth=1", command)
            self.assertIn("https://github.com/ArturSepp/FactorModels.git", command)
            self.assertEqual(clone.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")

    def test_online_transport_failure_never_silently_skips_a_repo(self):
        with patch.object(audit, "collect", side_effect=OSError("unavailable")):
            result = audit.run(SOURCE, Path("."), "github", ["StochVolModels"])
        self.assertEqual(result["repositories"][0]["findings"][0]["level"], "incomplete")

    def test_status_codes_and_report_links(self):
        r = Result("Example", revision="a" * 40, path="docs/test.md")
        r.report(14, JOIM, "title", "a | b", "new", level="review")
        report = {
            "mode": "head",
            "repositories": [r.export()],
            "catalogue_size": 1,
            "source_sha256": "f" * 64,
        }
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(audit.summarize(report), 0)
            r.report(20, JOIM, "year", 1990, 2027)
            report["repositories"] = [r.export()]
            self.assertEqual(audit.summarize(report), 1)
        self.assertIn("a" * 40 + "/docs/test.md#L14", audit.markdown(report))

    def test_workflow_is_read_only(self):
        workflow = SCRIPTS.parent / ".github/workflows/citations.yml"
        doc = yaml.load(workflow.read_text(encoding="utf8"), Loader=yaml.BaseLoader)
        self.assertEqual(doc["permissions"], {"contents": "read"})
        self.assertEqual(set(doc["on"]), {"schedule", "workflow_dispatch", "push"})
        self.assertIn("publications.bib", doc["on"]["push"]["paths"])
        self.assertIn("scripts/citation_exclusions.json", doc["on"]["push"]["paths"])
        self.assertTrue(
            any("--source github" in s.get("run", "") for s in doc["jobs"]["validate"]["steps"])
        )
        self.assertTrue(
            all(
                len(s["uses"].split("@")[-1]) == 40
                for s in doc["jobs"]["validate"]["steps"]
                if "uses" in s
            )
        )


if __name__ == "__main__":
    unittest.main()
