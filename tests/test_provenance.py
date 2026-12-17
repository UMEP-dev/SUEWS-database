from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from check_db import load_all  # noqa: E402
from provenance import (  # noqa: E402
    canonical_revision,
    check_provenance,
    derive_verification_state,
    evidence_revision,
    load_provenance_sidecars,
    signoff_eligible,
)


RECORD_KEY = "records/ohm/kyoto--paper1999--buildings"
RECORD = {
    "record": RECORD_KEY,
    "schema_version": "2026.5",
    "target": "ohm_coefficients",
    "name": "Kyoto canyon",
    "place": "kyoto",
    "representativeness": "site",
    "source": "paper1999",
    "method": "fitted",
    "parameters": {"a1": 0.71, "a2": 0.04, "a3": -39.7},
}
SOURCE = {
    "author": "A. Example",
    "title": "Example parameter publication",
    "type": "journalArticle",
    "year": 1999,
}
PLACE = {
    "name": "Kyoto",
    "lat": 35.03,
    "lon": 135.78,
    "country": "japan",
}
POLICY_REVISION = "sha256:" + "1" * 64


def fixture_sidecar():
    path = (
        ROOT
        / "tests/fixtures/provenance/valid/records/ohm"
        / "kyoto--paper1999--buildings.yml"
    )
    return yaml.safe_load(path.read_text())


def registries(record=None):
    record = record or deepcopy(RECORD)
    return {record["record"]: record}, {"paper1999": deepcopy(SOURCE)}, {
        "kyoto": deepcopy(PLACE)
    }


def attestation(
    event_id,
    *,
    verifier="SueVerifier",
    verifier_id=12345,
    decision="verified",
    signed_at="2026-08-21T13:00:00Z",
    evidence=None,
    supersedes=None,
):
    item = {
        "verifier": verifier,
        "verifier_id": verifier_id,
        "decision": decision,
        "signed_at": signed_at,
        "event": {
            "kind": "issue",
            "id": event_id,
            "url": f"https://github.com/UMEP-dev/SUEWS-database/issues/{event_id}",
        },
        "evidence_revision": evidence,
        "verifier_policy_revision": POLICY_REVISION,
        "scope": "record",
    }
    if supersedes is not None:
        item["supersedes_event"] = {
            "kind": "issue",
            "id": supersedes,
        }
    return item


def authenticated_fact(item, provenance_record=RECORD_KEY):
    return {
        "author": item["verifier"],
        "author_id": item["verifier_id"],
        "signed_at": item["signed_at"],
        "url": item["event"]["url"],
        "repository": "UMEP-dev/SUEWS-database",
        "decision": item["decision"],
        "provenance_record": provenance_record,
        "evidence_revision": item["evidence_revision"],
        "verifier_policy_revision": item["verifier_policy_revision"],
        "scope": item["scope"],
        "supersedes_event": item.get("supersedes_event"),
    }


def verifier_policy(required=1):
    return {
        "revision": POLICY_REVISION,
        "required_signoffs": required,
        "required_scopes": ["record"],
        "verifiers": {
            "SueVerifier": {
                "github_user_id": 12345,
                "scopes": ["record"],
            },
            "OtherVerifier": {
                "github_user_id": 54321,
                "scopes": ["record"],
            },
        },
    }


def calculated_record(key):
    return {
        "record": key,
        "schema_version": "2026.5",
        "target": "ohm_coefficients",
        "name": key.rsplit("/", 1)[-1],
        "source": "unreferenced",
        "method": "calculated",
        "parameters": {"a1": 0.1, "a2": 0.2, "a3": -1.0},
    }


def calculated_sidecar(record, input_keys, records, *, kind="scaled"):
    evidence = [
        {"id": f"input-{index}", "record": key, "role": "input"}
        for index, key in enumerate(input_keys, start=1)
    ]
    support = {"conclusion": "supported", "evidence_ids": ["input-1"]}
    sidecar = {
        "provenance_record": record["record"],
        "provenance_format_version": "1.0",
        "record_revision": canonical_revision(record),
        "dependency_revisions": {
            "sources": {},
            "places": {},
            "records": {
                key: canonical_revision(records[key]) for key in set(input_keys)
            },
        },
        "assessment": {
            "status": "agent_assessed",
            "assessed_at": "2026-08-21T12:00:00Z",
            "assessor": {
                "kind": "agent",
                "name": "fixture-agent",
                "version": "1.0",
            },
            "method": "calculated",
            "evidence_revision": "sha256:" + "0" * 64,
            "findings": {
                "name": deepcopy(support),
                "target": deepcopy(support),
                "values": deepcopy(support),
                "source": {"conclusion": "not_applicable"},
                "place": {"conclusion": "not_applicable"},
                "representativeness": {"conclusion": "not_applicable"},
                "method": deepcopy(support),
                "identity": deepcopy(support),
            },
            "evidence": evidence,
            "derivation": {"kind": kind, "expression": "input * 1"},
        },
        "verification": {"attestations": []},
    }
    sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
    return sidecar


def composition_fixture():
    component_key = "records/ohm/component"
    composite_key = "archetypes/surfaces/bldgs/composite"
    component = calculated_record(component_key)
    composite = {
        "archetype": composite_key,
        "schema_version": "2026.5",
        "target": "land_cover.bldgs",
        "name": "Reviewed composite",
        "uses": {"ohm": {"summer_wet": component_key}},
    }
    records = {component_key: component, composite_key: composite}
    support = {
        "conclusion": "supported",
        "evidence_ids": ["selected-component"],
    }
    sidecar = {
        "provenance_record": composite_key,
        "review_type": "composition",
        "provenance_format_version": "1.0",
        "record_revision": canonical_revision(composite),
        "dependency_revisions": {
            "sources": {},
            "places": {},
            "records": {component_key: canonical_revision(component)},
        },
        "assessment": {
            "status": "agent_assessed",
            "assessed_at": "2026-08-21T12:00:00Z",
            "assessor": {
                "kind": "agent",
                "name": "fixture-agent",
                "version": "1.0",
            },
            "method": "assembled",
            "evidence_revision": "sha256:" + "0" * 64,
            "findings": {
                "name": deepcopy(support),
                "target": deepcopy(support),
                "values": {"conclusion": "not_applicable"},
                "source": {"conclusion": "not_applicable"},
                "place": {"conclusion": "not_applicable"},
                "representativeness": {"conclusion": "not_applicable"},
                "method": deepcopy(support),
                "identity": deepcopy(support),
            },
            "evidence": [
                {
                    "id": "selected-component",
                    "record": component_key,
                    "role": "component",
                    "note": "Selected for the composite's summer-wet OHM slot.",
                }
            ],
        },
        "verification": {"attestations": []},
    }
    sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
    return records, composite_key, sidecar


class ProvenanceFixtureTests(unittest.TestCase):
    def test_valid_fixture(self):
        base = ROOT / "tests/fixtures/provenance/valid"
        sidecars, load_errors = load_provenance_sidecars(base)
        records, sources, places = registries()
        self.assertEqual(load_errors, [])
        self.assertEqual(set(sidecars), {RECORD_KEY})
        self.assertEqual(
            check_provenance(records, sources, places, sidecars), []
        )

    def test_malformed_fixture_reports_schema_error_without_crashing(self):
        base = ROOT / "tests/fixtures/provenance/invalid"
        sidecars, load_errors = load_provenance_sidecars(base)
        records, sources, places = registries()
        self.assertEqual(load_errors, [])
        errors = check_provenance(records, sources, places, sidecars)
        self.assertTrue(any("schema" in error for error in errors))

    def test_missing_sidecar_directory_is_valid_incremental_migration(self):
        with tempfile.TemporaryDirectory() as temp:
            sidecars, errors = load_provenance_sidecars(Path(temp) / "missing")
        self.assertEqual(sidecars, {})
        self.assertEqual(errors, [])
        self.assertEqual(derive_verification_state(None, RECORD), "unaudited")


class ProvenanceSemanticTests(unittest.TestCase):
    def test_declared_urban_setting_requires_a_review_finding(self):
        record = deepcopy(RECORD)
        record["urban_setting"] = "city_centre"
        records, sources, places = registries(record)
        sidecar = fixture_sidecar()
        sidecar["record_revision"] = canonical_revision(record)
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)

        errors = check_provenance(
            records, sources, places, {RECORD_KEY: sidecar}
        )
        self.assertTrue(
            any("has no urban_setting finding" in error for error in errors),
            errors,
        )

        sidecar["assessment"]["findings"]["urban_setting"] = {
            "conclusion": "not_applicable"
        }
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        errors = check_provenance(
            records, sources, places, {RECORD_KEY: sidecar}
        )
        self.assertTrue(
            any("cannot be not_applicable" in error for error in errors), errors
        )
        self.assertFalse(signoff_eligible(sidecar, record))

        sidecar["assessment"]["findings"]["urban_setting"] = {
            "conclusion": "supported",
            "evidence_ids": ["parameter-publication"],
        }
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        self.assertEqual(
            check_provenance(
                records, sources, places, {RECORD_KEY: sidecar}
            ),
            [],
        )

    def test_declared_applicable_scale_requires_a_review_finding(self):
        record = deepcopy(RECORD)
        record["applicable_scale"] = "facet"
        records, sources, places = registries(record)
        sidecar = fixture_sidecar()
        sidecar["record_revision"] = canonical_revision(record)
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)

        errors = check_provenance(
            records, sources, places, {RECORD_KEY: sidecar}
        )
        self.assertTrue(
            any("has no applicable_scale finding" in error for error in errors),
            errors,
        )

        sidecar["assessment"]["findings"]["applicable_scale"] = {
            "conclusion": "not_applicable"
        }
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        errors = check_provenance(
            records, sources, places, {RECORD_KEY: sidecar}
        )
        self.assertTrue(
            any("cannot be not_applicable" in error for error in errors), errors
        )
        self.assertFalse(signoff_eligible(sidecar, record))

        sidecar["assessment"]["findings"]["applicable_scale"] = {
            "conclusion": "supported",
            "evidence_ids": ["parameter-publication"],
        }
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        self.assertEqual(
            check_provenance(
                records, sources, places, {RECORD_KEY: sidecar}
            ),
            [],
        )

    def test_blocking_status_must_name_the_optional_setting_finding(self):
        record = deepcopy(RECORD)
        record["urban_setting"] = "city_centre"
        records, sources, places = registries(record)
        legacy_records, legacy_sources, legacy_places = registries()

        for status in ("unresolved", "source_inaccessible", "curation_required"):
            with self.subTest(status=status):
                missing = fixture_sidecar()
                missing["assessment"]["status"] = status
                missing["assessment"]["evidence_revision"] = evidence_revision(
                    missing
                )
                errors = check_provenance(
                    legacy_records,
                    legacy_sources,
                    legacy_places,
                    {RECORD_KEY: missing},
                )
                self.assertTrue(
                    any("schema" in error for error in errors), errors
                )

                sidecar = fixture_sidecar()
                sidecar["record_revision"] = canonical_revision(record)
                sidecar["assessment"]["status"] = status
                sidecar["assessment"]["scientific_note"] = (
                    "The urban setting remains blocked in this fixture."
                )
                if status == "source_inaccessible":
                    sidecar["assessment"]["attempted_sources"] = [
                        {
                            "source": "paper1999",
                            "attempted_at": "2026-08-21T12:00:00Z",
                            "outcome": "inaccessible",
                            "note": "The source could not be accessed.",
                        }
                    ]
                sidecar["assessment"]["findings"]["urban_setting"] = {
                    "conclusion": status,
                    "evidence_ids": ["parameter-publication"],
                }
                sidecar["assessment"]["evidence_revision"] = evidence_revision(
                    sidecar
                )
                self.assertEqual(
                    check_provenance(
                        records, sources, places, {RECORD_KEY: sidecar}
                    ),
                    [],
                )

    def test_revision_changes_are_detected_but_operational_fields_are_excluded(self):
        sidecar = fixture_sidecar()
        records, sources, places = registries()

        changed_records = deepcopy(records)
        changed_records[RECORD_KEY]["name"] = "Changed name"
        self.assertTrue(
            any(
                "record_revision is stale" in error
                for error in check_provenance(
                    changed_records, sources, places, {RECORD_KEY: sidecar}
                )
            )
        )

        changed_sources = deepcopy(sources)
        changed_sources["paper1999"]["title"] = "Corrected title"
        self.assertTrue(
            any(
                "sources.paper1999" in error
                for error in check_provenance(
                    records, changed_sources, places, {RECORD_KEY: sidecar}
                )
            )
        )

        changed_places = deepcopy(places)
        changed_places["kyoto"]["name"] = "Kyoto City"
        self.assertTrue(
            any(
                "places.kyoto" in error
                for error in check_provenance(
                    records, sources, changed_places, {RECORD_KEY: sidecar}
                )
            )
        )

        changed_finding = deepcopy(sidecar)
        changed_finding["assessment"]["findings"]["values"]["note"] = "New claim"
        self.assertTrue(
            any(
                "evidence_revision is stale" in error
                for error in check_provenance(
                    records, sources, places, {RECORD_KEY: changed_finding}
                )
            )
        )

        operational = deepcopy(sidecar)
        operational["assessment"]["assessed_at"] = "2026-08-22T12:00:00Z"
        operational["assessment"]["assessor"]["name"] = "rerun-agent"
        operational["assessment"]["operational_note"] = "Retry metadata only"
        self.assertEqual(
            check_provenance(
                records, sources, places, {RECORD_KEY: operational}
            ),
            [],
        )

    def test_source_alignment_and_evidence_ids(self):
        sidecar = fixture_sidecar()
        records, sources, places = registries()
        sidecar["assessment"]["findings"]["values"]["evidence_ids"] = [
            "missing-evidence"
        ]
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        errors = check_provenance(
            records, sources, places, {RECORD_KEY: sidecar}
        )
        self.assertTrue(any("unknown evidence id" in error for error in errors))

        mismatch_record = deepcopy(RECORD)
        mismatch_record["source"] = "otherpaper"
        mismatch_records = {RECORD_KEY: mismatch_record}
        mismatch_sources = deepcopy(sources)
        mismatch_sources["otherpaper"] = {
            "author": "B. Example",
            "title": "Different publication",
            "type": "journalArticle",
            "year": 2000,
        }
        mismatch = fixture_sidecar()
        mismatch["record_revision"] = canonical_revision(mismatch_record)
        mismatch["dependency_revisions"]["sources"]["otherpaper"] = (
            canonical_revision(mismatch_sources["otherpaper"])
        )
        mismatch["assessment"]["evidence_revision"] = evidence_revision(mismatch)
        errors = check_provenance(
            mismatch_records,
            mismatch_sources,
            places,
            {RECORD_KEY: mismatch},
        )
        self.assertTrue(any("parameter_source does not match" in e for e in errors))

    def test_evidence_parameter_paths_must_resolve_in_record(self):
        records, sources, places = registries()
        scoped = fixture_sidecar()
        scoped["assessment"]["evidence"].append(
            {
                "id": "field-validation",
                "source": "paper1999",
                "role": "validation",
                "parameter_paths": ["parameters.a1", "parameters.a2"],
                "locators": [{"kind": "table", "label": "Table 2"}],
            }
        )
        scoped["assessment"]["evidence_revision"] = evidence_revision(scoped)
        self.assertEqual(
            check_provenance(records, sources, places, {RECORD_KEY: scoped}),
            [],
        )

        missing = deepcopy(scoped)
        missing["assessment"]["evidence"][1]["parameter_paths"] = [
            "parameters.not_a_field"
        ]
        missing["assessment"]["evidence_revision"] = evidence_revision(missing)
        errors = check_provenance(
            records, sources, places, {RECORD_KEY: missing}
        )
        self.assertTrue(
            any("parameter path 'parameters.not_a_field'" in error for error in errors)
        )

    def test_field_scoped_parameter_source_cannot_validate_record_source(self):
        records, sources, places = registries()
        scoped = fixture_sidecar()
        scoped["assessment"]["evidence"][0]["parameter_paths"] = [
            "parameters.a1"
        ]
        scoped["assessment"]["evidence_revision"] = evidence_revision(scoped)
        errors = check_provenance(
            records, sources, places, {RECORD_KEY: scoped}
        )
        self.assertTrue(any("parameter_source does not match" in e for e in errors))
        self.assertFalse(signoff_eligible(scoped, RECORD))

    def test_canonical_field_sources_require_exact_scoped_evidence_and_dependencies(self):
        record = deepcopy(RECORD)
        record["parameter_provenance"] = {
            "parameters.a1": {
                "source": "otherpaper",
                "method": "literature",
                "place": "otherplace",
            }
        }
        records, sources, places = registries(record)
        sources["otherpaper"] = {
            "author": "B. Example",
            "title": "Field publication",
            "type": "journalArticle",
            "year": 2001,
        }
        places["otherplace"] = {"name": "Other place"}

        sidecar = fixture_sidecar()
        sidecar["record_revision"] = canonical_revision(record)
        sidecar["dependency_revisions"]["sources"]["otherpaper"] = (
            canonical_revision(sources["otherpaper"])
        )
        sidecar["dependency_revisions"]["places"]["otherplace"] = (
            canonical_revision(places["otherplace"])
        )
        sidecar["assessment"]["evidence"][0]["parameter_paths"] = [
            "parameters.a2",
            "parameters.a3",
        ]
        sidecar["assessment"]["evidence"].append(
            {
                "id": "field-publication",
                "source": "otherpaper",
                "role": "parameter_source",
                "parameter_paths": ["parameters.a1"],
                "locators": [{"kind": "table", "label": "Table 2"}],
            }
        )
        for scope in ("values", "source", "method"):
            sidecar["assessment"]["findings"][scope]["evidence_ids"] = [
                "parameter-publication",
                "field-publication",
            ]
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)

        self.assertNotEqual(canonical_revision(record), canonical_revision(RECORD))
        self.assertEqual(
            check_provenance(records, sources, places, {RECORD_KEY: sidecar}),
            [],
        )
        self.assertTrue(signoff_eligible(sidecar, record))

        missing_dependency = deepcopy(sidecar)
        missing_dependency["dependency_revisions"]["sources"].pop("otherpaper")
        missing_dependency["assessment"]["evidence_revision"] = evidence_revision(
            missing_dependency
        )
        errors = check_provenance(
            records, sources, places, {RECORD_KEY: missing_dependency}
        )
        self.assertTrue(
            any("missing dependency revisions ['otherpaper']" in error for error in errors),
            errors,
        )

        overclaim = deepcopy(sidecar)
        overclaim["assessment"]["evidence"][0].pop("parameter_paths")
        overclaim["assessment"]["evidence_revision"] = evidence_revision(overclaim)
        errors = check_provenance(
            records, sources, places, {RECORD_KEY: overclaim}
        )
        self.assertTrue(any("parameter_source does not match" in e for e in errors))
        self.assertFalse(signoff_eligible(overclaim, record))

    def test_empty_parameter_adapter_with_not_applicable_values_is_eligible(self):
        record = deepcopy(RECORD)
        record["parameters"] = {}
        record["source"] = "unreferenced"
        record["method"] = "assumed"
        sidecar = fixture_sidecar()
        sidecar["record_revision"] = canonical_revision(record)
        sidecar["assessment"]["method"] = "assumed"
        sidecar["assessment"]["findings"]["values"] = {
            "conclusion": "not_applicable"
        }
        sidecar["assessment"]["evidence"][0]["role"] = "related"
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        self.assertTrue(signoff_eligible(sidecar, record))

        populated = deepcopy(RECORD)
        populated_sidecar = fixture_sidecar()
        populated_sidecar["record_revision"] = canonical_revision(populated)
        populated_sidecar["assessment"]["findings"]["values"] = {
            "conclusion": "not_applicable"
        }
        populated_sidecar["assessment"]["evidence_revision"] = evidence_revision(
            populated_sidecar
        )
        self.assertFalse(signoff_eligible(populated_sidecar, populated))

    def test_derivation_self_reference_cycle_and_duplicate_mean_input(self):
        a_key = "records/ohm/calc-a"
        b_key = "records/ohm/calc-b"
        a = calculated_record(a_key)
        b = calculated_record(b_key)
        records = {a_key: a, b_key: b}

        sidecar_a = calculated_sidecar(a, [b_key], records)
        sidecar_b = calculated_sidecar(b, [a_key], records)
        errors = check_provenance(
            records, {}, {}, {a_key: sidecar_a, b_key: sidecar_b}
        )
        self.assertTrue(any("derivation cycle" in error for error in errors))

        self_ref = calculated_sidecar(a, [a_key], records)
        errors = check_provenance(records, {}, {}, {a_key: self_ref})
        self.assertTrue(any("self-reference" in error for error in errors))

        duplicate_mean = calculated_sidecar(
            a, [b_key, b_key], records, kind="arithmetic_mean"
        )
        duplicate_mean["assessment"]["derivation"].pop("expression")
        duplicate_mean["assessment"]["evidence_revision"] = evidence_revision(
            duplicate_mean
        )
        errors = check_provenance(records, {}, {}, {a_key: duplicate_mean})
        self.assertTrue(any("two distinct inputs" in e for e in errors))

    def test_source_table_inputs_can_drive_a_calculated_derivation(self):
        key = "records/ohm/external-mean"
        record = calculated_record(key)
        records = {key: record}
        sidecar = calculated_sidecar(
            record, [], records, kind="arithmetic_mean"
        )
        sidecar["dependency_revisions"]["sources"]["paper1999"] = (
            canonical_revision(SOURCE)
        )
        sidecar["assessment"]["evidence"] = [
            {
                "id": "source-table",
                "source": "paper1999",
                "role": "input_data",
                "locators": [
                    {"kind": "table", "label": "Table 1", "page": 3}
                ],
            }
        ]
        for scope in ("name", "target", "values", "method", "identity"):
            sidecar["assessment"]["findings"][scope] = {
                "conclusion": "supported",
                "evidence_ids": ["source-table"],
            }
        sidecar["assessment"]["derivation"] = {
            "kind": "arithmetic_mean",
            "expression": "(sample-a + sample-b) / 2",
            "external_inputs": [
                {
                    "id": "sample-a",
                    "evidence_id": "source-table",
                    "value": 0.1,
                },
                {
                    "id": "sample-b",
                    "evidence_id": "source-table",
                    "value": 0.2,
                },
            ],
        }
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        self.assertEqual(
            check_provenance(
                records,
                {"paper1999": deepcopy(SOURCE)},
                {},
                {key: sidecar},
            ),
            [],
        )
        self.assertTrue(signoff_eligible(sidecar, record))

        duplicate = deepcopy(sidecar)
        duplicate["assessment"]["derivation"]["external_inputs"][1]["id"] = (
            "sample-a"
        )
        duplicate["assessment"]["evidence_revision"] = evidence_revision(
            duplicate
        )
        errors = check_provenance(
            records, {"paper1999": deepcopy(SOURCE)}, {}, {key: duplicate}
        )
        self.assertTrue(
            any("duplicate external derivation input" in error for error in errors),
            errors,
        )

        wrong_role = deepcopy(sidecar)
        wrong_role["assessment"]["evidence"][0]["role"] = "compilation"
        wrong_role["assessment"]["evidence_revision"] = evidence_revision(
            wrong_role
        )
        errors = check_provenance(
            records, {"paper1999": deepcopy(SOURCE)}, {}, {key: wrong_role}
        )
        self.assertTrue(
            any(
                "must reference source evidence with role 'input_data'" in error
                for error in errors
            ),
            errors,
        )

    def test_external_method_cannot_claim_internal_derivation(self):
        sidecar = fixture_sidecar()
        records, sources, places = registries()
        sidecar["assessment"]["derivation"] = {
            "kind": "scaled",
            "expression": "input * 1",
        }
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        errors = check_provenance(
            records, sources, places, {RECORD_KEY: sidecar}
        )
        self.assertTrue(
            any("internal derivation" in error or "schema" in error for error in errors)
        )

    def test_composition_review_tracks_selected_components(self):
        records, composite_key, sidecar = composition_fixture()
        self.assertEqual(
            check_provenance(records, {}, {}, {composite_key: sidecar}), []
        )
        self.assertTrue(signoff_eligible(sidecar, records[composite_key]))

        skipped_method = deepcopy(sidecar)
        skipped_method["assessment"]["findings"]["method"] = {
            "conclusion": "not_applicable"
        }
        skipped_method["assessment"]["evidence_revision"] = evidence_revision(
            skipped_method
        )
        self.assertFalse(
            signoff_eligible(skipped_method, records[composite_key])
        )

        missing = deepcopy(sidecar)
        missing["assessment"]["evidence"] = []
        missing["assessment"]["evidence_revision"] = evidence_revision(missing)
        errors = check_provenance(records, {}, {}, {composite_key: missing})
        self.assertTrue(
            any("undocumented composition components" in error for error in errors)
        )


