from copy import deepcopy
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_site import (  # noqa: E402
    build_graph,
    build_index_page,
    build_provenance_index,
    build_search_index,
    load_site_policy,
    load_site_provenance,
    provenance_state,
    record_page,
    review_guide_page,
    signoff_issue_url,
    source_page,
)
from check_db import load_all  # noqa: E402
from provenance import canonical_revision, evidence_revision  # noqa: E402
from verifier_policy import load_verifier_policy  # noqa: E402


MIXED = (
    "records/ohm/generic--unreferenced--all-vegetation--"
    "mixed-forest-20-mccaughey-1985"
)
KYOTO = "records/ohm/tokyo--unreferenced--buildings"
RELATED = "records/ohm/generic--ward2016--buildings"
CURATION = "records/surfaces/paved/london--ward2016--emissivity"
BSOIL_SNOW_LIM = "records/surfaces/bsoil/helsinki--jarvi2014--snow-lim"
COMPOSITE = "archetypes/surfaces/evetr/beijing-china--mixed-evergreen-trees"
REGION = "archetypes/regions/central-africa"
UNIQUE_REGION = "archetypes/regions/eastern-europe"


class SiteProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records, cls.sources, cls.places = load_all()
        cls.sidecars = load_site_provenance()
        cls.policy = load_site_policy()
        cls.used_by, cls.cluster = build_graph(cls.records)

    def render(self, key, sidecars=None):
        return record_page(
            key,
            self.records[key],
            self.records,
            self.sources,
            self.used_by,
            self.cluster,
            sidecars=sidecars or self.sidecars,
            policy=self.policy,
        )

    def test_site_policy_revision_matches_authenticated_checker(self):
        self.assertEqual(
            self.policy["revision"], load_verifier_policy()["revision"]
        )

    def test_construction_pages_explain_designations_and_export_limits(self):
        for path, rec in self.records.items():
            if rec.get("target") != "construction":
                continue
            with self.subTest(path=path):
                rendered = self.render(path)
                for side in ("roof", "wall"):
                    self.assertIn(
                        f"1-based position of the designated {side} insulation",
                        rendered,
                    )
                self.assertIn("exterior to interior (1–5)", rendered)
                self.assertIn("Value 6 means no insulation layer is designated", rendered)
                self.assertIn("not zero-based thermal-layer indices", rendered)
                self.assertIn("#construction-insulation-layer-selectors", rendered)
                self.assertIn("<h3>Construction record export</h3>", rendered)
                self.assertNotIn("<h3>Model-ready fragment</h3>", rendered)
                self.assertNotIn("Paste under <code>construction</code>", rendered)
        surface = self.render("records/surfaces/bldgs/london--ward2016--albedo")
        self.assertIn("<h3>Model-ready fragment</h3>", surface)
        self.assertNotIn("<h3>Construction record export</h3>", surface)

    def test_awaiting_and_curation_pages_render_lineage(self):
        mixed = self.render(MIXED)
        self.assertIn("Awaiting sign-off", mixed)
        self.assertIn("Sign off evidence on GitHub", mixed)
        self.assertNotIn("<span class=\"pk\">Evidence</span>", mixed)
        self.assertNotIn("<span class=\"pk\">Method</span>", mixed)
        self.assertNotIn("<code class=\"revision\"", mixed)
        self.assertIn("Parameter source", mixed)
        self.assertIn("Input observations", mixed)
        self.assertIn("template=provenance-signoff.yml", mixed)

        kyoto = self.render(KYOTO)
        self.assertIn("Awaiting sign-off", kyoto)
        self.assertNotIn("Possible duplicate", kyoto)
        self.assertIn("class=\"signoff\"", kyoto)

        related = self.render(RELATED)
        self.assertIn("Awaiting sign-off", related)
        self.assertIn("Related record", related)
        self.assertNotIn("Possible duplicate", related)
        self.assertIn("class=\"signoff\"", related)

        curation = self.render(CURATION)
        self.assertIn("Curation required", curation)
        self.assertNotIn("Possible duplicate", curation)
        self.assertNotIn("class=\"signoff\"", curation)

    def test_bsoil_snow_limit_jarvi2017_transition(self):
        rec = self.records[BSOIL_SNOW_LIM]
        self.assertEqual(rec["source"], "jarvi2017")
        self.assertEqual(rec["place"], "generic")
        self.assertEqual(rec["representativeness"], "generic")
        self.assertEqual(rec["applicable_scale"], "land_cover")
        self.assertEqual(rec["method"], "literature")
        self.assertEqual(rec["parameters"]["snowpack_limit"], 190)

        sidecar = self.sidecars[BSOIL_SNOW_LIM]
        self.assertEqual(sidecar["assessment"]["status"], "agent_assessed")
        self.assertEqual(
            provenance_state(sidecar, self.policy, rec), "awaiting_signoff"
        )
        parameter_sources = [
            item["source"]
            for item in sidecar["assessment"]["evidence"]
            if item.get("role") == "parameter_source"
        ]
        self.assertEqual(parameter_sources, ["jarvi2017"])

        page = self.render(BSOIL_SNOW_LIM)
        self.assertIn("Awaiting sign-off", page)
        self.assertNotIn("Curation required", page)
        self.assertIn("source/jarvi2017.html", page)
        self.assertIn("Supplementary Table S4", page)
        self.assertIn("Sign off evidence on GitHub", page)
        self.assertIn("class=\"signoff\"", page)

    def test_field_scoped_evidence_is_visible(self):
        sidecar = deepcopy(self.sidecars[MIXED])
        sidecar["assessment"]["evidence"][0]["parameter_paths"] = [
            "parameters.a1",
            "parameters.a2",
        ]
        candidate = dict(self.sidecars)
        candidate[MIXED] = sidecar
        page = self.render(MIXED, candidate)
        self.assertIn("Applies to:", page)
        self.assertIn("<code>parameters.a1</code>", page)
        self.assertIn("<code>parameters.a2</code>", page)

    def test_canonical_parameter_provenance_is_visible(self):
        key = "records/surfaces/paved/se-england--ward2016--albedo"
        record = deepcopy(self.records[key])
        record["parameter_provenance"] = {
            "parameters.alb": {
                "source": "yoshida1991",
                "method": "literature",
                "source_bounds": {
                    "minimum": 0.1,
                    "maximum": 0.2,
                    "active_role": "minimum",
                },
            }
        }
        records = dict(self.records)
        records[key] = record
        page = record_page(
            key,
            record,
            records,
            self.sources,
            self.used_by,
            self.cluster,
            sidecars=self.sidecars,
            policy=self.policy,
        )
        self.assertIn("Labelled fields override the record-level", page)
        self.assertIn('<span class="val">0.1</span>', page)
        self.assertNotIn('<span class="val">None</span>', page)
        self.assertIn("source/yoshida1991.html", page)
        self.assertIn("Yoshida 1991", page)
        self.assertIn("source bounds 0.1–0.2 · active minimum", page)
        self.assertIn(f"ID: {key}", page)
        self.assertIn("Yoshida et al. (1991)", page)
        index = build_search_index(
            records, self.sources, self.places, self.sidecars, self.policy
        )
        item = next(entry for entry in index if entry["path"] == key)
        self.assertEqual(record["source"], item["source"])
        self.assertIn("yoshida1991", item["sources"])
        self.assertIn(record["source"], item["sources"])

        source = source_page(
            "yoshida1991",
            self.sources["yoshida1991"],
            [key],
            records,
        )
        self.assertIn("Records citing this source", source)
        self.assertIn(record["name"], source)

    def test_hour_level_parameter_provenance_is_visible_on_collapsed_row(self):
        key = "records/profiles/energy-use/shanghai--ao2018--ao-et-al"
        record = deepcopy(self.records[key])
        record["parameter_provenance"] = {
            "parameters.public_holiday.1": {
                "source": "yoshida1991",
                "method": "literature",
            }
        }
        records = dict(self.records)
        records[key] = record
        page = record_page(
            key,
            record,
            records,
            self.sources,
            self.used_by,
            self.cluster,
            sidecars=self.sidecars,
            policy=self.policy,
        )
        self.assertIn("source/yoshida1991.html", page)
        self.assertIn("Applies to parameters.public_holiday.1", page)
        self.assertIn(f"ID: {key}", page)
        self.assertIn("Yoshida et al. (1991)", page)

    def test_remaining_review_states_are_explicit(self):
        self.assertEqual(provenance_state(None, self.policy), "unaudited")
        candidate = deepcopy(self.sidecars[MIXED])
        candidate["assessment"]["status"] = "unresolved"
        self.assertEqual(provenance_state(candidate, self.policy), "unresolved")

        for method in ("measured", "calculated"):
            with self.subTest(method=method):
                record = deepcopy(self.records[MIXED])
                record["method"] = method
                candidate = deepcopy(self.sidecars[MIXED])
                candidate["assessment"]["method"] = method
                if method == "calculated":
                    record["source"] = "unreferenced"
                    candidate["assessment"]["evidence"] = [
                        item
                        for item in candidate["assessment"]["evidence"]
                        if item.get("role") != "parameter_source"
                    ]
                    candidate["assessment"]["findings"]["source"] = {
                        "conclusion": "not_applicable"
                    }
                candidate["record_revision"] = canonical_revision(record)
                candidate["assessment"]["evidence_revision"] = (
                    evidence_revision(candidate)
                )
                self.assertEqual(
                    provenance_state(candidate, self.policy, record),
                    "awaiting_signoff",
                )

        record = deepcopy(self.records[MIXED])
        record["urban_setting"] = "city_centre"
        candidate = deepcopy(self.sidecars[MIXED])
        candidate["record_revision"] = canonical_revision(record)
        candidate["assessment"]["findings"]["urban_setting"] = {
            "conclusion": "not_applicable"
        }
        candidate["assessment"]["evidence_revision"] = evidence_revision(
            candidate
        )
        self.assertEqual(
            provenance_state(candidate, self.policy, record), "agent_assessed"
        )
        candidate["assessment"]["findings"]["urban_setting"] = {
            "conclusion": "supported"
        }
        candidate["assessment"]["evidence_revision"] = evidence_revision(
            candidate
        )
        self.assertEqual(
            provenance_state(candidate, self.policy, record), "awaiting_signoff"
        )

    def test_clean_composition_without_own_values_awaits_signoff(self):
        sidecar = next(
            candidate
            for candidate in self.sidecars.values()
            if candidate.get("review_type") == "composition"
            and candidate.get("assessment", {}).get("status") == "agent_assessed"
            and all(
                finding.get("conclusion") in {"supported", "not_applicable"}
                for finding in candidate["assessment"]["findings"].values()
            )
        )
        self.assertEqual(
            sidecar["assessment"]["findings"]["values"]["conclusion"],
            "not_applicable",
        )
        self.assertEqual(
            sidecar["assessment"]["findings"]["method"]["conclusion"],
            "supported",
        )
        self.assertEqual(
            provenance_state(
                sidecar, self.policy, self.records[sidecar["provenance_record"]]
            ),
            "awaiting_signoff",
        )

        evidence = deepcopy(self.sidecars[MIXED])
        evidence["assessment"]["findings"]["values"] = {
            "conclusion": "not_applicable"
        }
        evidence["assessment"]["evidence_revision"] = evidence_revision(
            evidence
        )
        self.assertEqual(
            provenance_state(evidence, self.policy, self.records[MIXED]),
            "agent_assessed",
        )

    def test_unaudited_entry_links_to_gated_review_procedure(self):
        # The repository now has complete assessment coverage, so construct an
        # unaudited rendering explicitly instead of depending on a missing
        # production sidecar.
        key = MIXED
        sidecars = dict(self.sidecars)
        sidecars.pop(key)
        page = self.render(key, sidecars=sidecars)
        self.assertIn("Review procedure", page)
        self.assertIn("review.html?entry=", page)
        self.assertIn("Only a GitHub account in the verifier registry", page)

        guide = review_guide_page(self.policy)
        self.assertIn("Registered verifier required", guide)
        self.assertIn("rejected by CI", guide)
        self.assertIn("not incorporated into", guide)
        self.assertIn("template=verifier-request.yml", guide)
        for verifier in self.policy["verifiers"].values():
            self.assertIn(f"@{verifier['github_handle']}", guide)

    def test_verified_and_stale_decisions_show_linked_handle(self):
        sidecar = deepcopy(self.sidecars[MIXED])
        evidence = sidecar["assessment"]["evidence_revision"]
        decision = {
            "verifier": "sunt05",
            "verifier_id": 1802656,
            "decision": "verified",
            "signed_at": "2026-08-21T17:00:00Z",
            "event": {
                "kind": "issue",
                "id": 301,
                "url": "https://github.com/UMEP-dev/SUEWS-database/issues/301",
            },
            "evidence_revision": evidence,
            "verifier_policy_revision": self.policy["revision"],
            "scope": "record",
        }
        sidecar["verification"]["attestations"] = [decision]
        candidate = dict(self.sidecars)
        candidate[MIXED] = sidecar
        self.assertEqual(
            provenance_state(sidecar, self.policy, self.records[MIXED]),
            "verified",
        )
        page = self.render(MIXED, candidate)
        self.assertIn("Verified", page)
        self.assertIn("href=\"https://github.com/sunt05\">@sunt05", page)
        self.assertNotIn("class=\"signoff\"", page)
        self.assertIn("class=\"reviewinfo\"", page)
        self.assertNotIn("class=\"reviewguide\"", page)

        decision["evidence_revision"] = "sha256:" + "9" * 64
        self.assertEqual(
            provenance_state(sidecar, self.policy, self.records[MIXED]),
            "awaiting_signoff",
        )
        stale_page = self.render(MIXED, candidate)
        self.assertIn("stale", stale_page)
        self.assertIn("@sunt05", stale_page)

    def test_generated_index_keeps_audit_and_signoff_issue_numbers(self):
        sidecar = deepcopy(self.sidecars[MIXED])
        evidence = sidecar["assessment"]["evidence_revision"]
        sidecar["verification"]["attestations"] = [
            {
                "verifier": "sunt05",
                "verifier_id": 1802656,
                "decision": "verified",
                "signed_at": "2026-08-21T17:00:00Z",
                "event": {
                    "kind": "issue",
                    "id": 301,
                    "url": (
                        "https://github.com/UMEP-dev/"
                        "SUEWS-database/issues/301"
                    ),
                },
                "evidence_revision": evidence,
                "verifier_policy_revision": self.policy["revision"],
                "scope": "record",
            }
        ]
        index = build_provenance_index(
            {MIXED: sidecar}, self.policy, self.records
        )[MIXED]
        self.assertEqual(
            [item["issue"] for item in index["audit_issues"]], [11, 13, 46]
        )
        self.assertEqual(index["signoff_issues"][0]["issue"], 301)
        self.assertEqual(index["signoff_issues"][0]["verifier"], "sunt05")

    def test_facets_and_source_roles_use_sidecars(self):
        index = build_search_index(
            self.records, self.sources, self.places, self.sidecars, self.policy
        )
        mixed = next(item for item in index if item["path"] == MIXED)
        self.assertEqual(mixed["verification"], "awaiting_signoff")
        self.assertEqual(mixed["method"], "fitted")
        self.assertIn("parameter_source", mixed["role"])

        source = source_page(
            "yoshida1991",
            self.sources["yoshida1991"],
            [],
            self.records,
            {"input_data": {KYOTO}},
        )
        self.assertIn("Input observations", source)
        self.assertIn("Canyon (E-W), Japan [10]", source)

    def test_non_doi_source_url_renders_directly(self):
        source = source_page(
            "cibse2015",
            self.sources["cibse2015"],
            [],
            self.records,
        )
        expected = (
            "https://www.cibse.org/knowledge-research/knowledge-portal/"
            "guide-a-environmental-design-2015"
        )
        self.assertIn(f'href="{expected}">source page</a>', source)
        self.assertNotIn("https://doi.org/https://", source)

    def test_urban_setting_renders_and_filters(self):
        records = deepcopy(self.records)
        records[MIXED]["urban_setting"] = "city_centre"
        page = record_page(
            MIXED,
            records[MIXED],
            records,
            self.sources,
            self.used_by,
            self.cluster,
            sidecars={},
            policy=self.policy,
        )
        self.assertIn("Urban setting", page)
        self.assertIn("City centre", page)
        self.assertIn("#setting=city_centre", page)

        index = build_search_index(
            records, self.sources, self.places, self.sidecars, self.policy
        )
        mixed = next(item for item in index if item["path"] == MIXED)
        self.assertEqual(mixed["setting"], "city_centre")
        self.assertIn("city_centre", mixed["text"])

        browser = build_index_page(records, self.sources, self.places, {})
        self.assertIn('id="facet-setting"', browser)
        self.assertIn("Urban setting", browser)
        self.assertIn("Central business district", browser)

    def test_applicable_scale_renders_and_filters(self):
        records = deepcopy(self.records)
        records[MIXED]["applicable_scale"] = "facet"
        page = record_page(
            MIXED,
            records[MIXED],
            records,
            self.sources,
            self.used_by,
            self.cluster,
            sidecars={},
            policy=self.policy,
        )
        self.assertIn("Applicable scale", page)
        self.assertIn("Facet, component or building", page)
        self.assertIn("#scale=facet", page)

        index = build_search_index(
            records, self.sources, self.places, self.sidecars, self.policy
        )
        mixed = next(item for item in index if item["path"] == MIXED)
        self.assertEqual(mixed["scale"], "facet")
        self.assertIn("facet", mixed["text"])

        browser = build_index_page(records, self.sources, self.places, {})
        self.assertIn('id="facet-scale"', browser)
        self.assertIn("Applicable scale", browser)
        self.assertIn("Material or specimen", browser)

    def test_signoff_issue_url_binds_current_revisions(self):
        url = signoff_issue_url(MIXED, self.sidecars[MIXED], self.policy)
        self.assertIn("record=records%2Fohm%2Fgeneric--", url)
        self.assertIn("evidence_revision=sha256%3A", url)
        self.assertIn("policy_revision=sha256%3A", url)
        self.assertIn("review_type=Evidence", url)

    def test_composite_has_distinct_composition_review_layer(self):
        page = self.render(COMPOSITE)
        self.assertIn("<span class=\"chip\">composite</span>", page)
        self.assertIn("<h3>Composition</h3>", page)
        self.assertIn("a separate composition review assesses why", page)
        self.assertIn("Awaiting sign-off", page)
        self.assertIn("Composition review", page)
        self.assertIn("Composite metadata", page)

        sidecar = deepcopy(self.sidecars[MIXED])
        sidecar["provenance_record"] = COMPOSITE
        sidecar["review_type"] = "composition"
        sidecar["record_revision"] = canonical_revision(self.records[COMPOSITE])
        sidecar["assessment"]["method"] = "assembled"
        sidecar["assessment"]["findings"]["place"] = {
            "conclusion": "supported",
            "note": "Beijing scope.",
        }
        sidecar["assessment"]["findings"]["representativeness"] = {
            "conclusion": "supported",
            "note": "City scope.",
        }
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        candidate = dict(self.sidecars)
        candidate[COMPOSITE] = sidecar
        reviewed = self.render(COMPOSITE, candidate)
        self.assertIn("Composition provenance", reviewed)
        self.assertIn("Own parameter values", reviewed)
        self.assertIn("Slot and season mapping", reviewed)
        self.assertIn("Sign off composition on GitHub", reviewed)
        self.assertIn("review_type=Composition", reviewed)

    def test_region_pages_explain_fallback_and_shared_assembly(self):
        page = self.render(REGION)
        self.assertIn("Legacy regional fallback", page)
        self.assertIn("legacy fallback</span>", page)
        self.assertIn("identifies where the fallback is offered", page)
        self.assertIn("does not claim that the selected components provide", page)
        self.assertIn("shared by 12 regional routes", page)
        self.assertIn("archetypes/regions/northern-africa.html", page)

        unique = self.render(UNIQUE_REGION)
        self.assertIn("Legacy regional fallback", unique)
        self.assertNotIn("This exact assembly is shared", unique)


if __name__ == "__main__":
    unittest.main()
