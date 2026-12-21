"""Exported references name the record, the source and where it states the value."""

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from check_db import load_all, suews_configuration_fragment  # noqa: E402
from citations import (  # noqa: E402
    UNREFERENCED,
    author_year,
    describe_locator,
    verified_locator,
)


def _refs(node):
    """Yield every ``ref`` block of a fragment."""
    if isinstance(node, dict):
        if "ref" in node:
            yield node["ref"]
        for key, value in node.items():
            if key != "ref":
                yield from _refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from _refs(value)


def _assessment(conclusion="supported", role="parameter_source", paths=None):
    evidence = {
        "id": "paper-table",
        "source": "paper",
        "role": role,
        "locators": [
            {"kind": "section", "label": "Section 2", "page": 4},
            {"kind": "table", "label": "Table 1", "page": 5},
        ],
    }
    if paths:
        evidence["parameter_paths"] = paths
    return {
        "findings": {
            "values": {"conclusion": conclusion, "evidence_ids": ["paper-table"]}
        },
        "evidence": [evidence],
    }


class AuthorYearTests(unittest.TestCase):
    def test_each_author_style_in_the_registry(self):
        cases = {
            "Ward, H. C.; Kotthaus, S.; Järvi, L.": "Ward et al.",
            "Asaeda, T.; Ca, V. T.": "Asaeda and Ca",
            "Högström, Ulf": "Hogstrom",
            "Yap, David Hamilton": "Yap",
            "Stewart, J.B": "Stewart",
            "Ao, X., C. S. B. Grimmond, D. Liu, and J. Tan": "Ao et al.",
            "Järvi, L., Grimmond, C. S. B., & Christen, A.": "Jarvi et al.",
            "Havu M., Kulmala L. and Järvi L": "Havu et al.",
            "Eppelbaum, Kutasov and Pilchin": "Eppelbaum et al.",
            "UMEP-dev": "UMEP-dev",
            "Shanghai Municipal Statistics Bureau": (
                "Shanghai Municipal Statistics Bureau"
            ),
            "Urban Meteorology Group, University of Reading": (
                "Urban Meteorology Group, University of Reading"
            ),
        }
        for author, expected in cases.items():
            with self.subTest(author=author):
                self.assertEqual(
                    author_year({"author": author, "year": 2020}), f"{expected} (2020)"
                )

    def test_a_data_archive_is_named_as_one(self):
        source = {"author": "Järvi, Leena", "year": 2019, "type": "dataRepository"}
        self.assertEqual(author_year(source), "Jarvi (2019) dataset")


class LocatorTests(unittest.TestCase):
    def test_a_table_is_cited_before_other_locators(self):
        locator = verified_locator(_assessment(), "paper", "parameters.alb")
        self.assertEqual(locator["label"], "Table 1")

    def test_only_verified_evidence_for_the_value_gives_a_locator(self):
        cases = {
            "values not settled": (_assessment("source_inaccessible"), "paper"),
            "source gave inputs only": (_assessment(role="input_data"), "paper"),
            "another source": (_assessment(), "other"),
            "another parameter": (_assessment(paths=["parameters.emis"]), "paper"),
            "similar parameter name": (_assessment(paths=["parameters.al"]), "paper"),
            "no sidecar": ({}, "paper"),
        }
        for name, (assessment, source) in cases.items():
            with self.subTest(case=name):
                self.assertIsNone(
                    verified_locator(assessment, source, "parameters.alb")
                )

    def test_evidence_scoped_to_a_container_covers_its_leaves(self):
        assessment = _assessment(paths=["parameters.lai"])
        self.assertIsNotNone(
            verified_locator(assessment, "paper", "parameters.lai.lai_min")
        )

    def test_page_prefixes(self):
        cases = (
            (29, "journalArticle", "(p. 29)"),
            ("210-211", "journalArticle", "(pp. 210-211)"),
            ("418–423", "journalArticle", "(pp. 418-423)"),
            ("28, 29", "journalArticle", "(pp. 28, 29)"),
            ("3-45", "Guideline", "(p. 3-45)"),
        )
        for page, kind, expected in cases:
            with self.subTest(page=page):
                text = describe_locator({"label": "T", "page": page}, {"type": kind})
                self.assertEqual(text, f"T {expected}")
        self.assertEqual(describe_locator({"label": "Row 3"}, {}), "Row 3")


class ExportedReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records, cls.sources, _ = load_all()

    def fragment(self, key):
        return suews_configuration_fragment(self.records[key], self.sources)

    def test_a_record_with_two_sources_cites_each_where_it_applies(self):
        key = "records/conductance/generic--ward2016"
        fragment = self.fragment(key)
        self.assertEqual(
            fragment["g_max"]["ref"],
            {
                "ID": key,
                "DOI": "10.1016/j.uclim.2016.05.001",
                "desc": "Ward et al. (2016), Appendix A, Table A1 (p. 29)",
            },
        )
        self.assertEqual(
            fragment["s1"]["ref"],
            {
                "ID": key,
                "desc": (
                    "UMEP-dev (2016) dataset, SUEWS_Conductance, row 5, code 200, "
                    "cells A5:N5"
                ),
            },
        )

    def test_an_unreferenced_record_says_so(self):
        key = "records/surfaces/paved/se-england--ward2016--water-state"
        for ref in _refs(self.fragment(key)):
            self.assertEqual(ref, {"ID": key, "desc": UNREFERENCED})

    def test_every_record_exports_a_usable_reference(self):
        for key, rec in self.records.items():
            for ref in _refs(suews_configuration_fragment(rec, self.sources)):
                with self.subTest(record=key):
                    self.assertEqual(ref["ID"], key)
                    self.assertTrue(ref["desc"] and ref["desc"].isascii())
                    self.assertTrue(ref.get("DOI", "present"))


if __name__ == "__main__":
    unittest.main()