class VerificationStateTests(unittest.TestCase):
    def exact_state_inputs(self, sidecar):
        records, sources, places = registries()
        policy = verifier_policy()
        facts = {
            (item["event"]["kind"], item["event"]["id"]): authenticated_fact(item)
            for item in sidecar["verification"]["attestations"]
        }
        return records, sources, places, policy, facts

    def derive(self, sidecar, *, facts=None, policy=None, registries_=None):
        records, sources, places = registries_ or registries()
        return derive_verification_state(
            sidecar,
            records[RECORD_KEY],
            policy=policy,
            authenticated_events=facts,
            records=records,
            sources=sources,
            places=places,
            sidecars={RECORD_KEY: sidecar},
        )

    def test_exact_authenticated_intent_can_verify(self):
        sidecar = fixture_sidecar()
        item = attestation(
            101, evidence=sidecar["assessment"]["evidence_revision"]
        )
        sidecar["verification"]["attestations"] = [item]
        records, sources, places, policy, facts = self.exact_state_inputs(sidecar)
        self.assertEqual(
            self.derive(
                sidecar,
                facts=facts,
                policy=policy,
                registries_=(records, sources, places),
            ),
            "verified",
        )

    def test_unrelated_or_stale_event_cannot_verify(self):
        sidecar = fixture_sidecar()
        item = attestation(
            102, evidence=sidecar["assessment"]["evidence_revision"]
        )
        sidecar["verification"]["attestations"] = [item]
        records, sources, places, policy, facts = self.exact_state_inputs(sidecar)

        unrelated = deepcopy(facts)
        unrelated[("issue", 102)]["decision"] = "changes_requested"
        self.assertEqual(
            self.derive(sidecar, facts=unrelated, policy=policy),
            "awaiting_signoff",
        )

        stale = deepcopy(sidecar)
        stale_item = stale["verification"]["attestations"][0]
        stale_item["evidence_revision"] = "sha256:" + "9" * 64
        stale_facts = {("issue", 102): authenticated_fact(stale_item)}
        self.assertEqual(
            self.derive(stale, facts=stale_facts, policy=policy),
            "awaiting_signoff",
        )

        stale_policy = deepcopy(sidecar)
        stale_policy_item = stale_policy["verification"]["attestations"][0]
        stale_policy_item["verifier_policy_revision"] = "sha256:" + "8" * 64
        stale_policy_facts = {
            ("issue", 102): authenticated_fact(stale_policy_item)
        }
        self.assertEqual(
            self.derive(stale_policy, facts=stale_policy_facts, policy=policy),
            "awaiting_signoff",
        )

        changed_sources = deepcopy(sources)
        changed_sources["paper1999"]["title"] = "Corrected title"
        self.assertNotEqual(
            self.derive(
                sidecar,
                facts=facts,
                policy=policy,
                registries_=(records, changed_sources, places),
            ),
            "verified",
        )

    def test_core_findings_cannot_be_skipped(self):
        sidecar = fixture_sidecar()
        sidecar["assessment"]["findings"]["values"] = {
            "conclusion": "not_applicable"
        }
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        self.assertFalse(signoff_eligible(sidecar, RECORD))

    def test_checker_invalid_sidecar_cannot_verify(self):
        sidecar = fixture_sidecar()
        sidecar["assessment"]["findings"]["identity"]["evidence_ids"] = [
            "missing-evidence"
        ]
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        item = attestation(
            110, evidence=sidecar["assessment"]["evidence_revision"]
        )
        sidecar["verification"]["attestations"] = [item]
        facts = {("issue", 110): authenticated_fact(item)}
        self.assertEqual(
            self.derive(sidecar, facts=facts, policy=verifier_policy()),
            "unresolved",
        )

    def test_sidecar_cannot_self_declare_verified(self):
        sidecar = fixture_sidecar()
        sidecar["assessment"]["status"] = "verified"
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        item = attestation(
            111, evidence=sidecar["assessment"]["evidence_revision"]
        )
        sidecar["verification"]["attestations"] = [item]
        facts = {("issue", 111): authenticated_fact(item)}
        self.assertEqual(
            self.derive(sidecar, facts=facts, policy=verifier_policy()),
            "unresolved",
        )

    def test_handle_case_does_not_count_as_two_verifiers(self):
        sidecar = fixture_sidecar()
        evidence = sidecar["assessment"]["evidence_revision"]
        first = attestation(103, verifier="SueVerifier", evidence=evidence)
        second = attestation(104, verifier="sUEvERIFIER", evidence=evidence)
        sidecar["verification"]["attestations"] = [first, second]
        facts = {
            ("issue", 103): authenticated_fact(first),
            ("issue", 104): authenticated_fact(second),
        }
        self.assertEqual(
            self.derive(sidecar, facts=facts, policy=verifier_policy(required=2)),
            "awaiting_signoff",
        )

    def test_supersession_is_order_independent_and_must_move_forward(self):
        sidecar = fixture_sidecar()
        evidence = sidecar["assessment"]["evidence_revision"]
        blocked = attestation(
            105,
            decision="changes_requested",
            signed_at="2026-08-21T13:00:00Z",
            evidence=evidence,
        )
        approved = attestation(
            106,
            decision="verified",
            signed_at="2026-08-21T14:00:00Z",
            evidence=evidence,
            supersedes=105,
        )
        facts = {
            ("issue", 105): authenticated_fact(blocked),
            ("issue", 106): authenticated_fact(approved),
        }
        for ordered in ([approved, blocked], [blocked, approved]):
            candidate = deepcopy(sidecar)
            candidate["verification"]["attestations"] = ordered
            self.assertEqual(
                self.derive(candidate, facts=facts, policy=verifier_policy()),
                "verified",
            )

        backwards = deepcopy(sidecar)
        old_approval = attestation(
            107,
            decision="verified",
            signed_at="2026-08-21T13:00:00Z",
            evidence=evidence,
            supersedes=108,
        )
        newer_block = attestation(
            108,
            decision="changes_requested",
            signed_at="2026-08-21T14:00:00Z",
            evidence=evidence,
        )
        backwards["verification"]["attestations"] = [old_approval, newer_block]
        backwards_facts = {
            ("issue", 107): authenticated_fact(old_approval),
            ("issue", 108): authenticated_fact(newer_block),
        }
        self.assertEqual(
            self.derive(
                backwards, facts=backwards_facts, policy=verifier_policy()
            ),
            "unresolved",
        )

    def test_one_event_cannot_be_reused_across_sidecars(self):
        a_key = "records/ohm/calc-a"
        b_key = "records/ohm/calc-b"
        a = calculated_record(a_key)
        b = calculated_record(b_key)
        records = {a_key: a, b_key: b}
        sidecar_a = calculated_sidecar(a, [b_key], records)
        sidecar_b = calculated_sidecar(b, [a_key], records)
        for sidecar in (sidecar_a, sidecar_b):
            sidecar["verification"]["attestations"] = [
                attestation(
                    109,
                    evidence=sidecar["assessment"]["evidence_revision"],
                )
            ]
        errors = check_provenance(
            records, {}, {}, {a_key: sidecar_a, b_key: sidecar_b}
        )
        self.assertTrue(any("already used" in error for error in errors))


