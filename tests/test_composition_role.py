from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.parse import parse_qs, urlparse
import zipfile

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_site import (  # noqa: E402
    LEGACY_FALLBACK_VERIFIED_LABEL,
    LEGACY_FALLBACK_VERIFIED_NOTE,
    build_graph,
    build_index_page,
    build_provenance_index,
    build_search_index,
    load_site_policy,
    load_site_provenance,
    provenance_state,
    record_page,
    signoff_issue_url,
)
from check_db import load_all  # noqa: E402
from provenance import (  # noqa: E402
    REVIEWED_ASSESSMENT_FIELDS,
    canonical_revision,
    check_provenance,
    evidence_revision,
    signoff_eligible,
)
from provenance_runner import _candidate_from_response  # noqa: E402
from release_bundle import build_bundle, verify_bundle  # noqa: E402


COMPONENT_KEY = "records/ohm/component"
REGION_KEY = "archetypes/regions/example-region"
COUNTRY_KEY = "archetypes/countries/example-country"
SURFACE_KEY = "archetypes/surfaces/evetr/example-surface"
UNGEO_KEY = "archetypes/surfaces/bldgs/ungeographic"
EVIDENCE_KEY = "records/ohm/example-evidence"

EMPTY_ADAPTERS = (
    "records/profiles/snow-removal/generic--ward2016--when-not-used",
    "records/profiles/water-use-manual/generic--ward2016--when-not-used",
    "records/surfaces/evetr/generic--unreferenced--porosity",
    "records/surfaces/grass/generic--unreferenced--porosity",
)


def _component():
    return {
        "record": COMPONENT_KEY,
        "schema_version": "2026.5",
        "target": "ohm_coefficients",
        "name": "Component OHM",
        "source": "unreferenced",
        "method": "assumed",
        "parameters": {"a1": 0.1, "a2": 0.2, "a3": -1.0},
    }


def _composition_sidecar(
    key,
    record,
    *,
    version="1.1",
    role="legacy_fallback",
    place_conclusion="not_applicable",
    rep_conclusion="not_applicable",
    values_conclusion="not_applicable",
    place_key=None,
    places=None,
    component=None,
):
    comp = component or _component()
    support = {"conclusion": "supported", "evidence_ids": ["comp"]}
    dep_places = {}
    if place_key and places:
        dep_places[place_key] = canonical_revision(places[place_key])
    assessment = {
        "status": "agent_assessed",
        "assessed_at": "2026-12-17T00:00:00Z",
        "assessor": {"kind": "agent", "name": "test-agent", "version": "1.0"},
        "method": "assembled",
        "evidence_revision": "sha256:" + "0" * 64,
        "findings": {
            "name": deepcopy(support),
            "target": deepcopy(support),
            "values": (
                {"conclusion": values_conclusion}
                if values_conclusion == "not_applicable"
                else {"conclusion": values_conclusion, "evidence_ids": ["comp"]}
            ),
            "source": {"conclusion": "not_applicable"},
            "place": (
                {"conclusion": place_conclusion}
                if place_conclusion == "not_applicable"
                else {"conclusion": place_conclusion, "evidence_ids": ["comp"]}
            ),
            "representativeness": (
                {"conclusion": rep_conclusion}
                if rep_conclusion == "not_applicable"
                else {"conclusion": rep_conclusion, "evidence_ids": ["comp"]}
            ),
            "method": deepcopy(support),
            "identity": deepcopy(support),
        },
        "evidence": [
            {
                "id": "comp",
                "record": COMPONENT_KEY,
                "role": "component",
                "note": "Selected component.",
            }
        ],
    }
    if role is not None:
        assessment["composition_role"] = role
    sidecar = {
        "provenance_record": key,
        "review_type": "composition",
        "provenance_format_version": version,
        "record_revision": canonical_revision(record),
        "dependency_revisions": {
            "sources": {},
            "places": dep_places,
            "records": {COMPONENT_KEY: canonical_revision(comp)},
        },
        "assessment": assessment,
        "verification": {"attestations": []},
    }
    sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
    return sidecar


