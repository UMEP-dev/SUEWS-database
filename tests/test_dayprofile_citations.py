"""Regression tests for scalar DayProfile citation and provenance support."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_site import params_table  # noqa: E402
from check_db import (  # noqa: E402
    export_ref_leaf_paths,
    load_all,
    load_applicable_scales,
    load_urban_settings,
    parameter_provenance_errors,
    suews_configuration_fragment,
    wrap_ref,
)
from export_record import assemble, deep_merge  # noqa: E402
from provenance import (  # noqa: E402
    _parameter_source_aligned,
    canonical_revision,
    check_provenance,
    evidence_revision,
    load_provenance_sidecars,
    signoff_eligible,
)


SOURCES = {
    "ward2016": {
        "author": "Ward, H. C.; Kotthaus, S.; Järvi, L.; Grimmond, C. S. B.",
        "year": 2016,
        "doi": "10.1016/j.uclim.2016.05.001",
    },
    "jarvi2011": {
        "author": "Järvi, L., Grimmond, C. S. B., & Christen, A.",
        "year": 2011,
        "doi": "10.1016/j.jhydrol.2011.10.001",
    },
    "other2020": {"doi": "10.0000/other"},
    "unreferenced": {"title": "Unreferenced"},
}
PLACES = {"london": {"name": "London"}}
RECORD_KEY = "records/anthropogenic/test--mixed"


def _mixed_dayprofile_record():
    return {
        "record": RECORD_KEY,
        "schema_version": "2026.5",
        "target": "anthropogenic_emissions",
        "name": "Test mixed anthropogenic record",
        "place": "london",
        "representativeness": "site",
        "source": "ward2016",
        "method": "fitted",
        "parameters": {
            "context": {"qf_model": 2},
            "heat": {
                "qf_a": {"working_day": 0.3743, "holiday": 0.3412},
                "baset_heating": {"working_day": 18.2, "holiday": 18.2},
            },
        },
        "parameter_provenance": {
            "parameters.heat.baset_heating": {
                "source": "jarvi2011",
                "method": "literature",
                "representativeness": "generic",
            }
        },
    }


def _sidecar_for(record, evidence, source_conclusion="supported"):
    dep_sources = {}
    for key in {record["source"]} | {
        o["source"]
        for o in record.get("parameter_provenance", {}).values()
        if "source" in o
    } | {item["source"] for item in evidence if "source" in item}:
        if key != "unreferenced":
            dep_sources[key] = canonical_revision(SOURCES[key])
    eids = [item["id"] for item in evidence]
    findings = {
        scope: {
            "conclusion": source_conclusion if scope == "source" else "supported",
            "evidence_ids": eids,
            "note": "Test fixture.",
        }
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
    sidecar = {
        "provenance_record": record["record"],
        "review_type": "evidence",
        "provenance_format_version": "1.0",
        "record_revision": canonical_revision(record),
        "dependency_revisions": {
            "sources": dep_sources,
            "places": {"london": canonical_revision(PLACES["london"])},
            "records": {},
        },
        "assessment": {
            "status": "agent_assessed",
            "assessed_at": "2026-12-17T00:00:00Z",
            "assessor": {"kind": "agent", "name": "test", "version": "1.0"},
            "method": "fitted",
            "findings": findings,
            "evidence": evidence,
            "scientific_note": "Test fixture.",
        },
        "verification": {"attestations": []},
    }
    sidecar["assessment"]["evidence_revision"] = evidence_revision(sidecar)
    return sidecar


class DayProfileCitationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records, cls.sources, cls.places = load_all()
        cls.sidecars, _ = load_provenance_sidecars()
        cls.urban_settings = load_urban_settings()
        cls.applicable_scales = load_applicable_scales()

    def test_scalar_dayprofile_exports_sibling_ref_with_bare_numbers(self):
        rec = _mixed_dayprofile_record()
        errors = parameter_provenance_errors(
            RECORD_KEY,
            rec,
            SOURCES,
            PLACES,
            self.urban_settings,
            self.applicable_scales,
        )
        self.assertEqual(errors, [])

        frag = suews_configuration_fragment(rec, SOURCES)
        qf_a = frag["heat"]["qf_a"]
        baset = frag["heat"]["baset_heating"]
        self.assertEqual(qf_a["working_day"], 0.3743)
        self.assertEqual(qf_a["holiday"], 0.3412)
        self.assertEqual(qf_a["ref"]["ID"], RECORD_KEY)
        self.assertEqual(qf_a["ref"]["desc"], "Ward et al. (2016)")
        self.assertEqual(baset["working_day"], 18.2)
        self.assertEqual(baset["holiday"], 18.2)
        self.assertEqual(baset["ref"]["ID"], RECORD_KEY)
        self.assertEqual(baset["ref"]["desc"], "Jarvi et al. (2011)")
        self.assertIsNot(qf_a["ref"], baset["ref"])

    def test_one_sided_and_none_dayprofile_supported_and_child_paths_rejected(self):
        rec = _mixed_dayprofile_record()
        rec["parameters"]["heat"]["baset_cooling"] = {
            "working_day": 18.2,
            "holiday": None,
        }
        rec["parameters"]["heat"]["qf_b"] = {"working_day": 0.0}
        rec["parameter_provenance"] = {
            "parameters.heat.baset_cooling": {"source": "jarvi2011"},
            "parameters.heat.qf_b": {"source": "jarvi2011"},
        }
        self.assertEqual(
            parameter_provenance_errors(
                RECORD_KEY,
                rec,
                SOURCES,
                PLACES,
                self.urban_settings,
                self.applicable_scales,
            ),
            [],
        )

        # Day-level child path and source_bounds on a DayProfile are rejected.
        for bad in (
            {"parameters.heat.qf_a.working_day": {"source": "ward2016"}},
            {
                "parameters.heat.qf_a": {
                    "source_bounds": {
                        "minimum": 0.1,
                        "maximum": 0.5,
                        "active_role": "within",
                    }
                }
            },
        ):
            rec["parameter_provenance"] = bad
            errors = parameter_provenance_errors(
                RECORD_KEY,
                rec,
                SOURCES,
                PLACES,
                self.urban_settings,
                self.applicable_scales,
            )
            self.assertTrue(errors, bad)

    def test_deep_merge_replaces_dayprofile_atomically_without_ref_aliasing(self):
        rec = _mixed_dayprofile_record()
        rec.pop("parameter_provenance")
        region = {
            "archetype": "archetypes/regions/test",
            "schema_version": "2026.5",
            "target": "site",
            "name": "Test region",
            "uses": {"anthropogenic_emissions": RECORD_KEY},
            "parameters": {
                "anthropogenic_emissions": {
                    "heat": {"baset_heating": {"working_day": 7}}
                }
            },
        }
        frag = assemble(
            "archetypes/regions/test",
            {RECORD_KEY: rec, "archetypes/regions/test": region},
            SOURCES,
        )
        heat = frag["anthropogenic_emissions"]["heat"]
        # Atomic replacement: holiday from base is not left under override's ref.
        self.assertEqual(
            heat["baset_heating"],
            {
                "working_day": 7,
                "ref": {
                    "ID": "archetypes/regions/test",
                    "desc": "SUEWS-database record (currently unreferenced in database)",
                },
            },
        )
        # Sibling qf_a ref is not mutated by merging baset_heating.
        self.assertEqual(heat["qf_a"]["ref"]["desc"], "Ward et al. (2016)")

        # Hourly profile sides (no ref) still merge recursively under one key.
        merged = deep_merge(
            {"ahprof_24hr": {"working_day": {1: 0.5}}},
            {"ahprof_24hr": {"holiday": {1: 0.4}}},
        )
        self.assertEqual(
            merged,
            {"ahprof_24hr": {"working_day": {1: 0.5}, "holiday": {1: 0.4}}},
        )

    def test_existing_mixed_anthropogenic_sidecars_remain_compatible(self):
        for key in (
            "records/anthropogenic/london--unreferenced",
            "records/anthropogenic/swindon--ward2013",
        ):
            with self.subTest(record=key):
                rec = self.records[key]
                sidecar = self.sidecars[key]
                self.assertTrue(
                    _parameter_source_aligned(rec, sidecar["assessment"])
                )
                self.assertTrue(signoff_eligible(sidecar, rec))
                frag = suews_configuration_fragment(rec, self.sources)
                self.assertEqual(frag["heat"]["qf_a"]["ref"]["ID"], key)

    def test_dayprofile_provenance_alignment_and_day_level_checks(self):
        rec = _mixed_dayprofile_record()
        # Both profile-level and paired day-level parameter_paths succeed.
        valid_evidence = [
            {
                "id": "w",
                "source": "ward2016",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.qf_a"],
                "locators": [{"kind": "table", "label": "Table 3"}],
            },
            {
                "id": "j",
                "source": "jarvi2011",
                "role": "parameter_source",
                "parameter_paths": [
                    "parameters.heat.baset_heating.working_day",
                    "parameters.heat.baset_heating.holiday",
                ],
                "locators": [{"kind": "table", "label": "Table 2b"}],
            },
        ]
        sidecar = _sidecar_for(rec, valid_evidence)
        self.assertEqual(
            check_provenance(
                {RECORD_KEY: rec}, SOURCES, PLACES, {RECORD_KEY: sidecar}
            ),
            [],
        )
        self.assertTrue(signoff_eligible(sidecar, rec))

        # Missing holiday coverage fails alignment.
        missing_holiday = deepcopy(valid_evidence)
        missing_holiday[1]["parameter_paths"] = [
            "parameters.heat.baset_heating.working_day"
        ]
        self.assertFalse(
            _parameter_source_aligned(rec, {"method": "fitted", "evidence": missing_holiday})
        )

        # Missing whole-profile coverage fails alignment.
        self.assertFalse(
            _parameter_source_aligned(rec, {"method": "fitted", "evidence": [valid_evidence[1]]})
        )

        # Conflicting day-level sources (working_day vs holiday) fail alignment.
        conflict = deepcopy(missing_holiday) + [
            {
                "id": "o",
                "source": "other2020",
                "role": "parameter_source",
                "parameter_paths": ["parameters.heat.baset_heating.holiday"],
                "locators": [{"kind": "text", "label": "p. 1"}],
            }
        ]
        self.assertFalse(
            _parameter_source_aligned(rec, {"method": "fitted", "evidence": conflict})
        )

        # Unscoped evidence overclaims the overridden DayProfile.
        overclaim = deepcopy(valid_evidence)
        overclaim[0].pop("parameter_paths")
        self.assertFalse(
            _parameter_source_aligned(rec, {"method": "fitted", "evidence": overclaim})
        )

        # Internal assumed DayProfile with source: unreferenced passes only when uncovered.
        internal_rec = _mixed_dayprofile_record()
        internal_rec["parameter_provenance"]["parameters.heat.baset_heating"] = {
            "source": "unreferenced",
            "method": "assumed",
        }
        self.assertTrue(
            _parameter_source_aligned(
                internal_rec, {"method": "fitted", "evidence": [valid_evidence[0]]}
            )
        )
        self.assertFalse(
            _parameter_source_aligned(
                internal_rec, {"method": "fitted", "evidence": valid_evidence}
            )
        )

    def test_hourly_weekly_and_non_scalar_mappings_are_excluded(self):
        rec = {
            "parameters": {
                "hourly": {"working_day": {1: 0.5, 2: 0.6}, "holiday": {1: 0.4}},
                "daywat": {"monday": 1.0, "tuesday": 1.0},
                "daywatper": {"monday": 0.5},
                "context": {"nested": {"working_day": 1.0, "holiday": 2.0}},
                "flags": {"working_day": True, "holiday": False},
                "labels": {"working_day": "a", "holiday": "b"},
                "empty": {},
            }
        }
        self.assertEqual(export_ref_leaf_paths(rec), set())
        ref = {"ID": "ward2016", "DOI": None, "desc": None}
        wrapped = wrap_ref(rec["parameters"], lambda path: ref)
        for key in ("hourly", "daywat", "daywatper", "flags", "labels", "empty"):
            self.assertNotIn("ref", wrapped[key], key)

    def test_params_table_labels_dayprofile_child_rows(self):
        rec = _mixed_dayprofile_record()
        params = {k: v for k, v in rec["parameters"].items() if k != "context"}
        html = params_table(
            params,
            "anthropogenic_emissions",
            rec=rec,
            sources=self.sources,
        )
        self.assertIn("source/jarvi2011.html", html)
        self.assertEqual(html.count("parameters.heat.baset_heating"), 2)
        self.assertNotIn("source/ward2016.html", html)


if __name__ == "__main__":
    unittest.main()