class DayProfileProvenanceTests(unittest.TestCase):
    def _day_profile_fixture(self):
        key = "records/anthropogenic/kyoto--paper1999"
        record = {
            "record": key,
            "schema_version": "2026.5",
            "target": "anthropogenic_emissions",
            "name": "Kyoto anthropogenic heat",
            "place": "kyoto",
            "representativeness": "site",
            "source": "paper1999",
            "method": "fitted",
            "parameters": {
                "context": {"qf_model": 2},
                "heat": {
                    "qf_a": {"working_day": 0.37, "holiday": 0.34},
                    "baset_heating": {"working_day": 18.2, "holiday": 18.2},
                    "baset_cooling": {"working_day": 18.2, "holiday": 18.2},
                },
            },
            "parameter_provenance": {
                "parameters.heat.baset_heating": {
                    "source": "otherpaper",
                    "method": "literature",
                },
                "parameters.heat.baset_cooling": {
                    "source": "otherpaper",
                    "method": "literature",
                },
            },
        }
        sources = {
            "paper1999": deepcopy(SOURCE),
            "otherpaper": {
                "author": "B. Example",
                "title": "Base temperature publication",
                "type": "journalArticle",
                "year": 2011,
            },
            "thirdpaper": {
                "author": "C. Example",
                "title": "Conflicting day publication",
                "type": "journalArticle",
                "year": 2014,
            },
            "unreferenced": {
                "title": "Unreferenced",
                "type": "misc",
            },
        }
        places = {"kyoto": deepcopy(PLACE)}
        sidecar = fixture_sidecar()
        sidecar["provenance_record"] = key
        sidecar["record_revision"] = canonical_revision(record)
        sidecar["dependency_revisions"] = {
            "sources": {
                "paper1999": canonical_revision(sources["paper1999"]),
                "otherpaper": canonical_revision(sources["otherpaper"]),
            },
            "places": {"kyoto": canonical_revision(places["kyoto"])},
            "records": {},
        }
        sidecar["assessment"]["evidence"] = [
            {
                "id": "fit-publication",
                "source": "paper1999",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.qf_a"],
                "locators": [{"kind": "table", "label": "Table 3"}],
            },
            {
                "id": "base-temp-publication",
                "source": "otherpaper",
                "role": "parameter_source",
                "parameter_paths": [
                    "parameters.heat.baset_heating",
                    "parameters.heat.baset_cooling",
                ],
                "locators": [{"kind": "table", "label": "Table 2b"}],
            },
        ]
        for scope in ("name", "target", "place", "representativeness", "identity"):
            sidecar["assessment"]["findings"][scope]["evidence_ids"] = [
                "fit-publication"
            ]
        for scope in ("values", "source", "method"):
            sidecar["assessment"]["findings"][scope]["evidence_ids"] = [
                "fit-publication",
                "base-temp-publication",
            ]
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        return key, record, sidecar, sources, places

    def test_scalar_day_profile_accepts_profile_and_matching_day_leaf_scopes(self):
        key, record, sidecar, sources, places = self._day_profile_fixture()
        self.assertEqual(
            check_provenance({key: record}, sources, places, {key: sidecar}),
            [],
        )
        self.assertTrue(signoff_eligible(sidecar, record))

        # Equivalent complete day-leaf scopes from the same source also pass.
        by_day = deepcopy(sidecar)
        by_day["assessment"]["evidence"][1]["parameter_paths"] = [
            "parameters.heat.baset_heating.working_day",
            "parameters.heat.baset_heating.holiday",
            "parameters.heat.baset_cooling.working_day",
            "parameters.heat.baset_cooling.holiday",
        ]
        by_day["assessment"]["evidence_revision"] = evidence_revision(by_day)
        self.assertEqual(
            check_provenance({key: record}, sources, places, {key: by_day}),
            [],
        )
        self.assertTrue(signoff_eligible(by_day, record))

    def test_scalar_day_profile_rejects_conflicting_day_sources_and_missing_coverage(
        self,
    ):
        key, record, sidecar, sources, places = self._day_profile_fixture()

        # 1. Conflicting day-level sources on working_day vs holiday.
        conflict = deepcopy(sidecar)
        conflict["dependency_revisions"]["sources"]["thirdpaper"] = canonical_revision(
            sources["thirdpaper"]
        )
        conflict["assessment"]["evidence"][1]["parameter_paths"] = [
            "parameters.heat.baset_heating.working_day",
            "parameters.heat.baset_cooling",
        ]
        conflict["assessment"]["evidence"].append(
            {
                "id": "conflicting-holiday",
                "source": "thirdpaper",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.baset_heating.holiday"],
                "locators": [{"kind": "table", "label": "Table 4"}],
            }
        )
        conflict["assessment"]["evidence_revision"] = evidence_revision(conflict)
        errors = check_provenance({key: record}, sources, places, {key: conflict})
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(conflict, record))

        # 2. Partial day coverage: working_day covered, holiday omitted.
        partial = deepcopy(sidecar)
        partial["assessment"]["evidence"][1]["parameter_paths"] = [
            "parameters.heat.baset_heating.working_day",
            "parameters.heat.baset_cooling",
        ]
        partial["assessment"]["evidence_revision"] = evidence_revision(partial)
        errors = check_provenance({key: record}, sources, places, {key: partial})
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(partial, record))

        # 3. Missing profile coverage altogether (baset_cooling uncovered).
        missing = deepcopy(sidecar)
        missing["assessment"]["evidence"][1]["parameter_paths"] = [
            "parameters.heat.baset_heating"
        ]
        missing["assessment"]["evidence_revision"] = evidence_revision(missing)
        errors = check_provenance({key: record}, sources, places, {key: missing})
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(missing, record))

        # 4. Unscoped record evidence overclaiming overridden DayProfile.
        overclaim = deepcopy(sidecar)
        overclaim["assessment"]["evidence"][0].pop("parameter_paths")
        overclaim["assessment"]["evidence_revision"] = evidence_revision(overclaim)
        errors = check_provenance({key: record}, sources, places, {key: overclaim})
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(overclaim, record))

        # 5. Unlinked evidence: base-temp-publication remains in evidence[] but
        # is omitted from supported source/values findings.
        unlinked = deepcopy(sidecar)
        unlinked["assessment"]["findings"]["source"]["evidence_ids"] = [
            "fit-publication"
        ]
        unlinked["assessment"]["findings"]["values"]["evidence_ids"] = [
            "fit-publication"
        ]
        unlinked["assessment"]["evidence_revision"] = evidence_revision(unlinked)
        errors = check_provenance({key: record}, sources, places, {key: unlinked})
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("supported values finding does not cite" in error for error in errors),
            errors,
        )

        self.assertFalse(signoff_eligible(unlinked, record))

        # 6. Embedded inline 'ref' inside a canonical DayProfile cannot bypass
        # canonical provenance or alignment.
        embedded_record = deepcopy(record)
        embedded_record.pop("parameter_provenance")
        embedded_record["parameters"]["heat"]["baset_heating"]["ref"] = {
            "ID": "otherpaper"
        }
        embedded_sidecar = deepcopy(sidecar)
        embedded_sidecar["record_revision"] = canonical_revision(embedded_record)
        embedded_sidecar["dependency_revisions"]["sources"].pop("otherpaper")
        embedded_sidecar["assessment"]["evidence"] = [
            {
                "id": "fit-publication",
                "source": "paper1999",
                "role": "parameter_source",
                "locators": [{"kind": "table", "label": "Table 3"}],
            }
        ]
        for scope in ("values", "source", "method"):
            embedded_sidecar["assessment"]["findings"][scope]["evidence_ids"] = [
                "fit-publication"
            ]
        embedded_sidecar["assessment"]["evidence_revision"] = evidence_revision(
            embedded_sidecar
        )
        errors = check_provenance(
            {key: embedded_record}, sources, places, {key: embedded_sidecar}
        )
        self.assertTrue(
            any("cannot embed citation metadata ('ref')" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(embedded_sidecar, embedded_record))

    def test_unreferenced_day_profile_override_rejects_stray_parameter_source(self):
        key, record, sidecar, sources, places = self._day_profile_fixture()
        record["parameter_provenance"]["parameters.heat.baset_cooling"] = {
            "source": "unreferenced",
            "method": "assumed",
        }
        sidecar["record_revision"] = canonical_revision(record)
        sidecar["assessment"]["evidence"][1]["parameter_paths"] = [
            "parameters.heat.baset_heating"
        ]
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        # Undocumented internal DayProfile override (missing scientific_note
        # and finding notes) must be rejected without inventing a publication.
        undoc_errors = check_provenance({key: record}, sources, places, {key: sidecar})
        self.assertTrue(
            any("omits internal override justification" in error for error in undoc_errors),
            undoc_errors,
        )
        self.assertFalse(signoff_eligible(sidecar, record))

        # scientific_note alone is still insufficient when supported findings
        # omit a note explaining the internal override.
        sidecar["assessment"]["scientific_note"] = (
            "baset_cooling is retained as an unreferenced internal assumption."
        )
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        self.assertTrue(
            any(
                "omits internal override justification" in error
                for error in check_provenance({key: record}, sources, places, {key: sidecar})
            )
        )
        self.assertFalse(signoff_eligible(sidecar, record))

        for scope in ("values", "source", "method"):
            sidecar["assessment"]["findings"][scope]["note"] = (
                "baset_cooling is an unreferenced internal assumption; "
                "no external publication is claimed for it."
            )
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        self.assertEqual(
            check_provenance({key: record}, sources, places, {key: sidecar}),
            [],
        )
        self.assertTrue(signoff_eligible(sidecar, record))

        # Pending source correction with complete parameter_source coverage on
        # the assumed override must still require internal override notes.
        pending = deepcopy(sidecar)
        pending["assessment"].pop("scientific_note", None)
        pending["assessment"]["evidence"][1]["parameter_paths"] = [
            "parameters.heat.baset_heating",
            "parameters.heat.baset_cooling",
        ]
        pending["assessment"]["findings"]["source"] = {
            "conclusion": "correction_required",
            "evidence_ids": ["fit-publication", "base-temp-publication"],
            "note": "Awaiting canonical source alignment.",
        }
        for scope in ("values", "method"):
            pending["assessment"]["findings"][scope].pop("note", None)
        pending["assessment"]["evidence_revision"] = evidence_revision(pending)
        pending_errors = check_provenance({key: record}, sources, places, {key: pending})
        self.assertTrue(
            any(
                "omits internal override justification" in error
                for error in pending_errors
            ),
            pending_errors,
        )

        # Adding a day-level parameter_source on the assumed profile must fail.
        stray = deepcopy(sidecar)
        stray["assessment"]["evidence"][1]["parameter_paths"].append(
            "parameters.heat.baset_cooling.working_day"
        )
        stray["assessment"]["evidence_revision"] = evidence_revision(stray)
        errors = check_provenance({key: record}, sources, places, {key: stray})
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(stray, record))

    def test_no_override_day_profile_rejects_conflicting_scoped_and_unscoped_sources(
        self,
    ):
        key, record, sidecar, sources, places = self._day_profile_fixture()
        record.pop("parameter_provenance")
        sidecar["record_revision"] = canonical_revision(record)
        sidecar["assessment"]["evidence"][0].pop("parameter_paths")
        sidecar["assessment"]["evidence"][1]["parameter_paths"] = [
            "parameters.heat.baset_heating.holiday"
        ]
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        errors = check_provenance({key: record}, sources, places, {key: sidecar})
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(sidecar, record))

        # Two contradictory unscoped parameter_source items must also fail.
        unscoped_conflict = deepcopy(sidecar)
        unscoped_conflict["assessment"]["evidence"][1].pop("parameter_paths")
        unscoped_conflict["assessment"]["evidence_revision"] = evidence_revision(
            unscoped_conflict
        )
        errors = check_provenance(
            {key: record}, sources, places, {key: unscoped_conflict}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(unscoped_conflict, record))

    def test_no_override_day_profile_accepts_complete_scoped_coverage(self):
        key, record, sidecar, sources, places = self._day_profile_fixture()
        record.pop("parameter_provenance")
        sidecar["record_revision"] = canonical_revision(record)
        sidecar["dependency_revisions"]["sources"].pop("otherpaper")
        for scope in ("values", "source", "method"):
            sidecar["assessment"]["findings"][scope]["evidence_ids"] = [
                "fit-publication"
            ]
        scope_variants = [
            ("ancestor", ["parameters.heat"]),
            (
                "profiles",
                [
                    "parameters.heat.qf_a",
                    "parameters.heat.baset_heating",
                    "parameters.heat.baset_cooling",
                ],
            ),
            (
                "day_leaves",
                [
                    "parameters.heat.qf_a.working_day",
                    "parameters.heat.qf_a.holiday",
                    "parameters.heat.baset_heating.working_day",
                    "parameters.heat.baset_heating.holiday",
                    "parameters.heat.baset_cooling.working_day",
                    "parameters.heat.baset_cooling.holiday",
                ],
            ),
        ]
        for label, paths in scope_variants:
            with self.subTest(scope=label):
                candidate = deepcopy(sidecar)
                candidate["assessment"]["evidence"] = [
                    {
                        "id": "fit-publication",
                        "source": "paper1999",
                        "role": "parameter_source",
                        "parameter_paths": paths,
                        "locators": [{"kind": "table", "label": "Table 3"}],
                    }
                ]
                candidate["assessment"]["evidence_revision"] = evidence_revision(
                    candidate
                )
                self.assertEqual(
                    check_provenance(
                        {key: record}, sources, places, {key: candidate}
                    ),
                    [],
                )
                self.assertTrue(signoff_eligible(candidate, record))

        # Incomplete scoped coverage (omitting baset_cooling) still fails.
        incomplete = deepcopy(sidecar)
        incomplete["assessment"]["evidence"] = [
            {
                "id": "fit-publication",
                "source": "paper1999",
                "role": "parameter_source",
                "parameter_paths": [
                    "parameters.heat.qf_a",
                    "parameters.heat.baset_heating",
                ],
                "locators": [{"kind": "table", "label": "Table 3"}],
            }
        ]
        incomplete["assessment"]["evidence_revision"] = evidence_revision(
            incomplete
        )
        errors = check_provenance(
            {key: record}, sources, places, {key: incomplete}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(incomplete, record))

        # A record with no exportable citation units (such as an HourlyProfile)
        # still requires an unscoped parameter_source matching record.source.
        hourly_key = "records/profiles/energy-use/kyoto--paper1999"
        hourly_record = {
            "record": hourly_key,
            "schema_version": "2026.5",
            "target": "profile.energy-use",
            "name": "Kyoto hourly profile",
            "place": "kyoto",
            "representativeness": "site",
            "source": "paper1999",
            "method": "literature",
            "parameters": {
                "working_day": {1: 0.5, 2: 0.5},
                "holiday": {1: 0.4, 2: 0.4},
            },
        }
        hourly_sidecar = deepcopy(sidecar)
        hourly_sidecar["provenance_record"] = hourly_key
        hourly_sidecar["record_revision"] = canonical_revision(hourly_record)
        hourly_sidecar["assessment"]["method"] = "literature"
        # Both partial and complete scoped-only coverage must be rejected on an
        # hourly-only record with no scalar DayProfiles or overrides (preserving
        # origin/main's unscoped parameter_source requirement).
        for scoped_paths in (
            ["parameters.working_day"],
            ["parameters.working_day", "parameters.holiday"],
        ):
            with self.subTest(scoped_paths=scoped_paths):
                scoped_hourly = deepcopy(hourly_sidecar)
                scoped_hourly["assessment"]["evidence"] = [
                    {
                        "id": "fit-publication",
                        "source": "paper1999",
                        "role": "parameter_source",
                        "parameter_paths": scoped_paths,
                        "locators": [{"kind": "table", "label": "Table 3"}],
                    }
                ]
                scoped_hourly["assessment"]["evidence_revision"] = evidence_revision(
                    scoped_hourly
                )
                errors = check_provenance(
                    {hourly_key: hourly_record},
                    sources,
                    places,
                    {hourly_key: scoped_hourly},
                )
                self.assertTrue(
                    any("parameter_source does not match" in error for error in errors),
                    errors,
                )
                self.assertFalse(signoff_eligible(scoped_hourly, hourly_record))

    def test_new_compilation_record_cannot_use_legacy_day_profile_exception(self):
        key, record, sidecar, sources, places = self._day_profile_fixture()
        record["parameters"]["co2"] = {"minqfmetab": 75}
        record["parameter_provenance"] = {
            "parameters.co2.minqfmetab": {
                "source": "otherpaper",
                "method": "literature",
            }
        }
        sidecar["record_revision"] = canonical_revision(record)
        sidecar["assessment"]["evidence"] = [
            {
                "id": "compilation-row",
                "source": "paper1999",
                "role": "compilation",
                "locators": [{"kind": "table", "label": "Table 1"}],
            },
            {
                "id": "scalar-override",
                "source": "otherpaper",
                "role": "parameter_source",
                "parameter_paths": ["parameters.co2.minqfmetab"],
                "locators": [{"kind": "table", "label": "Table 2"}],
            },
        ]
        for scope in ("name", "target", "place", "representativeness", "identity"):
            sidecar["assessment"]["findings"][scope]["evidence_ids"] = [
                "compilation-row"
            ]
        for scope in ("values", "source", "method"):
            sidecar["assessment"]["findings"][scope]["evidence_ids"] = [
                "compilation-row",
                "scalar-override",
            ]
        sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
        errors = check_provenance({key: record}, sources, places, {key: sidecar})
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(sidecar, record))

    def test_existing_mixed_source_anthropogenic_sidecars_remain_compatible(self):
        records, sources, places = load_all()
        sidecars, load_errors = load_provenance_sidecars()
        self.assertEqual(load_errors, [])

        for key in (
            "records/anthropogenic/london--unreferenced",
            "records/anthropogenic/swindon--ward2013",
        ):
            with self.subTest(record=key):
                self.assertEqual(
                    check_provenance(
                        records, sources, places, {key: sidecars[key]}
                    ),
                    [],
                )
                self.assertTrue(signoff_eligible(sidecars[key], records[key]))

        # On legacy mixed-source compilation records, partial day coverage,
        # complete coverage removal, wholesale source substitution, and
        # conflicting day-level sources must all fail alignment.
        swindon_key = "records/anthropogenic/swindon--ward2013"
        partial_swindon = deepcopy(sidecars[swindon_key])
        for item in partial_swindon["assessment"]["evidence"]:
            if item["id"] == "ward-qf-fit":
                item["parameter_paths"].remove("parameters.heat.qf_a.holiday")
        partial_swindon["assessment"]["evidence_revision"] = evidence_revision(
            partial_swindon
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: partial_swindon}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(partial_swindon, records[swindon_key])
        )

        # Complete removal of both qf_a day scopes must also fail.
        uncovered_swindon = deepcopy(sidecars[swindon_key])
        for item in uncovered_swindon["assessment"]["evidence"]:
            if item["id"] == "ward-qf-fit":
                item["parameter_paths"].remove("parameters.heat.qf_a.working_day")
                item["parameter_paths"].remove("parameters.heat.qf_a.holiday")
        uncovered_swindon["assessment"]["evidence_revision"] = evidence_revision(
            uncovered_swindon
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: uncovered_swindon}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(uncovered_swindon, records[swindon_key])
        )

        # Wholesale substitution of ward-qf-fit source must also fail.
        substituted_swindon = deepcopy(sidecars[swindon_key])
        for item in substituted_swindon["assessment"]["evidence"]:
            if item["id"] == "ward-qf-fit":
                item["source"] = "sailor2004"
        substituted_swindon["dependency_revisions"]["sources"].pop("ward2016")
        substituted_swindon["assessment"]["evidence_revision"] = evidence_revision(
            substituted_swindon
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: substituted_swindon}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(substituted_swindon, records[swindon_key])
        )

        conflict_swindon = deepcopy(sidecars[swindon_key])
        for item in conflict_swindon["assessment"]["evidence"]:
            if item["id"] == "ward-qf-fit":
                item["parameter_paths"].remove("parameters.heat.qf_a.holiday")
            if item["id"] == "ward-vehicles":
                item["parameter_paths"].append("parameters.heat.qf_a.holiday")
        conflict_swindon["assessment"]["evidence_revision"] = evidence_revision(
            conflict_swindon
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: conflict_swindon}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(conflict_swindon, records[swindon_key])
        )

        # Coordinated sidecar role-change + source-substitution cannot bypass
        # the canonical revision pin on either legacy record.
        bypass_swindon = deepcopy(sidecars[swindon_key])
        for item in bypass_swindon["assessment"]["evidence"]:
            if item["id"] == "release-code-551":
                item["role"] = "parameter_source"
                item["parameter_paths"] = [
                    "parameters.heat.qf_a",
                    "parameters.heat.qf_b",
                    "parameters.heat.qf_c",
                    "parameters.co2.fcef_v_kgkm",
                ]
            elif item["id"] in {"ward-qf-fit", "ward-vehicles"}:
                item["role"] = "validation"
        bypass_swindon["assessment"]["evidence_revision"] = evidence_revision(
            bypass_swindon
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: bypass_swindon}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(bypass_swindon, records[swindon_key])
        )

        # Removing the unscoped compilation or combining role-change +
        # source-substitution on London must fail while canonical revision is
        # unchanged.
        london_key = "records/anthropogenic/london--unreferenced"
        bypass_london = deepcopy(sidecars[london_key])
        for item in bypass_london["assessment"]["evidence"]:
            if item["id"] == "release-code-11":
                item["role"] = "parameter_source"
                item["parameter_paths"] = [
                    "parameters.heat.qf_a",
                    "parameters.heat.qf_b",
                    "parameters.heat.qf_c",
                    "parameters.co2.fcef_v_kgkm",
                ]
            elif item["id"] == "jarvi-vancouver-heat":
                item["role"] = "validation"
        bypass_london["assessment"]["evidence_revision"] = evidence_revision(
            bypass_london
        )
        errors = check_provenance(
            records, sources, places, {london_key: bypass_london}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(bypass_london, records[london_key])
        )

        no_comp_london = deepcopy(sidecars[london_key])
        no_comp_london["assessment"]["evidence"] = [
            item
            for item in no_comp_london["assessment"]["evidence"]
            if item["id"] != "release-code-11"
        ]
        for finding in no_comp_london["assessment"]["findings"].values():
            if "evidence_ids" in finding:
                finding["evidence_ids"] = [
                    eid
                    for eid in finding["evidence_ids"]
                    if eid != "release-code-11"
                ]
        no_comp_london["assessment"]["evidence_revision"] = evidence_revision(
            no_comp_london
        )
        errors = check_provenance(
            records, sources, places, {london_key: no_comp_london}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(no_comp_london, records[london_key])
        )

        # Unlinked evidence on legacy records (omitting pinned parameter_source
        # or compilation evidence from a supported finding while keeping it in
        # assessment.evidence) must also fail.
        unlinked_swindon = deepcopy(sidecars[swindon_key])
        unlinked_swindon["assessment"]["findings"]["source"]["evidence_ids"] = [
            eid
            for eid in unlinked_swindon["assessment"]["findings"]["source"][
                "evidence_ids"
            ]
            if eid != "ward-qf-fit"
        ]
        unlinked_swindon["assessment"]["evidence_revision"] = evidence_revision(
            unlinked_swindon
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: unlinked_swindon}
        )
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(unlinked_swindon, records[swindon_key])
        )

        # Disconnecting Swindon's required unscoped compilation from supported
        # findings (while keeping it in assessment.evidence) must also fail.
        unlinked_swindon_comp = deepcopy(sidecars[swindon_key])
        for scope in ("source", "values", "method"):
            unlinked_swindon_comp["assessment"]["findings"][scope][
                "evidence_ids"
            ] = [
                eid
                for eid in unlinked_swindon_comp["assessment"]["findings"][
                    scope
                ]["evidence_ids"]
                if eid != "release-code-551"
            ]
        unlinked_swindon_comp["assessment"]["evidence_revision"] = (
            evidence_revision(unlinked_swindon_comp)
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: unlinked_swindon_comp}
        )
        for scope in ("source", "values", "method"):
            self.assertTrue(
                any(
                    f"supported {scope} finding does not cite" in error
                    for error in errors
                ),
                errors,
            )
        self.assertFalse(
            signoff_eligible(unlinked_swindon_comp, records[swindon_key])
        )

        # Same-source compilation substitution (e.g. replacing release-code-11
        # with a compilation carrying only the later 0.285 point-source
        # locator, or dropping the original supporting locator) must fail.
        sub_london_comp = deepcopy(sidecars[london_key])
        for item in sub_london_comp["assessment"]["evidence"]:
            if item["id"] == "release-code-11":
                item["locators"] = [item["locators"][1]]
        sub_london_comp["assessment"]["evidence_revision"] = evidence_revision(
            sub_london_comp
        )
        errors = check_provenance(
            records, sources, places, {london_key: sub_london_comp}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(sub_london_comp, records[london_key])
        )

        # Substituting a different compilation id with the same source key
        # also fails on Swindon.
        sub_swindon_comp = deepcopy(sidecars[swindon_key])
        for item in sub_swindon_comp["assessment"]["evidence"]:
            if item["id"] == "release-code-551":
                item["id"] = "release-code-551-alt"
                item["locators"] = [item["locators"][1]]
        for finding in sub_swindon_comp["assessment"]["findings"].values():
            if "evidence_ids" in finding:
                finding["evidence_ids"] = [
                    "release-code-551-alt" if eid == "release-code-551" else eid
                    for eid in finding["evidence_ids"]
                ]
        sub_swindon_comp["assessment"]["evidence_revision"] = evidence_revision(
            sub_swindon_comp
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: sub_swindon_comp}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(sub_swindon_comp, records[swindon_key])
        )

        # Same-source locator substitution on legacy day-level evidence (e.g.
        # replacing Swindon's Appendix A1 ward-vehicles locators with Appendix
        # A3 ward-metabolism locators while keeping id/source/paths) must fail.
        sub_swindon_loc = deepcopy(sidecars[swindon_key])
        metab_locators = next(
            item["locators"]
            for item in sub_swindon_loc["assessment"]["evidence"]
            if item["id"] == "ward-metabolism"
        )
        for item in sub_swindon_loc["assessment"]["evidence"]:
            if item["id"] == "ward-vehicles":
                item["locators"] = deepcopy(metab_locators)
        sub_swindon_loc["assessment"]["evidence_revision"] = evidence_revision(
            sub_swindon_loc
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: sub_swindon_loc}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(sub_swindon_loc, records[swindon_key])
        )

        # Same-source locator substitution, removal, and values-finding
        # disconnection on Swindon's pinned precision evidence
        # (release-code-551-precision) must all fail.
        sub_swindon_prec = deepcopy(sidecars[swindon_key])
        for item in sub_swindon_prec["assessment"]["evidence"]:
            if item["id"] == "release-code-551-precision":
                item["locators"][0]["label"] = "SUEWS_AnthropogenicHeat.txt, alt"
        sub_swindon_prec["assessment"]["evidence_revision"] = evidence_revision(
            sub_swindon_prec
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: sub_swindon_prec}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("supported values finding does not cite" in error for error in errors),
            errors,
        )

        self.assertFalse(
            signoff_eligible(sub_swindon_prec, records[swindon_key])
        )

        removed_swindon_prec = deepcopy(sidecars[swindon_key])
        removed_swindon_prec["assessment"]["evidence"] = [
            item
            for item in removed_swindon_prec["assessment"]["evidence"]
            if item["id"] != "release-code-551-precision"
        ]
        for finding in removed_swindon_prec["assessment"]["findings"].values():
            if "evidence_ids" in finding:
                finding["evidence_ids"] = [
                    eid
                    for eid in finding["evidence_ids"]
                    if eid != "release-code-551-precision"
                ]
        removed_swindon_prec["dependency_revisions"]["sources"].pop(
            "umep-dev2016a", None
        )
        removed_swindon_prec["assessment"]["evidence_revision"] = (
            evidence_revision(removed_swindon_prec)
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: removed_swindon_prec}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("supported values finding does not cite" in error for error in errors),
            errors,
        )

        self.assertFalse(
            signoff_eligible(removed_swindon_prec, records[swindon_key])
        )

        unlinked_swindon_prec = deepcopy(sidecars[swindon_key])
        unlinked_swindon_prec["assessment"]["findings"]["values"][
            "evidence_ids"
        ] = [
            eid
            for eid in unlinked_swindon_prec["assessment"]["findings"]["values"][
                "evidence_ids"
            ]
            if eid != "release-code-551-precision"
        ]
        unlinked_swindon_prec["assessment"]["evidence_revision"] = (
            evidence_revision(unlinked_swindon_prec)
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: unlinked_swindon_prec}
        )
        self.assertTrue(
            any("supported values finding does not cite" in error for error in errors),
            errors,
        )

        self.assertFalse(
            signoff_eligible(unlinked_swindon_prec, records[swindon_key])
        )

        # Even when Swindon's source finding is marked correction_required,
        # altering release-code-551-precision or ward-qf-fit locators while
        # keeping values/method supported — or marking values unresolved while
        # tampering with release-code-551-precision — must still fail.
        corr_swindon_prec = deepcopy(sub_swindon_prec)
        corr_swindon_prec["assessment"]["findings"]["source"]["conclusion"] = (
            "correction_required"
        )
        corr_swindon_prec["assessment"]["evidence_revision"] = (
            evidence_revision(corr_swindon_prec)
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: corr_swindon_prec}
        )
        self.assertTrue(
            any("supported values finding does not cite" in error for error in errors),
            errors,
        )


        corr_swindon_qf = deepcopy(sidecars[swindon_key])
        corr_swindon_qf["assessment"]["findings"]["source"]["conclusion"] = (
            "correction_required"
        )
        for item in corr_swindon_qf["assessment"]["evidence"]:
            if item["id"] == "ward-qf-fit":
                item["locators"][0]["label"] = "Section 4.3, alt"
        corr_swindon_qf["assessment"]["evidence_revision"] = (
            evidence_revision(corr_swindon_qf)
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: corr_swindon_qf}
        )
        self.assertTrue(
            any("does not match pinned legacy evidence" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("supported values finding does not cite" in error for error in errors),
            errors,
        )


        unres_swindon_prec = deepcopy(sub_swindon_prec)
        unres_swindon_prec["assessment"]["status"] = "unresolved"
        unres_swindon_prec["assessment"].pop("method")
        unres_swindon_prec["assessment"]["scientific_note"] = (
            "Unresolved pending precision verification."
        )
        unres_swindon_prec["assessment"]["findings"]["source"]["conclusion"] = (
            "correction_required"
        )
        unres_swindon_prec["assessment"]["findings"]["values"] = {
            "conclusion": "unresolved",
            "note": "Pending precision check.",
        }
        unres_swindon_prec["assessment"]["evidence_revision"] = (
            evidence_revision(unres_swindon_prec)
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: unres_swindon_prec}
        )
        self.assertTrue(
            any(
                "requires pinned values compilation evidence" in error
                for error in errors
            ),
            errors,
        )

        # Tampering with Swindon's pinned legacy parameter_source locators
        # must fail even when assessment.method is omitted and source/values/
        # method are all marked unresolved.
        unresolved_swindon = deepcopy(sidecars[swindon_key])
        unresolved_swindon["assessment"]["status"] = "unresolved"
        unresolved_swindon["assessment"].pop("method")
        unresolved_swindon["assessment"]["scientific_note"] = (
            "Unresolved pending independent locator confirmation."
        )
        for scope in ("source", "values", "method"):
            unresolved_swindon["assessment"]["findings"][scope] = {
                "conclusion": "unresolved",
                "note": "Pending verification.",
            }
        for item in unresolved_swindon["assessment"]["evidence"]:
            if item["id"] == "ward-qf-fit":
                item["locators"][0]["label"] = "Section 4.3, alt"
        unresolved_swindon["assessment"]["evidence_revision"] = (
            evidence_revision(unresolved_swindon)
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: unresolved_swindon}
        )
        self.assertTrue(
            any("does not match pinned legacy evidence" in error for error in errors),
            errors,
        )

        # Changing ward-qf-fit from parameter_source to validation and altering
        # its locator on an unresolved Swindon sidecar (omitting method) must
        # also fail because the legacy exception pins every required legacy
        # parameter_source item whenever any legacy item is present.
        role_swindon = deepcopy(unresolved_swindon)
        for item in role_swindon["assessment"]["evidence"]:
            if item["id"] == "ward-qf-fit":
                item["role"] = "validation"
        role_swindon["assessment"]["evidence_revision"] = evidence_revision(
            role_swindon
        )
        errors = check_provenance(
            records, sources, places, {swindon_key: role_swindon}
        )
        self.assertTrue(
            any(
                "requires pinned parameter_source evidence 'ward-qf-fit'" in error
                for error in errors
            ),
            errors,
        )

        # Partial whole-profile coverage (covering only qf_a and omitting qf_b/
        # qf_c) with assessment.method omitted and source/values/method all
        # marked unresolved must fail check_provenance.
        partial_whole_dp = deepcopy(sidecars["records/anthropogenic/london--ward2016"])
        partial_whole_dp["assessment"]["status"] = "unresolved"
        partial_whole_dp["assessment"].pop("method", None)
        partial_whole_dp["assessment"]["scientific_note"] = (
            "Unresolved pending verification of remaining coefficients."
        )
        for scope in ("source", "values", "method"):
            partial_whole_dp["assessment"]["findings"][scope] = {
                "conclusion": "unresolved",
                "note": "Pending verification.",
            }
        partial_whole_dp["assessment"]["evidence"] = [
            {
                "id": "partial-qfa",
                "source": "ward2016",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.qf_a"],
                "locators": [{"kind": "table", "label": "Table 3"}],
            }
        ]
        for finding in partial_whole_dp["assessment"]["findings"].values():
            if "evidence_ids" in finding:
                finding["evidence_ids"] = ["partial-qfa"]
        partial_whole_dp["dependency_revisions"]["sources"] = {
            "ward2016": canonical_revision(sources["ward2016"])
        }
        partial_whole_dp["assessment"]["evidence_revision"] = evidence_revision(
            partial_whole_dp
        )
        errors = check_provenance(
            records,
            sources,
            places,
            {"records/anthropogenic/london--ward2016": partial_whole_dp},
        )
        self.assertTrue(
            any("incomplete parameter_source coverage" in error for error in errors),
            errors,
        )

        # An unresolved London assessment retaining only the intact pinned
        # release-code-11 compilation item (with zero parameter_source items
        # and no assessment.method) must remain valid — while tampering with
        # release-code-11's locator still fails.
        london_zero_ps = deepcopy(sidecars[london_key])
        london_zero_ps["assessment"]["status"] = "unresolved"
        london_zero_ps["assessment"].pop("method")
        london_zero_ps["assessment"]["scientific_note"] = (
            "Unresolved pending primary parameter_source confirmation."
        )
        london_zero_ps["assessment"]["evidence"] = [
            item
            for item in london_zero_ps["assessment"]["evidence"]
            if item["id"] == "release-code-11"
        ]
        for scope, finding in london_zero_ps["assessment"]["findings"].items():
            if scope in ("source", "values", "method"):
                london_zero_ps["assessment"]["findings"][scope] = {
                    "conclusion": "unresolved",
                    "note": "Pending primary parameter_source review.",
                }
            elif "evidence_ids" in finding:
                finding["evidence_ids"] = ["release-code-11"]
        london_zero_ps["dependency_revisions"]["sources"] = {
            k: v
            for k, v in london_zero_ps["dependency_revisions"]["sources"].items()
            if k
            in {
                "umep-dev2019a-anthropogenic-emission-table",
                "jarvi2019",
                "sailor2004",
                "ward2013",
            }
        }
        london_zero_ps["assessment"]["evidence_revision"] = evidence_revision(
            london_zero_ps
        )
        self.assertEqual(
            check_provenance(
                records, sources, places, {london_key: london_zero_ps}
            ),
            [],
        )
        # Retaining assessment.method on the same zero-parameter_source
        # unresolved assessment must also pass cleanly (while staying
        # ineligible for sign-off).
        london_zero_ps_method = deepcopy(london_zero_ps)
        london_zero_ps_method["assessment"]["method"] = "literature"
        london_zero_ps_method["assessment"]["evidence_revision"] = (
            evidence_revision(london_zero_ps_method)
        )
        self.assertEqual(
            check_provenance(
                records, sources, places, {london_key: london_zero_ps_method}
            ),
            [],
        )
        self.assertFalse(
            signoff_eligible(london_zero_ps_method, records[london_key])
        )
        # A source_inaccessible/unresolved assessment with zero
        # parameter_source items, retained method, inaccessible/unresolved
        # source & values findings, and a supported method finding citing
        # compilation evidence must also pass check_provenance (while staying
        # ineligible for sign-off).
        london_zero_ps_method_sup = deepcopy(london_zero_ps_method)
        london_zero_ps_method_sup["assessment"]["findings"]["method"] = {
            "conclusion": "supported",
            "evidence_ids": ["release-code-11"],
            "note": "Compilation documents the method while primary source remains unresolved.",
        }
        london_zero_ps_method_sup["assessment"]["evidence_revision"] = (
            evidence_revision(london_zero_ps_method_sup)
        )
        self.assertEqual(
            check_provenance(
                records, sources, places, {london_key: london_zero_ps_method_sup}
            ),
            [],
        )
        self.assertFalse(
            signoff_eligible(london_zero_ps_method_sup, records[london_key])
        )
        london_zero_ps_tampered = deepcopy(london_zero_ps)
        london_zero_ps_tampered["assessment"]["evidence"][0]["locators"] = [
            london_zero_ps_tampered["assessment"]["evidence"][0]["locators"][1]
        ]
        london_zero_ps_tampered["assessment"]["evidence_revision"] = (
            evidence_revision(london_zero_ps_tampered)
        )
        errors = check_provenance(
            records, sources, places, {london_key: london_zero_ps_tampered}
        )
        self.assertTrue(
            any("requires pinned compilation evidence" in error for error in errors),
            errors,
        )

        # Same-source locator tampering on London's jarvi-vancouver-heat item
        # must also fail.
        sub_london_loc = deepcopy(sidecars[london_key])
        for item in sub_london_loc["assessment"]["evidence"]:
            if item["id"] == "jarvi-vancouver-heat":
                item["locators"] = [item["locators"][1]]
        sub_london_loc["assessment"]["evidence_revision"] = evidence_revision(
            sub_london_loc
        )
        errors = check_provenance(
            records, sources, places, {london_key: sub_london_loc}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(sub_london_loc, records[london_key])
        )

        # Omitting assessment.method on a non-agent_assessed record (such as a
        # source_inaccessible Xie entry) must not bypass supported-finding
        # DayProfile coverage checks or assessment-wide conflict checks, even
        # when all three of source/values/method remain source_inaccessible or
        # unresolved.
        manchester_key = "records/anthropogenic/manchester--xie2024"
        self.assertEqual(
            check_provenance(
                records, sources, places, {manchester_key: sidecars[manchester_key]}
            ),
            [],
        )
        inaccessible_supported = deepcopy(sidecars[manchester_key])
        self.assertNotIn("method", inaccessible_supported["assessment"])
        inaccessible_supported["assessment"]["findings"]["source"][
            "conclusion"
        ] = "supported"
        inaccessible_supported["assessment"]["evidence_revision"] = (
            evidence_revision(inaccessible_supported)
        )
        errors = check_provenance(
            records, sources, places, {manchester_key: inaccessible_supported}
        )
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )

        inaccessible_contradiction = deepcopy(sidecars[manchester_key])
        inaccessible_contradiction["dependency_revisions"]["sources"][
            "ward2016"
        ] = canonical_revision(sources["ward2016"])
        inaccessible_contradiction["assessment"]["evidence"].extend(
            [
                {
                    "id": "xie-wd",
                    "source": "xie2024",
                    "role": "parameter_source",
                    "parameter_paths": ["parameters.heat.qf_a.working_day"],
                    "locators": [{"kind": "table", "label": "Table 1"}],
                },
                {
                    "id": "ward-hol",
                    "source": "ward2016",
                    "role": "parameter_source",
                    "parameter_paths": ["parameters.heat.qf_a.holiday"],
                    "locators": [{"kind": "table", "label": "Table 3"}],
                },
            ]
        )
        inaccessible_contradiction["assessment"]["evidence_revision"] = (
            evidence_revision(inaccessible_contradiction)
        )
        errors = check_provenance(
            records, sources, places, {manchester_key: inaccessible_contradiction}
        )
        self.assertTrue(
            any("contradictory parameter_source evidence" in error for error in errors),
            errors,
        )

        inaccessible_wrong_source = deepcopy(sidecars[manchester_key])
        inaccessible_wrong_source["dependency_revisions"]["sources"][
            "ward2016"
        ] = canonical_revision(sources["ward2016"])
        inaccessible_wrong_source["assessment"]["evidence"].append(
            {
                "id": "ward-conflict",
                "source": "ward2016",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.qf_a"],
                "locators": [{"kind": "table", "label": "Table 3"}],
            }
        )
        inaccessible_wrong_source["assessment"]["evidence_revision"] = (
            evidence_revision(inaccessible_wrong_source)
        )
        errors = check_provenance(
            records, sources, places, {manchester_key: inaccessible_wrong_source}
        )
        self.assertTrue(
            any("conflicts with canonical source" in error for error in errors),
            errors,
        )

        # Schema-valid unresolved assessment omitting method: passes cleanly
        # before adding an uncited conflicting parameter_source, then fails
        # once the conflict is introduced.
        key_c, rec_c, sc_c, srcs_c, pls_c = self._day_profile_fixture()
        rec_c.pop("parameter_provenance")
        sc_c["record_revision"] = canonical_revision(rec_c)
        sc_c["dependency_revisions"]["sources"].pop("otherpaper")
        sc_c["assessment"]["status"] = "unresolved"
        sc_c["assessment"].pop("method")
        sc_c["assessment"]["scientific_note"] = (
            "Unresolved pending independent confirmation of place scope."
        )
        sc_c["assessment"]["evidence"] = [
            {
                "id": "fit-publication",
                "source": "paper1999",
                "role": "parameter_source",
                "locators": [{"kind": "table", "label": "Table 3"}],
            }
        ]
        for scope in ("name", "target", "values", "source", "representativeness", "method", "identity"):
            sc_c["assessment"]["findings"][scope]["evidence_ids"] = [
                "fit-publication"
            ]
        sc_c["assessment"]["findings"]["place"] = {
            "conclusion": "unresolved",
            "note": "Site boundary remains under confirmation.",
        }
        sc_c["assessment"]["evidence_revision"] = evidence_revision(sc_c)
        self.assertEqual(
            check_provenance({key_c: rec_c}, srcs_c, pls_c, {key_c: sc_c}),
            [],
        )

        sc_c["dependency_revisions"]["sources"]["otherpaper"] = canonical_revision(
            srcs_c["otherpaper"]
        )
        sc_c["assessment"]["evidence"].append(
            {
                "id": "uncited-conflict",
                "source": "otherpaper",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.baset_heating.holiday"],
                "locators": [{"kind": "table", "label": "Table 2b"}],
            }
        )
        sc_c["assessment"]["evidence_revision"] = evidence_revision(sc_c)
        errors = check_provenance({key_c: rec_c}, srcs_c, pls_c, {key_c: sc_c})
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )

        # Omitting assessment.method must also reject stray parameter_source
        # entries on unreferenced DayProfiles (both mixed and wholly internal).
        key_m, rec_m, sc_m, srcs_m, pls_m = self._day_profile_fixture()
        rec_m["parameter_provenance"]["parameters.heat.baset_cooling"] = {
            "source": "unreferenced",
            "method": "assumed",
        }
        sc_m["record_revision"] = canonical_revision(rec_m)
        sc_m["assessment"]["status"] = "unresolved"
        sc_m["assessment"].pop("method")
        sc_m["assessment"]["scientific_note"] = (
            "Unresolved pending independent confirmation of place scope."
        )
        sc_m["assessment"]["evidence"][1]["parameter_paths"] = [
            "parameters.heat.baset_heating"
        ]
        sc_m["assessment"]["findings"]["place"] = {
            "conclusion": "unresolved",
            "note": "Site boundary remains under confirmation.",
        }
        for scope in ("values", "source", "method"):
            sc_m["assessment"]["findings"][scope]["note"] = (
                "baset_cooling is retained as an unreferenced internal assumption."
            )
        sc_m["assessment"]["evidence_revision"] = evidence_revision(sc_m)
        self.assertEqual(
            check_provenance({key_m: rec_m}, srcs_m, pls_m, {key_m: sc_m}),
            [],
        )
        sc_m_clean = deepcopy(sc_m)
        sc_m["assessment"]["evidence"][1]["parameter_paths"].append(
            "parameters.heat.baset_cooling.working_day"
        )
        sc_m["assessment"]["evidence_revision"] = evidence_revision(sc_m)
        errors = check_provenance({key_m: rec_m}, srcs_m, pls_m, {key_m: sc_m})
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )

        # Changing an unreferenced DayProfile override from an internal method
        # ('assumed') to an external method ('fitted') while omitting
        # assessment.method and carrying ZERO covering evidence must fail —
        # both when findings are supported and when source/values/method are
        # all marked unresolved.
        rec_m_ext = deepcopy(rec_m)
        rec_m_ext["parameter_provenance"]["parameters.heat.baset_cooling"] = {
            "source": "unreferenced",
            "method": "fitted",
        }
        sc_m_ext = deepcopy(sc_m_clean)
        sc_m_ext["record_revision"] = canonical_revision(rec_m_ext)
        errors = check_provenance(
            {key_m: rec_m_ext}, srcs_m, pls_m, {key_m: sc_m_ext}
        )
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("cannot use external method" in error for error in errors),
            errors,
        )

        sc_m_ext_unresolved = deepcopy(sc_m_ext)
        for scope in ("source", "values", "method"):
            sc_m_ext_unresolved["assessment"]["findings"][scope] = {
                "conclusion": "unresolved",
                "note": "Pending verification.",
            }
        sc_m_ext_unresolved["assessment"]["evidence_revision"] = (
            evidence_revision(sc_m_ext_unresolved)
        )
        errors = check_provenance(
            {key_m: rec_m_ext}, srcs_m, pls_m, {key_m: sc_m_ext_unresolved}
        )
        self.assertTrue(
            any("cannot use external method" in error for error in errors),
            errors,
        )

        # Legitimate evidence-first source-correction workflow: a publication
        # establishes both day values of a DayProfile while the canonical
        # record still points elsewhere (no parameter_provenance yet). Marking
        # source as correction_required while values/method are supported must
        # pass check_provenance (and stay ineligible for sign-off), whereas
        # unlinking that evidence or omitting holiday coverage still fails.
        key_corr, rec_corr, sc_corr, srcs_corr, pls_corr = self._day_profile_fixture()
        rec_corr.pop("parameter_provenance")
        sc_corr["record_revision"] = canonical_revision(rec_corr)
        sc_corr["assessment"]["findings"]["source"] = {
            "conclusion": "correction_required",
            "evidence_ids": ["fit-publication", "base-temp-publication"],
            "note": "Add parameter_provenance overrides for baset_heating and baset_cooling.",
        }
        sc_corr["assessment"]["evidence_revision"] = evidence_revision(sc_corr)
        self.assertEqual(
            check_provenance({key_corr: rec_corr}, srcs_corr, pls_corr, {key_corr: sc_corr}),
            [],
        )
        self.assertFalse(signoff_eligible(sc_corr, rec_corr))

        sc_corr_unlinked = deepcopy(sc_corr)
        sc_corr_unlinked["assessment"]["findings"]["values"]["evidence_ids"] = [
            "fit-publication"
        ]
        sc_corr_unlinked["assessment"]["evidence_revision"] = evidence_revision(
            sc_corr_unlinked
        )
        errors = check_provenance(
            {key_corr: rec_corr}, srcs_corr, pls_corr, {key_corr: sc_corr_unlinked}
        )
        self.assertTrue(
            any("supported values finding does not cite" in error for error in errors),
            errors,
        )


        # Wholly internal (unreferenced) record omitting method with a stray
        # parameter_source on a DayProfile must also fail — both when
        # findings are supported and when source/values/method are all
        # unresolved.
        rec_u = deepcopy(rec_m)
        rec_u["source"] = "unreferenced"
        rec_u["method"] = "assumed"
        rec_u.pop("parameter_provenance")
        sc_u = deepcopy(sc_m)
        sc_u["record_revision"] = canonical_revision(rec_u)
        sc_u["dependency_revisions"]["sources"] = {}
        sc_u["assessment"]["evidence"] = []
        for finding in sc_u["assessment"]["findings"].values():
            finding.pop("evidence_ids", None)
            finding.setdefault(
                "note", "Internal assumption retained without external source."
            )
        sc_u["assessment"]["evidence_revision"] = evidence_revision(sc_u)
        self.assertEqual(
            check_provenance({key_m: rec_u}, srcs_m, pls_m, {key_m: sc_u}),
            [],
        )
        sc_u_unresolved = deepcopy(sc_u)
        for scope in ("source", "values", "method"):
            sc_u_unresolved["assessment"]["findings"][scope] = {
                "conclusion": "unresolved",
                "note": "Pending review.",
            }
        sc_u_unresolved["assessment"]["evidence_revision"] = evidence_revision(
            sc_u_unresolved
        )
        self.assertEqual(
            check_provenance({key_m: rec_u}, srcs_m, pls_m, {key_m: sc_u_unresolved}),
            [],
        )
        sc_u["dependency_revisions"]["sources"]["otherpaper"] = canonical_revision(
            srcs_m["otherpaper"]
        )
        sc_u["assessment"]["evidence"] = [
            {
                "id": "stray-source",
                "source": "otherpaper",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.qf_a.working_day"],
                "locators": [{"kind": "table", "label": "Table 2b"}],
            }
        ]
        sc_u["assessment"]["evidence_revision"] = evidence_revision(sc_u)
        errors = check_provenance({key_m: rec_u}, srcs_m, pls_m, {key_m: sc_u})
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("stray parameter_source evidence" in error for error in errors),
            errors,
        )

        sc_u_unresolved["dependency_revisions"]["sources"]["otherpaper"] = (
            canonical_revision(srcs_m["otherpaper"])
        )
        sc_u_unresolved["assessment"]["evidence"] = deepcopy(
            sc_u["assessment"]["evidence"]
        )
        sc_u_unresolved["assessment"]["evidence_revision"] = evidence_revision(
            sc_u_unresolved
        )
        errors = check_provenance(
            {key_m: rec_u}, srcs_m, pls_m, {key_m: sc_u_unresolved}
        )
        self.assertTrue(
            any("stray parameter_source evidence" in error for error in errors),
            errors,
        )

        # Invalid day-leaf parameter_provenance overrides and profile-level
        # source_bounds must fail check_provenance and signoff_eligible even
        # when revisions are refreshed and evidence otherwise matches.
        key_bad, rec_bad, sc_bad, srcs_bad, pls_bad = self._day_profile_fixture()
        rec_day_leaf = deepcopy(rec_bad)
        rec_day_leaf["parameter_provenance"][
            "parameters.heat.qf_a.working_day"
        ] = {"source": "otherpaper", "method": "literature"}
        sc_day_leaf = deepcopy(sc_bad)
        sc_day_leaf["record_revision"] = canonical_revision(rec_day_leaf)
        sc_day_leaf["assessment"]["evidence_revision"] = evidence_revision(sc_day_leaf)
        errors = check_provenance(
            {key_bad: rec_day_leaf}, srcs_bad, pls_bad, {key_bad: sc_day_leaf}
        )
        self.assertTrue(
            any("not an exportable parameter leaf" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(sc_day_leaf, rec_day_leaf))

        rec_bounds = deepcopy(rec_bad)
        rec_bounds["parameter_provenance"]["parameters.heat.baset_heating"][
            "source_bounds"
        ] = {"minimum": 15.0, "maximum": 20.0, "active_role": "within"}
        sc_bounds = deepcopy(sc_bad)
        sc_bounds["record_revision"] = canonical_revision(rec_bounds)
        sc_bounds["assessment"]["evidence_revision"] = evidence_revision(sc_bounds)
        errors = check_provenance(
            {key_bad: rec_bounds}, srcs_bad, pls_bad, {key_bad: sc_bounds}
        )
        self.assertTrue(
            any(
                "source_bounds require a numeric scalar leaf" in error
                for error in errors
            ),
            errors,
        )
        self.assertFalse(signoff_eligible(sc_bounds, rec_bounds))

        # Null parameter_provenance envelope and non-string override fields
        # (e.g. list source) must report clean validation errors without
        # crashing check_provenance or signoff_eligible.
        rec_null_env = deepcopy(rec_bad)
        rec_null_env["parameter_provenance"] = None
        sc_null_env = deepcopy(sc_bad)
        sc_null_env["record_revision"] = canonical_revision(rec_null_env)
        sc_null_env["assessment"]["evidence_revision"] = evidence_revision(sc_null_env)
        errors = check_provenance(
            {key_bad: rec_null_env}, srcs_bad, pls_bad, {key_bad: sc_null_env}
        )
        self.assertTrue(
            any("parameter_provenance must be a non-empty mapping" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(sc_null_env, rec_null_env))

        rec_list_src = deepcopy(rec_bad)
        rec_list_src["parameter_provenance"]["parameters.heat.baset_heating"][
            "source"
        ] = ["otherpaper"]
        sc_list_src = deepcopy(sc_bad)
        sc_list_src["record_revision"] = canonical_revision(rec_list_src)
        sc_list_src["assessment"]["evidence_revision"] = evidence_revision(sc_list_src)
        errors = check_provenance(
            {key_bad: rec_list_src}, srcs_bad, pls_bad, {key_bad: sc_list_src}
        )
        self.assertTrue(
            any("source must be a string" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(sc_list_src, rec_list_src))

        # Null parameter_provenance entry must report a clean validation error
        # and return False from signoff_eligible without crashing.
        rec_null_pp = deepcopy(rec_bad)
        rec_null_pp["parameter_provenance"]["parameters.heat.baset_heating"] = None
        sc_null_pp = deepcopy(sc_bad)
        sc_null_pp["record_revision"] = canonical_revision(rec_null_pp)
        sc_null_pp["assessment"]["evidence_revision"] = evidence_revision(sc_null_pp)
        errors = check_provenance(
            {key_bad: rec_null_pp}, srcs_bad, pls_bad, {key_bad: sc_null_pp}
        )
        self.assertTrue(
            any("must be a non-empty mapping" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(sc_null_pp, rec_null_pp))

        # Unregistered source in a DayProfile parameter_provenance override
        # must also fail check_provenance.
        rec_unknown_src = deepcopy(rec_bad)
        rec_unknown_src["parameter_provenance"]["parameters.heat.baset_heating"][
            "source"
        ] = "typo2011"
        sc_unknown_src = deepcopy(sc_bad)
        sc_unknown_src["record_revision"] = canonical_revision(rec_unknown_src)
        sc_unknown_src["assessment"]["evidence_revision"] = evidence_revision(
            sc_unknown_src
        )
        errors = check_provenance(
            {key_bad: rec_unknown_src}, srcs_bad, pls_bad, {key_bad: sc_unknown_src}
        )
        self.assertTrue(
            any("not in sources.yml" in error for error in errors),
            errors,
        )

        # Invalid controlled-vocabulary scope metadata on a DayProfile
        # override (e.g. representativeness: 'invalid') must fail both
        # check_provenance and signoff_eligible even with refreshed revisions.
        rec_bad_rep = deepcopy(rec_bad)
        rec_bad_rep["parameter_provenance"]["parameters.heat.baset_heating"][
            "representativeness"
        ] = "invalid"
        sc_bad_rep = deepcopy(sc_bad)
        sc_bad_rep["record_revision"] = canonical_revision(rec_bad_rep)
        sc_bad_rep["assessment"]["evidence_revision"] = evidence_revision(sc_bad_rep)
        errors = check_provenance(
            {key_bad: rec_bad_rep}, srcs_bad, pls_bad, {key_bad: sc_bad_rep}
        )
        self.assertTrue(
            any("invalid representativeness" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(sc_bad_rep, rec_bad_rep))

        # Composition sidecars must also enforce parameter_structure_errors and
        # the evidence-only parameter_provenance restriction on archetypes even
        # when both record_revision and evidence_revision are refreshed.
        comp_key = next(
            path
            for path, sc in sidecars.items()
            if sc.get("review_type") == "composition"
            and signoff_eligible(sc, records[path])
        )
        bad_comp_rec = deepcopy(records[comp_key])
        bad_comp_rec["parameters"] = {
            "heat": {"baset_heating": {"working_day": 18.2}}
        }
        bad_comp_sc = deepcopy(sidecars[comp_key])
        bad_comp_sc["record_revision"] = canonical_revision(bad_comp_rec)
        bad_comp_sc["assessment"]["evidence_revision"] = evidence_revision(
            bad_comp_sc
        )
        comp_records = {**records, comp_key: bad_comp_rec}
        errors = check_provenance(
            comp_records, sources, places, {comp_key: bad_comp_sc}
        )
        self.assertTrue(
            any("must be a complete scalar DayProfile" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(bad_comp_sc, bad_comp_rec))

        bad_comp_ref = deepcopy(records[comp_key])
        bad_comp_ref["parameters"] = {
            "heat": {
                "baset_heating": {
                    "working_day": 18.2,
                    "holiday": 18.2,
                    "ref": {"ID": "ward2016"},
                }
            }
        }
        bad_comp_ref_sc = deepcopy(sidecars[comp_key])
        bad_comp_ref_sc["record_revision"] = canonical_revision(bad_comp_ref)
        bad_comp_ref_sc["assessment"]["evidence_revision"] = evidence_revision(
            bad_comp_ref_sc
        )
        errors = check_provenance(
            {**records, comp_key: bad_comp_ref},
            sources,
            places,
            {comp_key: bad_comp_ref_sc},
        )
        self.assertTrue(
            any("cannot embed citation metadata ('ref')" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(bad_comp_ref_sc, bad_comp_ref))

        bad_comp_pp = deepcopy(records[comp_key])
        bad_comp_pp["parameters"] = {
            "heat": {"baset_heating": {"working_day": 18.2, "holiday": 18.2}}
        }
        bad_comp_pp["parameter_provenance"] = {
            "parameters.heat.baset_heating": {"source": "ward2016"}
        }
        bad_comp_pp_sc = deepcopy(sidecars[comp_key])
        bad_comp_pp_sc["record_revision"] = canonical_revision(bad_comp_pp)
        bad_comp_pp_sc["dependency_revisions"]["sources"]["ward2016"] = (
            canonical_revision(sources["ward2016"])
        )
        bad_comp_pp_sc["assessment"]["evidence_revision"] = evidence_revision(
            bad_comp_pp_sc
        )
        errors = check_provenance(
            {**records, comp_key: bad_comp_pp},
            sources,
            places,
            {comp_key: bad_comp_pp_sc},
        )
        self.assertTrue(
            any(
                "parameter_provenance is allowed only on evidence records" in error
                for error in errors
            ),
            errors,
        )
        self.assertFalse(signoff_eligible(bad_comp_pp_sc, bad_comp_pp))

        # A composition archetype that introduces own DayProfile parameters
        # cannot remain signoff-eligible (or pass check_provenance) with
        # values: not_applicable.
        comp_na_key = next(
            path
            for path, sc in sidecars.items()
            if sc.get("review_type") == "composition"
            and signoff_eligible(sc, records[path])
            and sc["assessment"]["findings"]["values"]["conclusion"]
            == "not_applicable"
        )
        bad_comp_vals = deepcopy(records[comp_na_key])
        bad_comp_vals["parameters"] = {
            "heat": {"baset_heating": {"working_day": 18.2, "holiday": 18.2}}
        }
        bad_comp_vals_sc = deepcopy(sidecars[comp_na_key])
        bad_comp_vals_sc["record_revision"] = canonical_revision(bad_comp_vals)
        bad_comp_vals_sc["assessment"]["evidence_revision"] = evidence_revision(
            bad_comp_vals_sc
        )
        errors = check_provenance(
            {**records, comp_na_key: bad_comp_vals},
            sources,
            places,
            {comp_na_key: bad_comp_vals_sc},
        )
        self.assertTrue(
            any("cannot mark values 'not_applicable'" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(bad_comp_vals_sc, bad_comp_vals))

        # A composition introducing an own scalar DayProfile with values marked
        # supported via note alone (no covering parameter_source evidence) must
        # also fail check_provenance and signoff_eligible — even when the
        # archetype declares method: assumed and no source.
        for label, assumed_no_source in (
            ("default_source", False),
            ("assumed_without_source", True),
        ):
            with self.subTest(composition_note_only=label):
                comp_entry = deepcopy(bad_comp_vals)
                if assumed_no_source:
                    comp_entry.pop("source", None)
                    comp_entry["method"] = "assumed"
                bad_comp_sup_sc = deepcopy(bad_comp_vals_sc)
                bad_comp_sup_sc["record_revision"] = canonical_revision(comp_entry)
                bad_comp_sup_sc["assessment"]["findings"]["values"] = {
                    "conclusion": "supported",
                    "note": "Looks plausible without evidence.",
                }
                bad_comp_sup_sc["assessment"]["evidence_revision"] = evidence_revision(
                    bad_comp_sup_sc
                )
                errors = check_provenance(
                    {**records, comp_na_key: comp_entry},
                    sources,
                    places,
                    {comp_na_key: bad_comp_sup_sc},
                )
                self.assertTrue(
                    any(
                        "composition supported values finding does not cite covering evidence"
                        in error
                        for error in errors
                    ),
                    errors,
                )
                self.assertFalse(signoff_eligible(bad_comp_sup_sc, comp_entry))

        # A composition carrying only top-level parameters.context has no active
        # parameters (context is stripped on export) and may keep values as
        # not_applicable while remaining sign-off eligible.
        ctx_only_comp = deepcopy(records[comp_na_key])
        ctx_only_comp["parameters"] = {"context": {"qf_model": 2}}
        ctx_only_sc = deepcopy(sidecars[comp_na_key])
        ctx_only_sc["record_revision"] = canonical_revision(ctx_only_comp)
        ctx_only_sc["assessment"]["evidence_revision"] = evidence_revision(ctx_only_sc)
        self.assertEqual(
            check_provenance(
                {**records, comp_na_key: ctx_only_comp},
                sources,
                places,
                {comp_na_key: ctx_only_sc},
            ),
            [],
        )
        self.assertTrue(signoff_eligible(ctx_only_sc, ctx_only_comp))

        # Positive composition coverage branch: a composition introducing an own
        # scalar DayProfile WITH a matching source and complete, cited
        # parameter_source evidence passes check_provenance and signoff_eligible.
        good_comp = deepcopy(bad_comp_vals)
        good_comp["source"] = "ward2016"
        good_comp_sc = deepcopy(bad_comp_vals_sc)
        good_comp_sc["record_revision"] = canonical_revision(good_comp)
        good_comp_sc["dependency_revisions"]["sources"]["ward2016"] = (
            canonical_revision(sources["ward2016"])
        )
        good_comp_sc["assessment"]["evidence"].append(
            {
                "id": "comp-dp-source",
                "source": "ward2016",
                "role": "parameter_source",
                "locators": [{"kind": "table", "label": "Table 2"}],
            }
        )
        good_comp_sc["assessment"]["findings"]["values"] = {
            "conclusion": "supported",
            "evidence_ids": ["comp-dp-source"],
            "note": "Own scalar DayProfile covered by cited source.",
        }
        good_comp_sc["assessment"]["evidence_revision"] = evidence_revision(
            good_comp_sc
        )
        self.assertEqual(
            check_provenance(
                {**records, comp_na_key: good_comp},
                sources,
                places,
                {comp_na_key: good_comp_sc},
            ),
            [],
        )
        self.assertTrue(signoff_eligible(good_comp_sc, good_comp))

        unlinked_london = deepcopy(sidecars[london_key])
        unlinked_london["assessment"]["findings"]["values"]["evidence_ids"] = [
            eid
            for eid in unlinked_london["assessment"]["findings"]["values"][
                "evidence_ids"
            ]
            if eid != "release-code-11"
        ]
        unlinked_london["assessment"]["evidence_revision"] = evidence_revision(
            unlinked_london
        )
        errors = check_provenance(
            records, sources, places, {london_key: unlinked_london}
        )
        self.assertTrue(
            any("supported values finding does not cite" in error for error in errors),
            errors,
        )

        self.assertFalse(
            signoff_eligible(unlinked_london, records[london_key])
        )

        # Any canonical edit (such as adding a DayProfile override) changes
        # record_revision, expires the pinned exception, and enforces strict
        # alignment across all DayProfiles.
        migrated_records = deepcopy(records)
        migrated_records[london_key]["parameter_provenance"][
            "parameters.heat.qf_a"
        ] = {"source": "jarvi2011", "method": "fitted"}
        migrated_sidecar = deepcopy(sidecars[london_key])
        migrated_sidecar["record_revision"] = canonical_revision(
            migrated_records[london_key]
        )
        migrated_sidecar["assessment"]["evidence_revision"] = evidence_revision(
            migrated_sidecar
        )
        errors = check_provenance(
            migrated_records, sources, places, {london_key: migrated_sidecar}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(migrated_sidecar, migrated_records[london_key])
        )

    def test_non_day_profile_no_override_records_keep_unscoped_requirement(self):
        records, sources, places = load_all()
        sidecars, load_errors = load_provenance_sidecars()
        self.assertEqual(load_errors, [])

        # Existing corroborating multi-unscoped-source soil/drainage records
        # remain valid and signoff-eligible.
        for key in (
            "records/surfaces/common/helsinki--havu-m2024--soil",
            "records/surfaces/dectr/london--havu-m2024--drainage",
        ):
            with self.subTest(corroborating=key):
                self.assertEqual(
                    check_provenance(
                        records, sources, places, {key: sidecars[key]}
                    ),
                    [],
                )
                self.assertTrue(signoff_eligible(sidecars[key], records[key]))

        # Irrigation record (4 scalars + 14 bare weekly values) must NOT pass
        # when parameter_source is scoped only to the 4 scalars.
        irrig_key = "records/irrigation/se-england--ward2016"
        scoped_irrig = deepcopy(sidecars[irrig_key])
        for item in scoped_irrig["assessment"]["evidence"]:
            if item.get("role") == "parameter_source":
                item["parameter_paths"] = [
                    "parameters.ie_start",
                    "parameters.ie_end",
                    "parameters.internalwateruse_h",
                    "parameters.faut",
                ]
        scoped_irrig["assessment"]["evidence_revision"] = evidence_revision(
            scoped_irrig
        )
        errors = check_provenance(
            records, sources, places, {irrig_key: scoped_irrig}
        )
        self.assertFalse(
            any("is not present in the reviewed entry" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(scoped_irrig, records[irrig_key]))

        # Same incomplete irrigation scopes with assessment.method omitted and
        # place unresolved must STILL fail check_provenance (bare-container
        # checks do not depend on scalar DayProfile presence).
        scoped_irrig_unres = deepcopy(scoped_irrig)
        scoped_irrig_unres["assessment"]["status"] = "unresolved"
        scoped_irrig_unres["assessment"].pop("method")
        scoped_irrig_unres["assessment"]["findings"]["place"] = {
            "conclusion": "unresolved",
            "note": "Pending place review.",
        }
        scoped_irrig_unres["assessment"]["evidence_revision"] = evidence_revision(
            scoped_irrig_unres
        )
        errors = check_provenance(
            records, sources, places, {irrig_key: scoped_irrig_unres}
        )
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("supported values finding does not cite" in error for error in errors),
            errors,
        )

        # Partial weekly coverage (Monday alone) with assessment.method omitted
        # and source/values marked unresolved must ALSO fail check_provenance.
        monday_only_irrig = deepcopy(scoped_irrig_unres)
        for item in monday_only_irrig["assessment"]["evidence"]:
            if item.get("role") == "parameter_source":
                item["parameter_paths"] = ["parameters.daywat.monday"]
        for scope in ("source", "values"):
            monday_only_irrig["assessment"]["findings"][scope] = {
                "conclusion": "unresolved",
                "note": "Pending remaining weekday checks.",
            }
        monday_only_irrig["assessment"]["evidence_revision"] = evidence_revision(
            monday_only_irrig
        )
        errors = check_provenance(
            records, sources, places, {irrig_key: monday_only_irrig}
        )
        self.assertTrue(
            any("incomplete parameter_source coverage" in error for error in errors),
            errors,
        )


        # Adding a conflicting day-level parameter_source on parameters.daywat.monday
        # alongside the unscoped irrigation evidence must fail alignment and
        # signoff_eligible.
        conflict_irrig = deepcopy(sidecars[irrig_key])
        conflict_irrig["assessment"]["evidence"].append(
            {
                "id": "conflicting-monday",
                "source": "ward2016",
                "role": "parameter_source",
                "parameter_paths": ["parameters.daywat.monday"],
                "locators": [{"kind": "table", "label": "Table 1"}],
            }
        )
        conflict_irrig["assessment"]["evidence_revision"] = evidence_revision(
            conflict_irrig
        )
        errors = check_provenance(
            records, sources, places, {irrig_key: conflict_irrig}
        )
        self.assertTrue(
            any("contradictory parameter_source evidence" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(conflict_irrig, records[irrig_key]))

        # Shanghai hourly profile (only public_holiday exportable) must NOT
        # pass when parameter_source is scoped only to public_holiday.
        shanghai_key = "records/profiles/energy-use/shanghai--ao2018--ao-et-al"
        scoped_shanghai = deepcopy(sidecars[shanghai_key])
        for item in scoped_shanghai["assessment"]["evidence"]:
            if item.get("role") == "parameter_source":
                item["parameter_paths"] = ["parameters.public_holiday"]
        scoped_shanghai["assessment"]["evidence_revision"] = evidence_revision(
            scoped_shanghai
        )
        errors = check_provenance(
            records, sources, places, {shanghai_key: scoped_shanghai}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(
            signoff_eligible(scoped_shanghai, records[shanghai_key])
        )

        # Externally sourced bare-only hourly profile (e.g.
        # se-england--ward2016--energy-use) must NOT qualify for sign-off when
        # findings.source is marked not_applicable.
        bare_prof_key = "records/profiles/energy-use/se-england--ward2016--energy-use"
        self.assertTrue(signoff_eligible(sidecars[bare_prof_key], records[bare_prof_key]))
        na_source_prof = deepcopy(sidecars[bare_prof_key])
        na_source_prof["assessment"]["findings"]["source"] = {
            "conclusion": "not_applicable",
            "note": "Incorrectly marked not_applicable.",
        }
        na_source_prof["assessment"]["evidence_revision"] = evidence_revision(
            na_source_prof
        )
        self.assertFalse(signoff_eligible(na_source_prof, records[bare_prof_key]))

        # Mixed record containing both a scalar DayProfile (heat.qf_a) and a
        # bare hourly profile (heat.ahprof_24hr) with no overrides must NOT
        # pass when parameter_source is scoped only to heat.qf_a.
        mix_key, mix_rec, mix_sc, mix_srcs, mix_pls = self._day_profile_fixture()
        mix_rec.pop("parameter_provenance")
        mix_rec["parameters"]["heat"] = {
            "qf_a": {"working_day": 0.37, "holiday": 0.34},
            "ahprof_24hr": {
                "working_day": {1: 0.5, 2: 0.5},
                "holiday": {1: 0.4, 2: 0.4},
            },
        }
        mix_sc["record_revision"] = canonical_revision(mix_rec)
        mix_sc["dependency_revisions"]["sources"].pop("otherpaper")
        mix_sc["assessment"]["evidence"] = [
            {
                "id": "fit-publication",
                "source": "paper1999",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.qf_a"],
                "locators": [{"kind": "table", "label": "Table 3"}],
            }
        ]
        for scope in ("values", "source", "method"):
            mix_sc["assessment"]["findings"][scope]["evidence_ids"] = [
                "fit-publication"
            ]
        mix_sc["assessment"]["evidence_revision"] = evidence_revision(mix_sc)
        errors = check_provenance(
            {mix_key: mix_rec}, mix_srcs, mix_pls, {mix_key: mix_sc}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(mix_sc, mix_rec))

        # Covering both heat.qf_a and heat.ahprof_24hr — either at the container
        # path or via complete, consistent leaf-level hour paths — passes alignment.
        mix_sc["assessment"]["evidence"][0]["parameter_paths"] = [
            "parameters.heat.qf_a",
            "parameters.heat.ahprof_24hr",
        ]
        mix_sc["assessment"]["evidence_revision"] = evidence_revision(mix_sc)
        self.assertEqual(
            check_provenance({mix_key: mix_rec}, mix_srcs, mix_pls, {mix_key: mix_sc}),
            [],
        )
        self.assertTrue(signoff_eligible(mix_sc, mix_rec))

        mix_by_hour = deepcopy(mix_sc)
        mix_by_hour["assessment"]["evidence"][0]["parameter_paths"] = [
            "parameters.heat.qf_a",
            "parameters.heat.ahprof_24hr.working_day.1",
            "parameters.heat.ahprof_24hr.working_day.2",
            "parameters.heat.ahprof_24hr.holiday.1",
            "parameters.heat.ahprof_24hr.holiday.2",
        ]
        mix_by_hour["assessment"]["evidence_revision"] = evidence_revision(mix_by_hour)
        self.assertEqual(
            check_provenance(
                {mix_key: mix_rec}, mix_srcs, mix_pls, {mix_key: mix_by_hour}
            ),
            [],
        )
        self.assertTrue(signoff_eligible(mix_by_hour, mix_rec))

        # Zero-padded hour keys (01, 02) resolve against both integer keys (1, 2)
        # and quoted numeric string keys ("1", "2") and satisfy complete hourly
        # coverage.
        mix_padded = deepcopy(mix_sc)
        mix_padded["assessment"]["evidence"][0]["parameter_paths"] = [
            "parameters.heat.qf_a",
            "parameters.heat.ahprof_24hr.working_day.01",
            "parameters.heat.ahprof_24hr.working_day.02",
            "parameters.heat.ahprof_24hr.holiday.01",
            "parameters.heat.ahprof_24hr.holiday.02",
        ]
        mix_padded["assessment"]["evidence_revision"] = evidence_revision(mix_padded)
        self.assertEqual(
            check_provenance(
                {mix_key: mix_rec}, mix_srcs, mix_pls, {mix_key: mix_padded}
            ),
            [],
        )
        self.assertTrue(signoff_eligible(mix_padded, mix_rec))

        mix_str_keys = deepcopy(mix_rec)
        mix_str_keys["parameters"]["heat"]["ahprof_24hr"] = {
            "working_day": {"1": 0.5, "2": 0.5},
            "holiday": {"1": 0.4, "2": 0.4},
        }
        mix_str_padded = deepcopy(mix_padded)
        mix_str_padded["record_revision"] = canonical_revision(mix_str_keys)
        mix_str_padded["assessment"]["evidence_revision"] = evidence_revision(
            mix_str_padded
        )
        self.assertEqual(
            check_provenance(
                {mix_key: mix_str_keys}, mix_srcs, mix_pls, {mix_key: mix_str_padded}
            ),
            [],
        )
        self.assertTrue(signoff_eligible(mix_str_padded, mix_str_keys))

        # Colliding numeric keys (e.g. "1" and "01") must be rejected so
        # coverage for ".1" cannot silently cover both distinct values.
        mix_collision = deepcopy(mix_rec)
        mix_collision["parameters"]["heat"]["ahprof_24hr"] = {
            "working_day": {"1": 0.5, "01": 0.8},
            "holiday": {"1": 0.4, "2": 0.4},
        }
        mix_collision_sc = deepcopy(mix_padded)
        mix_collision_sc["record_revision"] = canonical_revision(mix_collision)
        mix_collision_sc["assessment"]["evidence"][0]["parameter_paths"] = [
            "parameters.heat.qf_a",
            "parameters.heat.ahprof_24hr.working_day.1",
            "parameters.heat.ahprof_24hr.holiday.1",
            "parameters.heat.ahprof_24hr.holiday.2",
        ]
        mix_collision_sc["assessment"]["evidence_revision"] = evidence_revision(
            mix_collision_sc
        )
        errors = check_provenance(
            {mix_key: mix_collision}, mix_srcs, mix_pls, {mix_key: mix_collision_sc}
        )
        self.assertTrue(
            any("colliding numeric keys" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(mix_collision_sc, mix_collision))

        # Covering only working_day of a two-sided hourly profile while
        # omitting assessment.method and marking findings unresolved must fail.
        mix_one_side = deepcopy(mix_sc)
        mix_one_side["assessment"]["status"] = "unresolved"
        mix_one_side["assessment"].pop("method")
        mix_one_side["assessment"]["scientific_note"] = (
            "Unresolved pending holiday profile verification."
        )
        for scope in ("source", "values", "method"):
            mix_one_side["assessment"]["findings"][scope] = {
                "conclusion": "unresolved",
                "note": "Pending verification.",
            }
        mix_one_side["assessment"]["evidence"][0]["parameter_paths"] = [
            "parameters.heat.qf_a",
            "parameters.heat.ahprof_24hr.working_day",
        ]
        mix_one_side["assessment"]["evidence_revision"] = evidence_revision(
            mix_one_side
        )
        errors = check_provenance(
            {mix_key: mix_rec}, mix_srcs, mix_pls, {mix_key: mix_one_side}
        )
        self.assertTrue(
            any("incomplete parameter_source coverage" in error for error in errors),
            errors,
        )

        # Omitting a single active hour leaf must fail alignment.
        mix_missing_hour = deepcopy(mix_by_hour)
        mix_missing_hour["assessment"]["evidence"][0]["parameter_paths"].pop()
        mix_missing_hour["assessment"]["evidence_revision"] = evidence_revision(
            mix_missing_hour
        )
        errors = check_provenance(
            {mix_key: mix_rec}, mix_srcs, mix_pls, {mix_key: mix_missing_hour}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(mix_missing_hour, mix_rec))

        # Conflicting sub-leaf evidence under a bare hourly container (e.g.
        # holiday.1 from another source) must fail check_provenance and
        # signoff_eligible even when the container path itself is covered.
        mix_conflict = deepcopy(mix_sc)
        mix_conflict["dependency_revisions"]["sources"]["otherpaper"] = (
            canonical_revision(mix_srcs["otherpaper"])
        )
        mix_conflict["assessment"]["evidence"].append(
            {
                "id": "conflicting-hour",
                "source": "otherpaper",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.ahprof_24hr.holiday.1"],
                "locators": [{"kind": "table", "label": "Table 5"}],
            }
        )
        mix_conflict["assessment"]["evidence_revision"] = evidence_revision(
            mix_conflict
        )
        errors = check_provenance(
            {mix_key: mix_rec}, mix_srcs, mix_pls, {mix_key: mix_conflict}
        )
        self.assertTrue(
            any("contradictory parameter_source evidence" in error for error in errors),
            errors,
        )
        self.assertFalse(signoff_eligible(mix_conflict, mix_rec))

        # Omitting assessment.method on an unresolved mixed record must still
        # reject supported findings that omit bare hourly-container coverage.
        mix_no_method = deepcopy(mix_sc)
        mix_no_method["assessment"]["status"] = "unresolved"
        mix_no_method["assessment"].pop("method")
        mix_no_method["assessment"]["scientific_note"] = (
            "Unresolved pending place confirmation."
        )
        mix_no_method["assessment"]["findings"]["place"] = {
            "conclusion": "unresolved",
            "note": "Pending boundary confirmation.",
        }
        mix_no_method["assessment"]["evidence"][0]["parameter_paths"] = [
            "parameters.heat.qf_a"
        ]
        mix_no_method["assessment"]["evidence_revision"] = evidence_revision(
            mix_no_method
        )
        errors = check_provenance(
            {mix_key: mix_rec}, mix_srcs, mix_pls, {mix_key: mix_no_method}
        )
        self.assertTrue(
            any("supported source finding does not cite" in error for error in errors),
            errors,
        )

    def test_parameter_provenance_scope_overrides_require_review_findings(self):
        for scope, value in (
            ("urban_setting", "city_centre"),
            ("applicable_scale", "neighborhood"),
        ):
            with self.subTest(scope=scope):
                key, record, sidecar, sources, places = self._day_profile_fixture()
                record["parameter_provenance"]["parameters.heat.baset_heating"][
                    scope
                ] = value
                sidecar["record_revision"] = canonical_revision(record)

                # Missing finding fails both check_provenance and signoff_eligible.
                errors = check_provenance({key: record}, sources, places, {key: sidecar})
                self.assertTrue(
                    any(
                        f"entry declares {scope} but assessment has no {scope} finding"
                        in error
                        for error in errors
                    ),
                    errors,
                )
                self.assertFalse(signoff_eligible(sidecar, record))

                # not_applicable is rejected for declared override scopes.
                not_app = deepcopy(sidecar)
                not_app["assessment"]["findings"][scope] = {
                    "conclusion": "not_applicable",
                    "note": "Incorrectly skipped.",
                }
                not_app["assessment"]["evidence_revision"] = evidence_revision(not_app)
                errors = check_provenance({key: record}, sources, places, {key: not_app})
                self.assertTrue(
                    any(
                        f"declared {scope} cannot be not_applicable" in error
                        for error in errors
                    ),
                    errors,
                )
                self.assertFalse(signoff_eligible(not_app, record))

                # Citing unrelated evidence (scoped only to qf_a, not
                # baset_heating) fails both check_provenance and signoff_eligible.
                unrelated = deepcopy(sidecar)
                unrelated["assessment"]["findings"][scope] = {
                    "conclusion": "supported",
                    "evidence_ids": ["fit-publication"],
                    "note": "Wrongly cites evidence scoped only to qf_a.",
                }
                unrelated["assessment"]["evidence_revision"] = evidence_revision(
                    unrelated
                )
                errors = check_provenance(
                    {key: record}, sources, places, {key: unrelated}
                )
                self.assertTrue(
                    any(
                        f"supported {scope} finding does not cite covering evidence"
                        in error
                        for error in errors
                    ),
                    errors,
                )
                self.assertFalse(signoff_eligible(unrelated, record))

                # Adding a supported finding restores validity and sign-off eligibility.
                supported = deepcopy(sidecar)
                supported["assessment"]["findings"][scope] = {
                    "conclusion": "supported",
                    "evidence_ids": ["base-temp-publication"],
                    "note": "Scope override verified in cited source.",
                }
                supported["assessment"]["evidence_revision"] = evidence_revision(
                    supported
                )
                self.assertEqual(
                    check_provenance({key: record}, sources, places, {key: supported}),
                    [],
                )
                self.assertTrue(signoff_eligible(supported, record))

        # Ordinary scalar scope overrides must also cite covering evidence:
        # on the grass albedo record, dropping jarvi2011-table-2a leaves only
        # ward-table-2 (scoped solely to alb_min) and fails both checks.
        records, all_sources, all_places = load_all()
        sidecars, load_errors = load_provenance_sidecars()
        self.assertEqual(load_errors, [])
        grass_key = "records/surfaces/grass/se-england--ward2016--albedo"
        grass_sidecar = deepcopy(sidecars[grass_key])
        grass_sidecar["assessment"]["findings"]["applicable_scale"][
            "evidence_ids"
        ].remove("jarvi2011-table-2a")
        grass_sidecar["assessment"]["evidence_revision"] = evidence_revision(
            grass_sidecar
        )
        grass_errors = check_provenance(
            records, all_sources, all_places, {grass_key: grass_sidecar}
        )
        self.assertTrue(
            any(
                "supported applicable_scale finding does not cite covering evidence"
                in error
                for error in grass_errors
            ),
            grass_errors,
        )
        self.assertFalse(signoff_eligible(grass_sidecar, records[grass_key]))

    def test_non_profile_unresolved_without_parameter_source_still_rejected(self):
        # Non-DayProfile records (e.g. OHM) must keep existing strict
        # parameter_source alignment when assessment.method is retained:
        # downgrading the sole evidence item to validation while marking
        # status/source unresolved must fail check_provenance whether values
        # stays supported OR is also marked unresolved (independently proving
        # the profile-only restriction).
        records, sources, places = registries()
        for values_conclusion in ("supported", "unresolved"):
            with self.subTest(values_conclusion=values_conclusion):
                sidecar = fixture_sidecar()
                sidecar["assessment"]["status"] = "unresolved"
                sidecar["assessment"]["scientific_note"] = (
                    "Validation evidence only; primary source unresolved."
                )
                sidecar["assessment"]["evidence"][0]["role"] = "validation"
                sidecar["assessment"]["findings"]["source"] = {
                    "conclusion": "unresolved",
                    "note": "Primary source not established.",
                }
                if values_conclusion == "unresolved":
                    sidecar["assessment"]["findings"]["values"] = {
                        "conclusion": "unresolved",
                        "note": "Values not established.",
                    }
                sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
                errors = check_provenance(
                    records, sources, places, {RECORD_KEY: sidecar}
                )
                self.assertTrue(
                    any("parameter_source does not match" in error for error in errors),
                    errors,
                )
                self.assertFalse(signoff_eligible(sidecar, records[RECORD_KEY]))

        # Hourly-only records (no scalar DayProfiles) must likewise stay
        # rejected when status/source/values are unresolved, method is retained,
        # and the sole parameter_source is downgraded to validation.
        hourly_key = "records/profiles/energy-use/kyoto--paper1999"
        hourly_record = {
            "record": hourly_key,
            "schema_version": "2026.5",
            "target": "profile.energy-use",
            "name": "Kyoto hourly profile",
            "place": "kyoto",
            "representativeness": "site",
            "source": "paper1999",
            "method": "literature",
            "parameters": {
                "working_day": {1: 0.5, 2: 0.5},
                "holiday": {1: 0.4, 2: 0.4},
            },
        }
        hourly_sidecar = fixture_sidecar()
        hourly_sidecar["provenance_record"] = hourly_key
        hourly_sidecar["record_revision"] = canonical_revision(hourly_record)
        hourly_sidecar["assessment"]["status"] = "unresolved"
        hourly_sidecar["assessment"]["method"] = "literature"
        hourly_sidecar["assessment"]["scientific_note"] = (
            "Validation evidence only; primary source unresolved."
        )
        hourly_sidecar["assessment"]["evidence"][0]["role"] = "validation"
        for scope in ("source", "values"):
            hourly_sidecar["assessment"]["findings"][scope] = {
                "conclusion": "unresolved",
                "note": "Pending primary source verification.",
            }
        hourly_sidecar["assessment"]["evidence_revision"] = evidence_revision(
            hourly_sidecar
        )
        hourly_errors = check_provenance(
            {hourly_key: hourly_record}, sources, places, {hourly_key: hourly_sidecar}
        )
        self.assertTrue(
            any("parameter_source does not match" in error for error in hourly_errors),
            hourly_errors,
        )
        self.assertFalse(signoff_eligible(hourly_sidecar, hourly_record))

        # A mixed no-override record with a scalar DayProfile AND either numeric
        # leaves inside a list of mappings (layers: [{thickness: 0.1}]) OR a
        # bare weekly profile inside a list (items: [{daywat: {monday: 1}}])
        # must NOT pass when parameter_source covers only the scalar DayProfile.
        for label, extra_params in (
            ("list-mapping-leaf", {"layers": [{"thickness": 0.1}]}),
            ("list-bare-weekly", {"items": [{"daywat": {"monday": 1}}]}),
        ):
            with self.subTest(mixed_list_case=label):
                mix_key = f"records/anthropogenic/kyoto--paper1999--{label}"
                mix_record = {
                    "record": mix_key,
                    "schema_version": "2026.5",
                    "target": "anthropogenic_emissions",
                    "name": "Kyoto mixed DayProfile and list",
                    "place": "kyoto",
                    "representativeness": "site",
                    "source": "paper1999",
                    "method": "fitted",
                    "parameters": {
                        "heat": {"qf_a": {"working_day": 0.37, "holiday": 0.34}},
                        **deepcopy(extra_params),
                    },
                }
                mix_sidecar = fixture_sidecar()
                mix_sidecar["provenance_record"] = mix_key
                mix_sidecar["record_revision"] = canonical_revision(mix_record)
                mix_sidecar["assessment"]["evidence"][0]["parameter_paths"] = [
                    "parameters.heat.qf_a"
                ]
                mix_sidecar["assessment"]["evidence_revision"] = evidence_revision(
                    mix_sidecar
                )
                mix_errors = check_provenance(
                    {mix_key: mix_record}, sources, places, {mix_key: mix_sidecar}
                )
                self.assertTrue(
                    any(
                        "parameter_source does not match" in error
                        for error in mix_errors
                    ),
                    mix_errors,
                )
                self.assertFalse(signoff_eligible(mix_sidecar, mix_record))

        # Adding a valid profile-level override on heat.qf_a switches alignment
        # to _effective_leaf_metadata; numeric leaves inside lists of mappings
        # (layers: [{thickness: 0.1}]) must STILL require evidence coverage.
        mix_ovr_sources = {
            **sources,
            "otherpaper": {
                "author": "B. Example",
                "title": "Override profile source",
                "type": "journalArticle",
                "year": 2011,
            },
        }
        mix_ovr_key = "records/anthropogenic/kyoto--paper1999--layers-ovr"
        mix_ovr_record = {
            "record": mix_ovr_key,
            "schema_version": "2026.5",
            "target": "anthropogenic_emissions",
            "name": "Kyoto mixed DayProfile override and layer list",
            "place": "kyoto",
            "representativeness": "site",
            "source": "paper1999",
            "method": "fitted",
            "parameters": {
                "heat": {"qf_a": {"working_day": 0.37, "holiday": 0.34}},
                "layers": [{"thickness": 0.1}],
            },
            "parameter_provenance": {
                "parameters.heat.qf_a": {
                    "source": "otherpaper",
                    "method": "literature",
                }
            },
        }
        mix_ovr_sidecar = fixture_sidecar()
        mix_ovr_sidecar["provenance_record"] = mix_ovr_key
        mix_ovr_sidecar["record_revision"] = canonical_revision(mix_ovr_record)
        mix_ovr_sidecar["dependency_revisions"]["sources"]["otherpaper"] = (
            canonical_revision(mix_ovr_sources["otherpaper"])
        )
        mix_ovr_sidecar["assessment"]["evidence"] = [
            {
                "id": "override-source",
                "source": "otherpaper",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.qf_a"],
                "locators": [{"kind": "table", "label": "Table 1"}],
            }
        ]
        for finding in mix_ovr_sidecar["assessment"]["findings"].values():
            if "evidence_ids" in finding:
                finding["evidence_ids"] = ["override-source"]
        mix_ovr_sidecar["assessment"]["evidence_revision"] = evidence_revision(
            mix_ovr_sidecar
        )
        mix_ovr_errors = check_provenance(
            {mix_ovr_key: mix_ovr_record},
            mix_ovr_sources,
            places,
            {mix_ovr_key: mix_ovr_sidecar},
        )
        self.assertTrue(
            any(
                "parameter_source does not match" in error
                for error in mix_ovr_errors
            ),
            mix_ovr_errors,
        )
        self.assertFalse(signoff_eligible(mix_ovr_sidecar, mix_ovr_record))

        # An assumed record with an externally sourced DayProfile override
        # cannot mark findings.source as not_applicable (prevents site state
        # derivation from showing an ineligible record as awaiting_signoff).
        key_a, rec_a, sc_a, srcs_a, pls_a = self._day_profile_fixture()
        rec_a["source"] = "unreferenced"
        rec_a["method"] = "assumed"
        sc_a["record_revision"] = canonical_revision(rec_a)
        sc_a["assessment"]["method"] = "assumed"
        sc_a["assessment"]["scientific_note"] = (
            "Envelope is assumed while baset_heating uses an external override."
        )
        sc_a["assessment"]["findings"]["source"] = {
            "conclusion": "not_applicable",
            "note": "Incorrectly skipped on externally overridden profile.",
        }
        sc_a["assessment"]["evidence"] = [
            item
            for item in sc_a["assessment"]["evidence"]
            if item["id"] == "base-temp-publication"
        ]
        for scope in ("name", "target", "place", "representativeness", "identity", "values", "method"):
            sc_a["assessment"]["findings"][scope]["evidence_ids"] = [
                "base-temp-publication"
            ]
        sc_a["dependency_revisions"]["sources"].pop("paper1999", None)
        sc_a["assessment"]["evidence_revision"] = evidence_revision(sc_a)
        errors_a = check_provenance({key_a: rec_a}, srcs_a, pls_a, {key_a: sc_a})
        self.assertTrue(
            any(
                "published parameter source and cannot mark source 'not_applicable'"
                in error
                for error in errors_a
            ),
            errors_a,
        )
        self.assertFalse(signoff_eligible(sc_a, rec_a))

        # Omitting assessment.method (e.g. source_inaccessible Manchester-Xie)
        # must NOT bypass the published-source not_applicable rejection.
        all_recs, all_srcs, all_pls = load_all()
        all_scs, _ = load_provenance_sidecars()
        man_key = "records/anthropogenic/manchester--xie2024"
        man_sc = deepcopy(all_scs[man_key])
        man_sc["assessment"]["findings"]["source"] = {
            "conclusion": "not_applicable",
            "note": "Incorrectly marked not_applicable on published DayProfiles.",
        }
        man_sc["assessment"]["evidence_revision"] = evidence_revision(man_sc)
        man_errors = check_provenance(
            all_recs, all_srcs, all_pls, {man_key: man_sc}
        )
        self.assertTrue(
            any(
                "published parameter source and cannot mark source 'not_applicable'"
                in error
                for error in man_errors
            ),
            man_errors,
        )

        # Conflicting descendant evidence on a numeric-list citation unit
        # (including via a zero-padded quoted mapping key such as "01") must
        # fail alignment and sign-off.
        for label, layers_val, conflict_path in (
            ("list-index", [{"dz": [0.1, 0.2]}], "parameters.layers.0.dz.0"),
            ("padded-key", {"01": {"dz": [0.1, 0.2]}}, "parameters.layers.01.dz.0"),
        ):
            with self.subTest(dz_conflict=label):
                dz_key = f"records/anthropogenic/kyoto--paper1999--dz-{label}"
                dz_record = {
                    "record": dz_key,
                    "schema_version": "2026.5",
                    "target": "anthropogenic_emissions",
                    "name": "Kyoto mixed DayProfile and dz list conflict",
                    "place": "kyoto",
                    "representativeness": "site",
                    "source": "paper1999",
                    "method": "fitted",
                    "parameters": {
                        "heat": {"qf_a": {"working_day": 0.37, "holiday": 0.34}},
                        "layers": deepcopy(layers_val),
                    },
                }
                dz_sidecar = fixture_sidecar()
                dz_sidecar["provenance_record"] = dz_key
                dz_sidecar["record_revision"] = canonical_revision(dz_record)
                dz_sidecar["dependency_revisions"]["sources"]["otherpaper"] = (
                    canonical_revision(mix_ovr_sources["otherpaper"])
                )
                dz_sidecar["assessment"]["evidence"] = [
                    {
                        "id": "src-a",
                        "source": "paper1999",
                        "role": "parameter_source",
                        "parameter_paths": ["parameters.heat", "parameters.layers"],
                        "locators": [{"kind": "table", "label": "Table 1"}],
                    },
                    {
                        "id": "src-b-conflict",
                        "source": "otherpaper",
                        "role": "parameter_source",
                        "parameter_paths": [conflict_path],
                        "locators": [{"kind": "table", "label": "Table 2"}],
                    },
                ]
                for finding in dz_sidecar["assessment"]["findings"].values():
                    if "evidence_ids" in finding:
                        finding["evidence_ids"] = ["src-a", "src-b-conflict"]
                dz_sidecar["assessment"]["evidence_revision"] = evidence_revision(
                    dz_sidecar
                )
                dz_errors = check_provenance(
                    {dz_key: dz_record}, mix_ovr_sources, places, {dz_key: dz_sidecar}
                )
                self.assertTrue(
                    any(
                        "parameter_source does not match" in error
                        for error in dz_errors
                    ),
                    dz_errors,
                )
                self.assertFalse(signoff_eligible(dz_sidecar, dz_record))

        # An unresolved assessment with zero parameter_source items and a
        # supported method finding citing compilation evidence scoped ONLY to
        # heat.qf_a must fail when baset_heating/baset_cooling have separate
        # method overrides.
        key_m, rec_m, sc_m, srcs_m, pls_m = self._day_profile_fixture()
        sc_m["assessment"]["status"] = "unresolved"
        sc_m["assessment"]["scientific_note"] = (
            "Primary sources unresolved; method partially evidenced."
        )
        sc_m["assessment"]["evidence"] = [
            {
                "id": "partial-comp",
                "source": "paper1999",
                "role": "compilation",
                "parameter_paths": ["parameters.heat.qf_a"],
                "locators": [{"kind": "table", "label": "Table 1"}],
            }
        ]
        for scope in ("source", "values"):
            sc_m["assessment"]["findings"][scope] = {
                "conclusion": "unresolved",
                "note": "Pending verification.",
            }
        sc_m["assessment"]["findings"]["method"] = {
            "conclusion": "supported",
            "evidence_ids": ["partial-comp"],
            "note": "Covers qf_a only.",
        }
        for scope in ("name", "target", "place", "representativeness", "identity"):
            sc_m["assessment"]["findings"][scope]["evidence_ids"] = ["partial-comp"]
        sc_m["assessment"]["evidence_revision"] = evidence_revision(sc_m)
        m_errors = check_provenance({key_m: rec_m}, srcs_m, pls_m, {key_m: sc_m})
        self.assertTrue(
            any(
                "supported method finding does not cite covering evidence" in error
                for error in m_errors
            ),
            m_errors,
        )

        # Adding an unscoped possible_duplicate record relationship must NOT
        # satisfy method coverage in the unresolved zero-parameter_source
        # branch when compilation evidence covers only heat.qf_a.
        dup_key = "records/anthropogenic/osaka--paper1999"
        dup_rec = deepcopy(rec_m)
        dup_rec["record"] = dup_key
        dup_sc = deepcopy(sc_m)
        dup_sc["dependency_revisions"]["records"] = {
            dup_key: canonical_revision(dup_rec)
        }
        dup_sc["assessment"]["evidence"].append(
            {
                "id": "possible-dup",
                "record": dup_key,
                "role": "possible_duplicate",
            }
        )
        dup_sc["assessment"]["findings"]["method"]["evidence_ids"].append(
            "possible-dup"
        )
        dup_sc["assessment"]["evidence_revision"] = evidence_revision(dup_sc)
        dup_errors = check_provenance(
            {key_m: rec_m, dup_key: dup_rec}, srcs_m, pls_m, {key_m: dup_sc}
        )
        self.assertTrue(
            any(
                "supported method finding does not cite covering evidence" in error
                for error in dup_errors
            ),
            dup_errors,
        )

        # An agent_assessed mixed record (scalar DayProfile + separately sourced
        # numeric scalar with a method override) must ALSO fail when the
        # supported method finding cites only the DayProfile evidence, even if
        # the scalar's evidence exists elsewhere in the assessment.
        key_s, rec_s, sc_s, srcs_s, pls_s = self._day_profile_fixture()
        rec_s["parameters"]["co2"] = {"minqfmetab": 75.0}
        rec_s["parameter_provenance"]["parameters.co2.minqfmetab"] = {
            "source": "thirdpaper",
            "method": "measured",
        }
        sc_s["record_revision"] = canonical_revision(rec_s)
        sc_s["dependency_revisions"]["sources"]["thirdpaper"] = canonical_revision(
            srcs_s["thirdpaper"]
        )
        sc_s["assessment"]["evidence"].append(
            {
                "id": "scalar-source",
                "source": "thirdpaper",
                "role": "parameter_source",
                "parameter_paths": ["parameters.co2.minqfmetab"],
                "locators": [{"kind": "table", "label": "Table 4"}],
            }
        )
        for scope in ("values", "source"):
            sc_s["assessment"]["findings"][scope]["evidence_ids"].append("scalar-source")
        # Deliberately omit "scalar-source" from findings.method.evidence_ids.
        sc_s["assessment"]["evidence_revision"] = evidence_revision(sc_s)
        s_errors = check_provenance({key_s: rec_s}, srcs_s, pls_s, {key_s: sc_s})
        self.assertTrue(
            any(
                "supported method finding does not cite covering evidence" in error
                for error in s_errors
            ),
            s_errors,
        )
        self.assertFalse(signoff_eligible(sc_s, rec_s))

        # On the existing London sidecar, removing jarvi-vehicle-energy from
        # findings.method.evidence_ids must fail even though the unscoped
        # release-code-11 compilation covers parameters.co2.enef_v_jkm.
        lon_key = "records/anthropogenic/london--unreferenced"
        lon_no_veh = deepcopy(all_scs[lon_key])
        lon_no_veh["assessment"]["findings"]["method"]["evidence_ids"] = [
            eid
            for eid in lon_no_veh["assessment"]["findings"]["method"]["evidence_ids"]
            if eid != "jarvi-vehicle-energy"
        ]
        lon_no_veh["assessment"]["evidence_revision"] = evidence_revision(lon_no_veh)
        lon_errors = check_provenance(
            all_recs, all_srcs, all_pls, {lon_key: lon_no_veh}
        )
        self.assertTrue(
            any(
                "supported method finding does not cite covering evidence" in error
                for error in lon_errors
            ),
            lon_errors,
        )
        self.assertFalse(signoff_eligible(lon_no_veh, all_recs[lon_key]))

        # Unresolved zero-parameter_source supported method finding with
        # compilation evidence scoped via complete working_day + holiday leaves
        # must be accepted (matching profile-level scope).
        key_d, rec_d, sc_d, srcs_d, pls_d = self._day_profile_fixture()
        sc_d["assessment"]["status"] = "unresolved"
        sc_d["assessment"]["scientific_note"] = (
            "Primary sources unresolved; compilation covers every day leaf."
        )
        sc_d["assessment"]["evidence"] = [
            {
                "id": "day-leaf-comp",
                "source": "paper1999",
                "role": "compilation",
                "parameter_paths": [
                    "parameters.heat.qf_a.working_day",
                    "parameters.heat.qf_a.holiday",
                    "parameters.heat.baset_heating.working_day",
                    "parameters.heat.baset_heating.holiday",
                    "parameters.heat.baset_cooling.working_day",
                    "parameters.heat.baset_cooling.holiday",
                ],
                "locators": [{"kind": "table", "label": "Table 1"}],
            }
        ]
        for scope in ("source", "values"):
            sc_d["assessment"]["findings"][scope] = {
                "conclusion": "unresolved",
                "note": "Pending verification.",
            }
        sc_d["assessment"]["findings"]["method"] = {
            "conclusion": "supported",
            "evidence_ids": ["day-leaf-comp"],
            "note": "Compilation covers every working_day and holiday leaf.",
        }
        for scope in ("name", "target", "place", "representativeness", "identity"):
            sc_d["assessment"]["findings"][scope]["evidence_ids"] = ["day-leaf-comp"]
        sc_d["assessment"]["evidence_revision"] = evidence_revision(sc_d)
        self.assertEqual(
            check_provenance({key_d: rec_d}, srcs_d, pls_d, {key_d: sc_d}), []
        )

        # Adding an uncovered bare hourly profile (heat.ahprof_24hr) to the same
        # unresolved zero-parameter_source compilation fixture must fail until
        # compilation evidence also covers the bare container.
        rec_dh = deepcopy(rec_d)
        rec_dh["parameters"]["heat"]["ahprof_24hr"] = {
            "working_day": {1: 0.5, 2: 0.5},
            "holiday": {1: 0.4, 2: 0.4},
        }
        sc_dh = deepcopy(sc_d)
        sc_dh["record_revision"] = canonical_revision(rec_dh)
        sc_dh["assessment"]["evidence_revision"] = evidence_revision(sc_dh)
        dh_errors = check_provenance({key_d: rec_dh}, srcs_d, pls_d, {key_d: sc_dh})
        self.assertTrue(
            any(
                "supported method finding does not cite covering evidence" in error
                for error in dh_errors
            ),
            dh_errors,
        )

        # A wholly internal, unreferenced assumed DayProfile with unresolved
        # source and values and a note-only supported method finding (no
        # evidence_ids) must NOT bypass the unresolved method-role check.
        rec_dn = deepcopy(rec_d)
        rec_dn["source"] = "unreferenced"
        rec_dn["method"] = "assumed"
        rec_dn.pop("parameter_provenance")
        sc_dn = deepcopy(sc_d)
        sc_dn["record_revision"] = canonical_revision(rec_dn)
        sc_dn["dependency_revisions"]["sources"] = {}
        sc_dn["assessment"]["method"] = "assumed"
        sc_dn["assessment"]["evidence"] = []
        for f_scope, finding in sc_dn["assessment"]["findings"].items():
            finding.pop("evidence_ids", None)
            if f_scope == "method":
                finding["conclusion"] = "supported"
                finding["note"] = "Note-only assumed method without evidence."
            elif f_scope in ("source", "values"):
                finding["conclusion"] = "unresolved"
                finding["note"] = "Pending verification."
            else:
                finding["note"] = "No external evidence."
        sc_dn["assessment"]["evidence_revision"] = evidence_revision(sc_dn)
        dn_errors = check_provenance({key_d: rec_dn}, srcs_d, pls_d, {key_d: sc_dn})
        self.assertTrue(
            any(
                "supported method finding does not cite covering evidence" in error
                for error in dn_errors
            ),
            dn_errors,
        )

        # In the same unresolved zero-parameter_source compilation case, an
        # unreferenced assumed DayProfile override still requires a note on
        # the supported method finding.
        rec_di = deepcopy(rec_d)
        rec_di["parameter_provenance"]["parameters.heat.baset_cooling"] = {
            "source": "unreferenced",
            "method": "assumed",
        }
        sc_di = deepcopy(sc_d)
        sc_di["record_revision"] = canonical_revision(rec_di)
        sc_di["assessment"]["findings"]["method"].pop("note", None)
        sc_di["assessment"]["evidence_revision"] = evidence_revision(sc_di)
        di_errors = check_provenance({key_d: rec_di}, srcs_d, pls_d, {key_d: sc_di})
        self.assertTrue(
            any("omits internal override justification" in error for error in di_errors),
            di_errors,
        )

        # Malformed unhashable scalar method override (e.g. method: [assumed])
        # must return validation errors cleanly without raising TypeError.
        key_u, rec_u, sc_u, srcs_u, pls_u = self._day_profile_fixture()
        rec_u["parameters"]["co2"] = {"minqfmetab": 75.0}
        rec_u["parameter_provenance"]["parameters.co2.minqfmetab"] = {
            "source": "unreferenced",
            "method": ["assumed"],
        }
        sc_u["record_revision"] = canonical_revision(rec_u)
        sc_u["assessment"]["evidence_revision"] = evidence_revision(sc_u)
        u_errors = check_provenance({key_u: rec_u}, srcs_u, pls_u, {key_u: sc_u})
        self.assertTrue(u_errors)
        self.assertFalse(signoff_eligible(sc_u, rec_u))

        # Renaming release-code-11 in London's unresolved zero-parameter_source
        # supported method finding must fail the legacy compilation pin.
        lon_sub = deepcopy(all_scs[lon_key])
        lon_sub["assessment"]["status"] = "unresolved"
        lon_sub["assessment"]["scientific_note"] = (
            "Primary sources unresolved; substituted compilation."
        )
        comp_item = deepcopy(
            next(
                item
                for item in lon_sub["assessment"]["evidence"]
                if item["id"] == "release-code-11"
            )
        )
        comp_item["id"] = "release-code-11-renamed"
        comp_item["locators"] = [comp_item["locators"][-1]]
        lon_sub["assessment"]["evidence"] = [comp_item]
        for scope in ("source", "values"):
            lon_sub["assessment"]["findings"][scope] = {
                "conclusion": "unresolved",
                "note": "Pending verification.",
            }
        lon_sub["assessment"]["findings"]["method"] = {
            "conclusion": "supported",
            "evidence_ids": ["release-code-11-renamed"],
            "note": "Substituted compilation.",
        }
        for scope in ("name", "target", "place", "representativeness", "identity"):
            lon_sub["assessment"]["findings"][scope]["evidence_ids"] = [
                "release-code-11-renamed"
            ]
        lon_sub["assessment"]["evidence_revision"] = evidence_revision(lon_sub)
        lon_sub_errors = check_provenance(
            all_recs, all_srcs, all_pls, {lon_key: lon_sub}
        )
        self.assertTrue(
            any(
                "supported method finding does not cite covering evidence" in error
                for error in lon_sub_errors
            ),
            lon_sub_errors,
        )

        # Mixed record without overrides (scalar DayProfile + ordinary numeric
        # scalar) with separate scoped parameter_source items: citing ONLY the
        # DayProfile item in supported source/values findings must fail.
        mix_sc_key = "records/anthropogenic/kyoto--paper1999--scalar-omit"
        mix_sc_rec = {
            "record": mix_sc_key,
            "schema_version": "2026.5",
            "target": "anthropogenic_emissions",
            "name": "Kyoto mixed DayProfile and scalar without overrides",
            "place": "kyoto",
            "representativeness": "site",
            "source": "paper1999",
            "method": "fitted",
            "parameters": {
                "heat": {"qf_a": {"working_day": 0.37, "holiday": 0.34}},
                "co2": {"minqfmetab": 75.0},
            },
        }
        mix_sc = fixture_sidecar()
        mix_sc["provenance_record"] = mix_sc_key
        mix_sc["record_revision"] = canonical_revision(mix_sc_rec)
        mix_sc["assessment"]["evidence"] = [
            {
                "id": "dp-only",
                "source": "paper1999",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.qf_a"],
                "locators": [{"kind": "table", "label": "Table 1"}],
            },
            {
                "id": "scalar-only",
                "source": "paper1999",
                "role": "parameter_source",
                "parameter_paths": ["parameters.co2.minqfmetab"],
                "locators": [{"kind": "table", "label": "Table 2"}],
            },
        ]
        for scope in ("name", "target", "place", "representativeness", "identity", "source", "values", "method"):
            mix_sc["assessment"]["findings"][scope]["evidence_ids"] = ["dp-only"]
        mix_sc["assessment"]["evidence_revision"] = evidence_revision(mix_sc)
        mix_sc_errors = check_provenance(
            {mix_sc_key: mix_sc_rec}, sources, places, {mix_sc_key: mix_sc}
        )
        self.assertTrue(
            any("does not cite covering evidence" in error for error in mix_sc_errors),
            mix_sc_errors,
        )
        self.assertFalse(signoff_eligible(mix_sc, mix_sc_rec))

        # Adding a representativeness override on heat.qf_a must NOT disable
        # finding-level scalar coverage checks.
        mix_sc_ovr_rec = deepcopy(mix_sc_rec)
        mix_sc_ovr_rec["parameter_provenance"] = {
            "parameters.heat.qf_a": {"representativeness": "site"}
        }
        mix_sc_ovr = deepcopy(mix_sc)
        mix_sc_ovr["record_revision"] = canonical_revision(mix_sc_ovr_rec)
        mix_sc_ovr["assessment"]["evidence_revision"] = evidence_revision(mix_sc_ovr)
        self.assertFalse(signoff_eligible(mix_sc_ovr, mix_sc_ovr_rec))

        # Evidence-first workflow: an unreferenced mixed record with newly
        # established publication evidence covering both the DayProfile and the
        # scalar passes with source=correction_required and values=supported.
        unref_corr_rec = deepcopy(mix_sc_rec)
        unref_corr_rec["source"] = "unreferenced"
        unref_corr_sc = deepcopy(mix_sc)
        unref_corr_sc["record_revision"] = canonical_revision(unref_corr_rec)
        unref_corr_sc["assessment"]["findings"]["source"] = {
            "conclusion": "correction_required",
            "evidence_ids": ["dp-only", "scalar-only"],
            "note": "Canonical record source needs updating from unreferenced.",
        }
        unref_corr_sc["assessment"]["findings"]["values"]["evidence_ids"] = [
            "dp-only",
            "scalar-only",
        ]
        unref_corr_sc["assessment"]["findings"]["method"]["evidence_ids"] = [
            "dp-only",
            "scalar-only",
        ]
        unref_corr_sc["assessment"]["evidence_revision"] = evidence_revision(
            unref_corr_sc
        )
        self.assertEqual(
            check_provenance(
                {mix_sc_key: unref_corr_rec},
                {**sources, "unreferenced": {"title": "Unreferenced", "type": "misc"}},
                places,
                {mix_sc_key: unref_corr_sc},
            ),
            [],
        )

        # Pending source correction must still reject conflicting scalar
        # evidence (two distinct sources claiming the same ordinary scalar).
        conf_corr_sc = deepcopy(unref_corr_sc)
        conf_corr_sc["dependency_revisions"]["sources"]["otherpaper"] = (
            canonical_revision(mix_ovr_sources["otherpaper"])
        )
        conf_corr_sc["assessment"]["evidence"].append(
            {
                "id": "scalar-conflict",
                "source": "otherpaper",
                "role": "parameter_source",
                "parameter_paths": ["parameters.co2.minqfmetab"],
                "locators": [{"kind": "table", "label": "Table 9"}],
            }
        )
        conf_corr_sc["assessment"]["evidence_revision"] = evidence_revision(
            conf_corr_sc
        )
        conf_corr_errors = check_provenance(
            {mix_sc_key: unref_corr_rec},
            {
                **mix_ovr_sources,
                "unreferenced": {"title": "Unreferenced", "type": "misc"},
            },
            places,
            {mix_sc_key: conf_corr_sc},
        )
        self.assertTrue(
            any(
                "supported values finding does not cite covering evidence" in error
                for error in conf_corr_errors
            ),
            conf_corr_errors,
        )

        # Malformed unhashable record identifier (list/dict) must not raise
        # TypeError inside _legacy_day_profile_exception / check_provenance.
        for bad_id in (["records/bad"], {"nested": "id"}):
            with self.subTest(bad_record_id=bad_id):
                bad_id_rec = deepcopy(mix_sc_rec)
                bad_id_rec["record"] = bad_id
                bad_id_sc = deepcopy(mix_sc)
                bad_id_errors = check_provenance(
                    {mix_sc_key: bad_id_rec}, sources, places, {mix_sc_key: bad_id_sc}
                )
                self.assertTrue(bad_id_errors)


if __name__ == "__main__":
    unittest.main()