def _verified_attestation(sidecar, policy):
    return {
        "verifier": "sunt05",
        "verifier_id": 1802656,
        "decision": "verified",
        "signed_at": "2026-12-17T01:00:00Z",
        "event": {
            "kind": "issue",
            "id": 9999,
            "url": "https://github.com/UMEP-dev/SUEWS-database/issues/9999",
        },
        "evidence_revision": sidecar["assessment"]["evidence_revision"],
        "verifier_policy_revision": policy["revision"],
        "scope": "record",
    }


class CompositionRoleSchemaAndCheckerTests(unittest.TestCase):
    def setUp(self):
        self.comp = _component()
        self.places = {"example": {"name": "Example", "country": "example"}}
        self.region = {
            "archetype": REGION_KEY,
            "schema_version": "2026.5",
            "target": "site",
            "name": "Example Region",
            "region": "Example Region",
            "uses": {"ohm": {"summer_wet": COMPONENT_KEY}},
        }
        self.country = {
            "archetype": COUNTRY_KEY,
            "schema_version": "2026.5",
            "target": "site",
            "name": "Example Country",
            "country": "Example Country",
            "region_ref": REGION_KEY,
            "uses": {"ohm": {"summer_wet": COMPONENT_KEY}},
        }
        self.surface = {
            "archetype": SURFACE_KEY,
            "schema_version": "2026.5",
            "target": "land_cover.evetr",
            "name": "Example Surface",
            "place": "example",
            "representativeness": "region",
            "uses": {"ohm": {"summer_wet": COMPONENT_KEY}},
        }
        self.ungeo = {
            "archetype": UNGEO_KEY,
            "schema_version": "2026.5",
            "target": "land_cover.bldgs",
            "name": "Ungeographic",
            "uses": {"ohm": {"summer_wet": COMPONENT_KEY}},
        }
        self.records = {
            COMPONENT_KEY: self.comp,
            REGION_KEY: self.region,
            COUNTRY_KEY: self.country,
            SURFACE_KEY: self.surface,
            UNGEO_KEY: self.ungeo,
        }

    def test_schema_accepts_1_0_without_role_and_1_1_with_role(self):
        self.assertIn("composition_role", REVIEWED_ASSESSMENT_FIELDS)

        v10 = _composition_sidecar(
            UNGEO_KEY, self.ungeo, version="1.0", role=None
        )
        self.assertEqual(
            check_provenance(self.records, {}, self.places, {UNGEO_KEY: v10}),
            [],
        )

        for role in ("legacy_fallback", "geographic_composition"):
            with self.subTest(role=role):
                v11 = _composition_sidecar(
                    UNGEO_KEY, self.ungeo, version="1.1", role=role
                )
                self.assertEqual(
                    check_provenance(
                        self.records, {}, self.places, {UNGEO_KEY: v11}
                    ),
                    [],
                )

    def test_schema_rejects_mismatched_version_or_evidence_role(self):
        v10_with_role = _composition_sidecar(
            UNGEO_KEY, self.ungeo, version="1.0", role="legacy_fallback"
        )
        self.assertTrue(
            check_provenance(
                self.records, {}, self.places, {UNGEO_KEY: v10_with_role}
            )
        )

        v11_no_role = _composition_sidecar(
            UNGEO_KEY, self.ungeo, version="1.1", role=None
        )
        self.assertTrue(
            check_provenance(
                self.records, {}, self.places, {UNGEO_KEY: v11_no_role}
            )
        )

        v11_bad_role = _composition_sidecar(
            UNGEO_KEY, self.ungeo, version="1.1", role="stand_in"
        )
        self.assertTrue(
            check_provenance(
                self.records, {}, self.places, {UNGEO_KEY: v11_bad_role}
            )
        )

        for version, role in (
            ("1.1", None),
            ("1.1", "legacy_fallback"),
            ("1.0", "legacy_fallback"),
        ):
            with self.subTest(version=version, role=role):
                ev = {
                    "provenance_record": COMPONENT_KEY,
                    "review_type": "evidence",
                    "provenance_format_version": version,
                    "record_revision": canonical_revision(self.comp),
                    "dependency_revisions": {
                        "sources": {},
                        "places": {},
                        "records": {},
                    },
                    "assessment": {
                        "status": "agent_assessed",
                        "assessed_at": "2026-12-17T00:00:00Z",
                        "assessor": {
                            "kind": "agent",
                            "name": "test-agent",
                            "version": "1.0",
                        },
                        "method": "assumed",
                        "evidence_revision": "sha256:" + "0" * 64,
                        "findings": {
                            scope: {"conclusion": "supported", "note": "ok"}
                            for scope in (
                                "name",
                                "target",
                                "values",
                                "source",
                                "place",
                                "representativeness",
                                "method",
                                "identity",
                            )
                        },
                        "evidence": [],
                        "scientific_note": "Assumed.",
                    },
                    "verification": {"attestations": []},
                }
                if role is not None:
                    ev["assessment"]["composition_role"] = role
                ev["assessment"]["evidence_revision"] = evidence_revision(ev)
                self.assertTrue(
                    check_provenance(
                        self.records, {}, self.places, {COMPONENT_KEY: ev}
                    )
                )

    def test_role_change_invalidates_evidence_revision(self):
        fallback = _composition_sidecar(
            REGION_KEY, self.region, version="1.1", role="legacy_fallback"
        )
        geo = _composition_sidecar(
            REGION_KEY,
            self.region,
            version="1.1",
            role="geographic_composition",
            place_conclusion="supported",
            rep_conclusion="supported",
        )
        geo_same_findings = deepcopy(fallback)
        geo_same_findings["assessment"]["composition_role"] = (
            "geographic_composition"
        )
        self.assertNotEqual(
            fallback["assessment"]["evidence_revision"],
            evidence_revision(geo_same_findings),
        )
        self.assertNotEqual(
            fallback["assessment"]["evidence_revision"],
            geo["assessment"]["evidence_revision"],
        )

    def test_geographic_not_applicable_guards(self):
        # legacy_fallback permits place & representativeness not_applicable.
        fb = _composition_sidecar(
            REGION_KEY, self.region, version="1.1", role="legacy_fallback"
        )
        self.assertEqual(
            check_provenance(self.records, {}, self.places, {REGION_KEY: fb}),
            [],
        )
        self.assertTrue(signoff_eligible(fb, self.region))

        # geographic_composition and 1.0 forbid not_applicable on declared or
        # implicit geographic claims (region, country, surface).
        cases = [
            (REGION_KEY, self.region, None),
            (COUNTRY_KEY, self.country, None),
            (SURFACE_KEY, self.surface, "example"),
        ]
        for key, rec, place_key in cases:
            for version, role in (
                ("1.1", "geographic_composition"),
                ("1.0", None),
            ):
                for bad_scope in ("place", "representativeness"):
                    with self.subTest(
                        key=key, version=version, role=role, scope=bad_scope
                    ):
                        sc = _composition_sidecar(
                            key,
                            rec,
                            version=version,
                            role=role,
                            place_conclusion=(
                                "not_applicable"
                                if bad_scope == "place"
                                else "supported"
                            ),
                            rep_conclusion=(
                                "not_applicable"
                                if bad_scope == "representativeness"
                                else "supported"
                            ),
                            place_key=place_key,
                            places=self.places,
                        )
                        errors = check_provenance(
                            self.records, {}, self.places, {key: sc}
                        )
                        self.assertTrue(
                            any(
                                f"{bad_scope} cannot be not_applicable" in err
                                for err in errors
                            ),
                            errors,
                        )
                        self.assertFalse(signoff_eligible(sc, rec))

    def test_active_parameters_forbid_values_not_applicable_on_composition(self):
        region_with_params = deepcopy(self.region)
        region_with_params["parameters"] = {
            "anthropogenic_emissions": {"heat": {"baset_heating": 7.0}}
        }
        records = dict(self.records)
        records[REGION_KEY] = region_with_params

        sc_na = _composition_sidecar(
            REGION_KEY,
            region_with_params,
            version="1.1",
            role="legacy_fallback",
            values_conclusion="not_applicable",
        )
        errors = check_provenance(records, {}, self.places, {REGION_KEY: sc_na})
        self.assertTrue(
            any("values cannot be not_applicable" in err for err in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(sc_na, region_with_params))

        sc_ok = _composition_sidecar(
            REGION_KEY,
            region_with_params,
            version="1.1",
            role="legacy_fallback",
            values_conclusion="supported",
        )
        self.assertEqual(
            check_provenance(records, {}, self.places, {REGION_KEY: sc_ok}), []
        )
        self.assertTrue(signoff_eligible(sc_ok, region_with_params))

    def test_evidence_declared_geographic_fields_forbid_not_applicable(self):
        rec = deepcopy(self.comp)
        rec["record"] = EVIDENCE_KEY
        rec["place"] = "example"
        rec["representativeness"] = "site"
        records = {EVIDENCE_KEY: rec}
        for bad_scope in ("place", "representativeness"):
            with self.subTest(scope=bad_scope):
                findings = {
                    scope: {"conclusion": "supported", "note": "ok"}
                    for scope in (
                        "name",
                        "target",
                        "values",
                        "source",
                        "place",
                        "representativeness",
                        "method",
                        "identity",
                    )
                }
                findings[bad_scope] = {"conclusion": "not_applicable"}
                ev = {
                    "provenance_record": EVIDENCE_KEY,
                    "review_type": "evidence",
                    "provenance_format_version": "1.0",
                    "record_revision": canonical_revision(rec),
                    "dependency_revisions": {
                        "sources": {},
                        "places": {
                            "example": canonical_revision(
                                self.places["example"]
                            )
                        },
                        "records": {},
                    },
                    "assessment": {
                        "status": "agent_assessed",
                        "assessed_at": "2026-12-17T00:00:00Z",
                        "assessor": {
                            "kind": "agent",
                            "name": "test-agent",
                            "version": "1.0",
                        },
                        "method": "assumed",
                        "evidence_revision": "sha256:" + "0" * 64,
                        "findings": findings,
                        "evidence": [],
                        "scientific_note": "Assumed.",
                    },
                    "verification": {"attestations": []},
                }
                ev["assessment"]["evidence_revision"] = evidence_revision(ev)
                errors = check_provenance(
                    records, {}, self.places, {EVIDENCE_KEY: ev}
                )
                self.assertTrue(
                    any(
                        f"declared {bad_scope} cannot be not_applicable" in err
                        for err in errors
                    ),
                    errors,
                )
                self.assertFalse(signoff_eligible(ev, rec))

    def test_evidence_parameter_provenance_geo_override_forbids_not_applicable(self):
        rec = deepcopy(self.comp)
        rec["record"] = EVIDENCE_KEY
        rec["parameter_provenance"] = {
            "parameters.a1": {"place": "example", "representativeness": "site"}
        }
        records = {EVIDENCE_KEY: rec}
        for bad_scope in ("place", "representativeness"):
            with self.subTest(scope=bad_scope):
                findings = {
                    scope: {"conclusion": "supported", "note": "ok"}
                    for scope in (
                        "name",
                        "target",
                        "values",
                        "source",
                        "place",
                        "representativeness",
                        "method",
                        "identity",
                    )
                }
                findings[bad_scope] = {"conclusion": "not_applicable"}
                ev = {
                    "provenance_record": EVIDENCE_KEY,
                    "review_type": "evidence",
                    "provenance_format_version": "1.0",
                    "record_revision": canonical_revision(rec),
                    "dependency_revisions": {
                        "sources": {},
                        "places": {
                            "example": canonical_revision(
                                self.places["example"]
                            )
                        },
                        "records": {},
                    },
                    "assessment": {
                        "status": "agent_assessed",
                        "assessed_at": "2026-12-17T00:00:00Z",
                        "assessor": {
                            "kind": "agent",
                            "name": "test-agent",
                            "version": "1.0",
                        },
                        "method": "assumed",
                        "evidence_revision": "sha256:" + "0" * 64,
                        "findings": findings,
                        "evidence": [],
                        "scientific_note": "Assumed.",
                    },
                    "verification": {"attestations": []},
                }
                ev["assessment"]["evidence_revision"] = evidence_revision(ev)
                errors = check_provenance(
                    records, {}, self.places, {EVIDENCE_KEY: ev}
                )
                self.assertTrue(
                    any(
                        f"declared {bad_scope} cannot be not_applicable" in err
                        for err in errors
                    ),
                    errors,
                )
                self.assertFalse(signoff_eligible(ev, rec))

    def test_runner_selects_format_version_by_composition_role(self):
        base_assessment = _composition_sidecar(
            UNGEO_KEY, self.ungeo, version="1.0", role=None
        )["assessment"]
        base_assessment.pop("evidence_revision")

        resp_10 = {
            "provenance_record": UNGEO_KEY,
            "review_type": "composition",
            "assessment": deepcopy(base_assessment),
        }
        cand_10 = _candidate_from_response(
            resp_10, self.ungeo, self.records, {}, self.places
        )
        self.assertEqual(cand_10["provenance_format_version"], "1.0")
        self.assertNotIn("composition_role", cand_10["assessment"])
        self.assertEqual(
            check_provenance(
                self.records, {}, self.places, {UNGEO_KEY: cand_10}
            ),
            [],
        )

        role_assessment = deepcopy(base_assessment)
        role_assessment["composition_role"] = "legacy_fallback"
        resp_11 = {
            "provenance_record": REGION_KEY,
            "review_type": "composition",
            "assessment": role_assessment,
        }
        cand_11 = _candidate_from_response(
            resp_11, self.region, self.records, {}, self.places
        )
        self.assertEqual(cand_11["provenance_format_version"], "1.1")
        self.assertEqual(
            cand_11["assessment"]["composition_role"], "legacy_fallback"
        )
        self.assertEqual(
            check_provenance(
                self.records, {}, self.places, {REGION_KEY: cand_11}
            ),
            [],
        )


class CompositionRoleSiteAndBundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records, cls.sources, cls.places = load_all()
        cls.sidecars = load_site_provenance()
        cls.policy = load_site_policy()

    def test_empty_parameter_adapters_remain_awaiting_signoff_on_site(self):
        for key in EMPTY_ADAPTERS:
            with self.subTest(key=key):
                rec = self.records[key]
                sc = self.sidecars[key]
                self.assertEqual(rec.get("parameters"), {})
                self.assertTrue(signoff_eligible(sc, rec))
                self.assertEqual(
                    provenance_state(sc, self.policy, rec), "awaiting_signoff"
                )
                self.assertEqual(
                    provenance_state(sc, self.policy), "agent_assessed"
                )

    def test_verified_legacy_fallback_rendering_and_indexes(self):
        comp = _component()
        region = {
            "archetype": REGION_KEY,
            "schema_version": "2026.5",
            "target": "site",
            "name": "Example Region",
            "region": "Example Region",
            "uses": {"ohm": {"summer_wet": COMPONENT_KEY}},
        }
        records = {COMPONENT_KEY: comp, REGION_KEY: region}
        used_by, cluster = build_graph(records)
        sc = _composition_sidecar(
            REGION_KEY, region, version="1.1", role="legacy_fallback"
        )

        # Awaiting sign-off: prefilled sign-off URL carries fallback scope note.
        url = signoff_issue_url(REGION_KEY, sc, self.policy)
        qs = parse_qs(urlparse(url).query)
        self.assertEqual(qs["review_type"], ["Composition"])
        self.assertEqual(qs["decision"], ["Verified"])
        self.assertIn(LEGACY_FALLBACK_VERIFIED_LABEL, qs["note"][0])
        self.assertIn(LEGACY_FALLBACK_VERIFIED_NOTE, qs["note"][0])

        awaiting_page = record_page(
            REGION_KEY,
            region,
            records,
            {},
            used_by,
            cluster,
            sidecars={REGION_KEY: sc},
            policy=self.policy,
        )
        self.assertIn("class=\"finding-na\"", awaiting_page)
        self.assertIn("<th>Route identity and completeness</th>", awaiting_page)
        self.assertNotIn("<th>Completeness and uniqueness</th>", awaiting_page)
        self.assertIn(LEGACY_FALLBACK_VERIFIED_LABEL, awaiting_page)

        # Verified: badge, note, search index, provenance index.
        sc_verified = deepcopy(sc)
        sc_verified["verification"]["attestations"] = [
            _verified_attestation(sc_verified, self.policy)
        ]
        self.assertEqual(
            provenance_state(sc_verified, self.policy, region), "verified"
        )

        verified_page = record_page(
            REGION_KEY,
            region,
            records,
            {},
            used_by,
            cluster,
            sidecars={REGION_KEY: sc_verified},
            policy=self.policy,
        )
        self.assertIn("pstate-verified pstate-legacy-fallback", verified_page)
        self.assertIn(LEGACY_FALLBACK_VERIFIED_LABEL, verified_page)
        self.assertIn(LEGACY_FALLBACK_VERIFIED_NOTE, verified_page)
        self.assertIn(".finding-na { color: var(--text-muted); }", verified_page)
        self.assertNotIn(
            'class="finding-supported">not applicable', verified_page
        )

        search_index = build_search_index(
            records, {}, {}, {REGION_KEY: sc_verified}, self.policy
        )
        entry = next(item for item in search_index if item["path"] == REGION_KEY)
        self.assertEqual(entry["verification"], "verified")
        self.assertEqual(entry["composition_role"], "legacy_fallback")
        self.assertEqual(
            entry["verification_label"], LEGACY_FALLBACK_VERIFIED_LABEL
        )
        self.assertEqual(
            entry["verification_note"], LEGACY_FALLBACK_VERIFIED_NOTE
        )

        browser_html = build_index_page(records, {}, {}, {})
        self.assertIn("e.verification_label", browser_html)
        self.assertIn("e.verification_note", browser_html)

        prov_index = build_provenance_index(
            {REGION_KEY: sc_verified}, self.policy, records
        )[REGION_KEY]
        self.assertEqual(prov_index["state"], "verified")
        self.assertEqual(prov_index["composition_role"], "legacy_fallback")
        self.assertEqual(
            prov_index["state_label"], LEGACY_FALLBACK_VERIFIED_LABEL
        )
        self.assertEqual(
            prov_index["state_note"], LEGACY_FALLBACK_VERIFIED_NOTE
        )

        # Changing composition_role invalidates the attestation on site state.
        sc_changed = deepcopy(sc_verified)
        sc_changed["assessment"]["composition_role"] = "geographic_composition"
        sc_changed["assessment"]["findings"]["place"] = {
            "conclusion": "supported",
            "evidence_ids": ["comp"],
        }
        sc_changed["assessment"]["findings"]["representativeness"] = {
            "conclusion": "supported",
            "evidence_ids": ["comp"],
        }
        sc_changed["assessment"]["evidence_revision"] = evidence_revision(
            sc_changed
        )
        self.assertEqual(
            provenance_state(sc_changed, self.policy, region),
            "awaiting_signoff",
        )
        geo_page = record_page(
            REGION_KEY,
            region,
            records,
            {},
            used_by,
            cluster,
            sidecars={REGION_KEY: sc_changed},
            policy=self.policy,
        )
        self.assertNotIn("Legacy regional fallback", geo_page)
        self.assertNotIn("legacy fallback</span>", geo_page)

    def test_release_bundle_preserves_composition_role_verbatim(self):
        comp = _component()
        region = {
            "archetype": REGION_KEY,
            "schema_version": "2026.5",
            "target": "site",
            "name": "Example Region",
            "region": "Example Region",
            "uses": {"ohm": {"summer_wet": COMPONENT_KEY}},
        }
        sc = _composition_sidecar(
            REGION_KEY, region, version="1.1", role="legacy_fallback"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_dir = tmp_path / "db"
            sc_path = db_dir / "provenance" / f"{REGION_KEY}.yml"
            sc_path.parent.mkdir(parents=True)
            sc_path.write_text(yaml.safe_dump(sc, sort_keys=False))
            licence = tmp_path / "LICENSE"
            licence.write_text("CC BY 4.0\n")
            bundle = tmp_path / "bundle.zip"

            build_bundle(bundle, db_dir=db_dir, licence_path=licence)
            verify_bundle(bundle)
            with zipfile.ZipFile(bundle) as archive:
                payload = json.loads(
                    archive.read(f"db/provenance/{REGION_KEY}.json")
                )
            self.assertEqual(payload["provenance_format_version"], "1.1")
            self.assertEqual(
                payload["assessment"]["composition_role"], "legacy_fallback"
            )

    def test_existing_1_0_sidecars_keep_unchanged_evidence_revisions(self):
        sample_key = "records/surfaces/paved/london--ward2016--emissivity"
        sc = self.sidecars[sample_key]
        self.assertEqual(sc["provenance_format_version"], "1.0")
        self.assertEqual(
            sc["assessment"]["evidence_revision"], evidence_revision(sc)
        )


if __name__ == "__main__":
    unittest.main()
