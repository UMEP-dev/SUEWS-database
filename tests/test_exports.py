from copy import deepcopy
import io
from pathlib import Path
import subprocess
import sys
import types
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from check_db import (  # noqa: E402
    load_all,
    parameter_structure_errors,
    suews_configuration_fragment,
    supy_check,
    wrap_ref,
)
import export_record  # noqa: E402
from export_record import assemble, deep_merge  # noqa: E402

try:
    from supy.data_model.core.human_activity import CO2Params as _SUPY_CO2_PARAMS
    from supy.data_model.core.profile import DayProfile as _SUPY_DAY_PROFILE
except ImportError:
    _SUPY_CO2_PARAMS = None
    _SUPY_DAY_PROFILE = None


class ExportCompatibilityTests(unittest.TestCase):
    CASES = {
        "records/surfaces/grass/helsinki--jarvi2014--phenology": (
            "export-grass-phenology.yml"
        ),
        "archetypes/surfaces/bldgs/helsinki--kumpula": (
            "export-helsinki-kumpula.yml"
        ),
    }

    def test_representative_exports_are_byte_equivalent(self):
        for record, golden_name in self.CASES.items():
            with self.subTest(record=record):
                result = subprocess.run(
                    [sys.executable, "scripts/export_record.py", record],
                    cwd=ROOT,
                    check=True,
                    capture_output=True,
                )
                # export_record.py uses print() around a newline-terminated
                # YAML dump, so stdout has one intentional extra final newline.
                expected = (
                    ROOT / "tests/golden" / golden_name
                ).read_bytes() + b"\n"
                self.assertEqual(result.stdout, expected)

    def test_check_db_import_keeps_provenance_dependencies_lazy(self):
        code = (
            "import pathlib,sys; "
            "sys.path.insert(0, str(pathlib.Path('scripts').resolve())); "
            "import check_db; "
            "assert 'provenance' not in sys.modules; "
            "assert len(check_db.load_all()) == 3"
        )
        subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )

    def test_region_export_includes_nested_surfaces_and_profiles(self):
        records, sources, _ = load_all()
        fragment = assemble(
            "archetypes/regions/southern-south-america", records, sources
        )

        self.assertEqual(
            set(fragment["land_cover"]),
            {"paved", "bldgs", "bsoil", "grass", "evetr", "dectr", "water"},
        )
        self.assertIn("snow_profile_24hr", fragment["snow"])
        self.assertIn("working_day", fragment["irrigation"]["wuprofm_24hr"])
        self.assertIn("holiday", fragment["irrigation"]["wuprofa_24hr"])

    def test_construction_designations_are_preserved_in_direct_exports(self):
        records, sources, _ = load_all()
        for path, rec in records.items():
            if rec.get("target") != "construction":
                continue
            with self.subTest(path=path):
                fragment = assemble(path, records, sources)
                for side in ("roof", "wall"):
                    field = f"{side}_insulation_layer"
                    self.assertEqual(
                        fragment[field]["value"], rec["parameters"][field]
                    )
                    self.assertEqual(
                        [layer.get("material") for layer in fragment[side]],
                        [layer.get("material") for layer in rec["parameters"][side]],
                    )
                self.assertNotIn("thermal_layers", fragment)
                self.assertNotIn("vertical_layers", fragment)

    def test_archetype_export_does_not_compile_construction_designations(self):
        records, sources, _ = load_all()
        path = "archetypes/surfaces/bldgs/helsinki--kumpula"
        construction = records[path]["uses"]["construction"]
        before = assemble(path, records, sources)
        changed = deepcopy(records)
        for side in ("roof", "wall"):
            changed[construction]["parameters"][f"{side}_insulation_layer"] = 6
        self.assertEqual(assemble(path, changed, sources), before)
        self.assertNotIn("roof_insulation_layer", before)
        self.assertNotIn("wall_insulation_layer", before)

    def test_country_export_inherits_region_and_attaches_local_profiles(self):
        records, sources, _ = load_all()
        fragment = assemble("archetypes/countries/ecuador", records, sources)

        self.assertIn("land_cover", fragment)
        self.assertIn("snow", fragment)
        self.assertIn(
            "traffprof_24hr", fragment["anthropogenic_emissions"]["co2"]
        )
        self.assertIn(
            "humactivity_24hr", fragment["anthropogenic_emissions"]["co2"]
        )

    def test_country_export_honours_profile_side_selection(self):
        records, sources, _ = load_all()
        fragment = assemble("archetypes/countries/iceland", records, sources)

        anthropogenic_heat = fragment["anthropogenic_emissions"]["heat"]
        self.assertEqual(set(anthropogenic_heat["ahprof_24hr"]), {"holiday"})
        self.assertEqual(
            anthropogenic_heat["ahprof_24hr"]["holiday"],
            records[
                "records/profiles/energy-use/helsinki--jarvi2019--energy-use"
            ]["parameters"]["holiday"],
        )

    def test_anthropogenic_day_profile_export_keeps_day_scalars_bare_with_sibling_ref(
        self,
    ):
        records, sources, _ = load_all()
        fragment = assemble(
            "records/anthropogenic/london--ward2016", records, sources
        )
        for field in ("qf_a", "qf_b", "qf_c"):
            profile = fragment["heat"][field]
            self.assertEqual(set(profile), {"working_day", "holiday", "ref"})
            self.assertIsInstance(profile["working_day"], (int, float))
            self.assertIsInstance(profile["holiday"], (int, float))
            self.assertEqual(profile["ref"]["ID"], "ward2016")

    def test_day_profile_override_is_atomic_and_does_not_alias_siblings(self):
        child = {
            "record": "records/anthropogenic/test-child",
            "schema_version": "2026.5",
            "target": "anthropogenic_emissions",
            "name": "Test child",
            "place": "london",
            "representativeness": "site",
            "source": "ward2016",
            "parameters": {
                "heat": {
                    "qf_a": {"working_day": 0.37, "holiday": 0.34},
                    "baset_heating": {"working_day": 18.2, "holiday": 18.2},
                }
            },
        }
        parent = {
            "archetype": "archetypes/regions/test-parent",
            "schema_version": "2026.5",
            "target": "site",
            "name": "Test parent",
            "uses": {"anthropogenic_emissions": "records/anthropogenic/test-child"},
            "parameters": {
                "anthropogenic_emissions": {
                    "heat": {
                        "baset_heating": {"working_day": 7, "holiday": 7},
                    }
                }
            },
        }
        sources = {
            "ward2016": {"doi": "10.1016/j.uclim.2016.05.001"},
        }
        fragment = assemble(
            "archetypes/regions/test-parent",
            {
                "records/anthropogenic/test-child": child,
                "archetypes/regions/test-parent": parent,
            },
            sources,
        )
        heat = fragment["anthropogenic_emissions"]["heat"]
        # Sibling qf_a keeps child's ward2016 citation untouched.
        self.assertEqual(heat["qf_a"]["ref"]["ID"], "ward2016")
        self.assertEqual(heat["baset_heating"]["working_day"], 7)
        self.assertEqual(heat["baset_heating"]["holiday"], 7)
        self.assertIsNone(heat["baset_heating"]["ref"]["ID"])

        # Partial replacement (uncited over cited, omitting holiday) must fail
        # rather than dropping holiday or retaining a stale citation.
        partial_uncited_over_cited = deepcopy(parent)
        partial_uncited_over_cited["parameters"]["anthropogenic_emissions"]["heat"][
            "baset_heating"
        ] = {"working_day": 7}
        with self.assertRaises(ValueError):
            assemble(
                "archetypes/regions/test-parent",
                {
                    "records/anthropogenic/test-child": child,
                    "archetypes/regions/test-parent": partial_uncited_over_cited,
                },
                sources,
            )

        ref_a = {"ID": "ward2016", "DOI": "10.1016/j.uclim.2016.05.001", "desc": "london, site"}
        ref_b = {"ID": "jarvi2011", "DOI": "10.1016/j.jhydrol.2011.10.001", "desc": "generic"}

        # Direct deep_merge coverage for both missing-day directions and all
        # cited/uncited combinations.
        for label, base_dp, override_dp in (
            (
                "cited_missing_holiday_diff_ref",
                {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)},
                {"working_day": 7, "ref": dict(ref_b)},
            ),
            (
                "cited_missing_working_day_diff_ref",
                {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)},
                {"holiday": 7, "ref": dict(ref_b)},
            ),
            (
                "cited_missing_holiday_over_uncited",
                {"working_day": 18.2, "holiday": 18.2},
                {"working_day": 7, "ref": dict(ref_b)},
            ),
            (
                "cited_missing_working_day_over_uncited",
                {"working_day": 18.2, "holiday": 18.2},
                {"holiday": 7, "ref": dict(ref_b)},
            ),
            (
                "uncited_missing_working_day_over_cited",
                {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)},
                {"holiday": 7},
            ),
        ):
            with self.subTest(case=label):
                with self.assertRaisesRegex(ValueError, "partial DayProfile override"):
                    deep_merge({"baset_heating": base_dp}, {"baset_heating": override_dp})

        # Standalone and nested incomplete scalar DayProfiles (cited or
        # uncited, in either missing-day direction) must be rejected through
        # both deep_merge and assemble so they cannot silently acquire SuPy's
        # 1.0/0.0 placeholder defaults.
        for incomplete in (
            {"working_day": 7, "ref": dict(ref_b)},
            {"holiday": 7, "ref": dict(ref_b)},
            {"working_day": 7},
            {"holiday": 7},
            {"working_day": 7, "holiday": None},
        ):
            with self.subTest(standalone=incomplete):
                with self.assertRaisesRegex(ValueError, "incomplete scalar DayProfile"):
                    deep_merge({}, {"baset_heating": incomplete})
                with self.assertRaisesRegex(ValueError, "incomplete scalar DayProfile"):
                    deep_merge({}, {"heat": {"baset_heating": incomplete}})

        # Malformed standalone scalar DayProfile mappings must also be rejected
        # on known DayProfile fields through both deep_merge and assemble.
        for label, bad_standalone in (
            ("empty_dict", {}),
            ("string_day", {"working_day": "7"}),
            ("extra_key", {"working_day": 7, "extra": 1}),
            ("ref_only", {"ref": dict(ref_a)}),
            ("embedded_ref_on_complete", {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_b)}),
        ):
            with self.subTest(standalone_malformed=label):
                if label != "embedded_ref_on_complete":
                    with self.assertRaises(ValueError):
                        deep_merge({}, {"heat": {"baset_heating": bad_standalone}})
                bad_rec = deepcopy(child)
                bad_rec["parameters"]["heat"]["baset_heating"] = bad_standalone
                with self.assertRaises(ValueError):
                    assemble(
                        "records/anthropogenic/test-child",
                        {"records/anthropogenic/test-child": bad_rec},
                        sources,
                    )

        incomplete_record = deepcopy(child)
        incomplete_record["parameters"]["heat"]["baset_heating"] = {
            "working_day": 18.2
        }
        with self.assertRaises(ValueError):
            assemble(
                "records/anthropogenic/test-child",
                {"records/anthropogenic/test-child": incomplete_record},
                sources,
            )

        # Malformed overrides (RefValue scalar, numeric strings, extra keys,
        # booleans, nulls, non-mapping values, or ref-only replacements) over
        # an existing DayProfile must be rejected rather than retaining stale
        # citations or replacing the profile with SuPy defaults.
        for label, bad_override in (
            ("ref_value_scalar", {"value": 7, "ref": dict(ref_b)}),
            ("string_day_value", {"working_day": "7"}),
            ("ref_only", {"ref": dict(ref_b)}),
            ("extra_key", {"working_day": 7, "holiday": 7, "extra": 1}),
            ("bool_day_value", {"working_day": True, "holiday": False}),
            ("null_day_value", {"working_day": 7, "holiday": None}),
            ("scalar_value", 7),
        ):
            with self.subTest(malformed=label):
                with self.assertRaisesRegex(
                    ValueError, "invalid DayProfile override"
                ):
                    deep_merge(
                        {
                            "baset_heating": {
                                "working_day": 18.2,
                                "holiday": 18.2,
                                "ref": dict(ref_a),
                            }
                        },
                        {"baset_heating": bad_override},
                    )

        for label, bad_override in (
            ("scalar_number", 7),
            ("string_day_value", {"working_day": "7"}),
            ("extra_key", {"working_day": 7, "holiday": 7, "extra": 1}),
            ("empty_dict", {}),
            ("ref_only", {"ref": dict(ref_b)}),
        ):
            with self.subTest(assemble_malformed=label):
                bad_parent = deepcopy(parent)
                bad_parent["parameters"]["anthropogenic_emissions"]["heat"][
                    "baset_heating"
                ] = bad_override
                with self.assertRaises(ValueError):
                    assemble(
                        "archetypes/regions/test-parent",
                        {
                            "records/anthropogenic/test-child": child,
                            "archetypes/regions/test-parent": bad_parent,
                        },
                        sources,
                    )

        # Partial replacement with identical citation status and ref preserves
        # the untouched day value (in both directions, cited and uncited).
        merged_cited_wd = deep_merge(
            {"baset_heating": {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)}},
            {"baset_heating": {"working_day": 7, "ref": dict(ref_a)}},
        )["baset_heating"]
        self.assertEqual(merged_cited_wd["working_day"], 7)
        self.assertEqual(merged_cited_wd["holiday"], 18.2)
        self.assertEqual(merged_cited_wd["ref"], ref_a)

        merged_cited_hol = deep_merge(
            {"baset_heating": {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)}},
            {"baset_heating": {"holiday": 9, "ref": dict(ref_a)}},
        )["baset_heating"]
        self.assertEqual(merged_cited_hol["working_day"], 18.2)
        self.assertEqual(merged_cited_hol["holiday"], 9)
        self.assertEqual(merged_cited_hol["ref"], ref_a)

        merged_uncited = deep_merge(
            {"baset_heating": {"working_day": 18.2, "holiday": 18.2}},
            {"baset_heating": {"working_day": 7}},
        )["baset_heating"]
        self.assertEqual(merged_uncited, {"working_day": 7, "holiday": 18.2})

        # Complete uncited replacement over a cited profile drops the stale ref.
        replaced_uncited = deep_merge(
            {"baset_heating": {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)}},
            {"baset_heating": {"working_day": 7, "holiday": 7}},
        )["baset_heating"]
        self.assertEqual(replaced_uncited, {"working_day": 7, "holiday": 7})

        # Root-level deep_merge applies the same atomic, partial, and
        # citation-only guards directly on DayProfile mappings.
        with self.assertRaisesRegex(ValueError, "invalid DayProfile override"):
            deep_merge(
                {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)},
                {"ref": dict(ref_b)},
            )
        with self.assertRaisesRegex(ValueError, "partial DayProfile override"):
            deep_merge(
                {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)},
                {"working_day": 7, "ref": dict(ref_b)},
            )
        with self.assertRaisesRegex(ValueError, "incomplete scalar DayProfile"):
            deep_merge({}, {"working_day": 7, "ref": dict(ref_a)})
        root_same = deep_merge(
            {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)},
            {"working_day": 7, "ref": dict(ref_a)},
        )
        self.assertEqual(
            root_same, {"working_day": 7, "holiday": 18.2, "ref": ref_a}
        )
        root_uncited = deep_merge(
            {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)},
            {"working_day": 7, "holiday": 7},
        )
        self.assertEqual(root_uncited, {"working_day": 7, "holiday": 7})

        # List-contained scalar DayProfiles (bare or wrapped in a RefValue)
        # are rejected in deep_merge and assemble so list entries cannot emit
        # unverified profile citations.
        for bad_list in (
            [{"working_day": 18.2, "holiday": 18.2}],
            [{"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)}],
            [{"baset_heating": {"working_day": 18.2, "holiday": 18.2}}],
        ):
            with self.subTest(bad_list=bad_list):
                with self.assertRaisesRegex(ValueError, "inside a list"):
                    deep_merge({}, {"items": bad_list})
                with self.assertRaisesRegex(ValueError, "inside a list"):
                    deep_merge({}, {"items": {"value": bad_list, "ref": dict(ref_a)}})
                with self.assertRaisesRegex(ValueError, "inside a list"):
                    deep_merge({}, {"value": bad_list, "ref": dict(ref_a)})

        # Scalar DayProfiles wrapped inside a RefValue dict are rejected at
        # both root and nested positions — including when merged incrementally
        # into an existing RefValue — while numeric-list RefValues merge
        # cleanly.
        with self.assertRaisesRegex(ValueError, "wrapped inside a RefValue"):
            deep_merge(
                {},
                {
                    "baset": {
                        "value": {"working_day": 18.2, "holiday": 18.2},
                        "ref": dict(ref_a),
                    }
                },
            )
        with self.assertRaisesRegex(ValueError, "wrapped inside a RefValue"):
            deep_merge(
                {},
                {
                    "value": {"working_day": 18.2, "holiday": 18.2},
                    "ref": dict(ref_a),
                },
            )
        existing_ref = {"value": 7, "ref": dict(ref_a)}
        with self.assertRaisesRegex(ValueError, "wrapped inside a RefValue"):
            deep_merge(
                existing_ref,
                {"value": {"working_day": 18.2, "holiday": 18.2}},
            )
        self.assertEqual(existing_ref, {"value": 7, "ref": ref_a})
        with self.assertRaisesRegex(ValueError, "wrapped inside a RefValue"):
            deep_merge(
                {"value": {"working_day": 18.2, "holiday": 18.2}},
                {"ref": dict(ref_a)},
            )
        nested_existing = {"baset": {"value": 7, "ref": dict(ref_a)}}
        with self.assertRaisesRegex(ValueError, "wrapped inside a RefValue"):
            deep_merge(
                nested_existing,
                {"baset": {"value": {"working_day": 18.2, "holiday": 18.2}}},
            )
        self.assertEqual(nested_existing, {"baset": {"value": 7, "ref": ref_a}})
        with self.assertRaisesRegex(ValueError, "inside a list"):
            deep_merge(
                {"value": 7, "ref": dict(ref_a)},
                {"value": [{"working_day": 18.2, "holiday": 18.2}]},
            )

        # Partial RefValue overrides must fail before mutation in both
        # directions (root and nested) so stale citations cannot linger and
        # existing values cannot be silently reattributed.
        ref_b = {"ID": "other", "DOI": None, "desc": "Other"}
        for label, base_node, extra_node in (
            ("root_value_only", {"value": 7, "ref": dict(ref_a)}, {"value": 9}),
            ("root_ref_only", {"value": 7, "ref": dict(ref_a)}, {"ref": dict(ref_b)}),
            (
                "root_extra_field",
                {"value": 7, "ref": dict(ref_a)},
                {"other": 1},
            ),
            ("root_attach_ref", {"value": 7}, {"ref": dict(ref_b)}),
            ("root_attach_value", {"ref": dict(ref_a)}, {"value": 9}),
            (
                "nested_value_only",
                {"alb": {"value": 7, "ref": dict(ref_a)}},
                {"alb": {"value": 9}},
            ),
            (
                "nested_ref_only",
                {"alb": {"value": 7, "ref": dict(ref_a)}},
                {"alb": {"ref": dict(ref_b)}},
            ),
            (
                "nested_attach_ref",
                {"alb": {"value": 7}},
                {"alb": {"ref": dict(ref_b)}},
            ),
            (
                "multi_key_sibling_unmutated",
                {"x": 1, "alb": {"value": 7, "ref": dict(ref_a)}},
                {"x": 2, "alb": {"value": 9}},
            ),
        ):
            with self.subTest(partial_ref_value=label):
                snapshot = deepcopy(base_node)
                with self.assertRaisesRegex(ValueError, "partial RefValue override"):
                    deep_merge(base_node, extra_node)
                self.assertEqual(base_node, snapshot)

        # Same-citation partial DayProfile merge must deep-copy nested ref
        # metadata so mutating the merged result does not alias override["ref"].
        nested_ref = {"ID": "a", "meta": {"tags": ["initial"]}}
        partial_base = {
            "baset_heating": {
                "working_day": 18.2,
                "holiday": 18.2,
                "ref": deepcopy(nested_ref),
            }
        }
        partial_override = {
            "baset_heating": {
                "working_day": 19.0,
                "ref": nested_ref,
            }
        }
        merged_partial = deep_merge(partial_base, partial_override)
        merged_partial["baset_heating"]["ref"]["meta"]["tags"].append("mutated")
        self.assertEqual(nested_ref["meta"]["tags"], ["initial"])

        # Scalar DayProfile overrides must never overwrite known hourly profile
        # fields or existing indexed schedules (including during site-archetype
        # assembly), and oversized integers (10**309) must raise ValueError
        # cleanly rather than OverflowError.
        hourly_sched = {
            "working_day": {1: 0.5, 2: 0.5},
            "holiday": {1: 0.4, 2: 0.4},
        }
        for label, base_obj, extra_obj in (
            (
                "known_hourly_field_empty_base",
                {},
                {"heat": {"ahprof_24hr": {"working_day": 1.0, "holiday": 2.0}}},
            ),
            (
                "known_hourly_field_existing",
                {"heat": {"ahprof_24hr": deepcopy(hourly_sched)}},
                {
                    "heat": {
                        "ahprof_24hr": {
                            "working_day": 1.0,
                            "holiday": 2.0,
                            "ref": dict(ref_a),
                        }
                    }
                },
            ),
            (
                "arbitrary_existing_indexed_nested",
                {"profile_appliance": deepcopy(hourly_sched)},
                {"profile_appliance": {"working_day": 1.0, "holiday": 2.0}},
            ),
            (
                "arbitrary_existing_indexed_root",
                deepcopy(hourly_sched),
                {"working_day": 1.0, "holiday": 2.0},
            ),
            (
                "known_hourly_field_extra_public_holiday",
                {"heat": {"ahprof_24hr": deepcopy(hourly_sched)}},
                {
                    "heat": {
                        "ahprof_24hr": {
                            "working_day": 1.0,
                            "holiday": 2.0,
                            "public_holiday": 3.0,
                        }
                    }
                },
            ),
            (
                "arbitrary_indexed_extra_public_holiday_nested",
                {"profile_appliance": deepcopy(hourly_sched)},
                {
                    "profile_appliance": {
                        "working_day": 1.0,
                        "holiday": 2.0,
                        "public_holiday": 3.0,
                    }
                },
            ),
            (
                "arbitrary_indexed_extra_public_holiday_root",
                deepcopy(hourly_sched),
                {"working_day": 1.0, "holiday": 2.0, "public_holiday": 3.0},
            ),
            (
                "ref_value_over_known_hourly_field",
                {"heat": {"ahprof_24hr": deepcopy(hourly_sched)}},
                {"heat": {"ahprof_24hr": {"value": 7, "ref": dict(ref_a)}}},
            ),
            (
                "scalar_over_known_hourly_field",
                {"heat": {"ahprof_24hr": deepcopy(hourly_sched)}},
                {"heat": {"ahprof_24hr": 7}},
            ),
            (
                "ref_value_over_arbitrary_indexed_nested",
                {"profile_appliance": deepcopy(hourly_sched)},
                {"profile_appliance": {"value": 7, "ref": dict(ref_a)}},
            ),
            (
                "ref_value_over_arbitrary_indexed_root",
                deepcopy(hourly_sched),
                {"value": 7, "ref": dict(ref_a)},
            ),
            (
                "hourly_field_without_day_sides",
                {},
                {"heat": {"ahprof_24hr": {"value": 7}}},
            ),
            (
                "hourly_field_value_only_over_existing",
                {"ahprof_24hr": {"working_day": {1: 0.5}}},
                {"ahprof_24hr": {"value": 7}},
            ),
            (
                "new_arbitrary_indexed_with_extra_value",
                {},
                {"custom_schedule": {"working_day": {1: 0.5}, "value": 7}},
            ),
            *(
                (
                    f"new_ten_minute_{tm_field}",
                    {},
                    {"stebbs": {tm_field: {"working_day": 1.0, "holiday": 2.0}}},
                )
                for tm_field in (
                    "profile_appliance",
                    "profile_flow_hot_water",
                    "profile_metabolism",
                    "profile_setpoint_temperature_cooling_air",
                    "profile_setpoint_temperature_heating_air",
                )
            ),
            (
                "hourly_field_nested_scalar_in_public_holiday",
                {},
                {
                    "heat": {
                        "ahprof_24hr": {
                            "working_day": {1: 0.5, 2: 0.5},
                            "public_holiday": {"working_day": 1.0, "holiday": 2.0},
                        }
                    }
                },
            ),
        ):
            with self.subTest(scalar_over_hourly=label):
                snap = deepcopy(base_obj)
                with self.assertRaisesRegex(ValueError, "hourly profile"):
                    deep_merge(base_obj, extra_obj)
                self.assertEqual(base_obj, snap)

        site_override_records = {
            "records/profiles/energy-use/test-hourly": {
                "record": "records/profiles/energy-use/test-hourly",
                "schema_version": "2026.5",
                "target": "profile.energy-use",
                "attaches_to": "anthropogenic_emissions.heat.ahprof_24hr",
                "name": "Test hourly profile",
                "source": "ward2016",
                "parameters": deepcopy(hourly_sched),
            },
            "archetypes/sites/test-bad-hourly-override": {
                "archetype": "archetypes/sites/test-bad-hourly-override",
                "schema_version": "2026.5",
                "target": "site",
                "name": "Bad site archetype overriding hourly schedule with scalar",
                "source": "ward2016",
                "uses": {
                    "profiles": {
                        "energy_use": "records/profiles/energy-use/test-hourly"
                    }
                },
                "parameters": {
                    "anthropogenic_emissions": {
                        "heat": {
                            "ahprof_24hr": {"working_day": 1.0, "holiday": 2.0}
                        }
                    }
                },
            },
        }
        with self.assertRaisesRegex(ValueError, "hourly profile"):
            assemble(
                "archetypes/sites/test-bad-hourly-override",
                site_override_records,
                sources,
            )

        site_scalar_hourly = deepcopy(site_override_records)
        site_scalar_hourly["archetypes/sites/test-bad-hourly-override"][
            "parameters"
        ]["anthropogenic_emissions"]["heat"]["ahprof_24hr"] = 7
        with self.assertRaisesRegex(ValueError, "hourly profile"):
            assemble(
                "archetypes/sites/test-bad-hourly-override",
                site_scalar_hourly,
                sources,
            )

        # Weekly profile fields (daywat, daywatper) cannot be overwritten by
        # scalar DayProfiles or RefValues (in deep_merge or site assembly).
        weekly_sched = {
            d: 1
            for d in (
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday",
            )
        }
        for wfield in ("daywat", "daywatper"):
            for label, bad_val in (
                ("scalar_dp", {"working_day": 1, "holiday": 0}),
                ("ref_value", {"value": 1, "ref": dict(ref_a)}),
            ):
                with self.subTest(weekly_field=wfield, case=label):
                    base_w = {"irrigation": {wfield: dict(weekly_sched)}}
                    snap_w = deepcopy(base_w)
                    with self.assertRaisesRegex(ValueError, "weekly profile field"):
                        deep_merge(base_w, {"irrigation": {wfield: bad_val}})
                    self.assertEqual(base_w, snap_w)

        site_weekly_override = {
            "records/irrigation/test-weekly": {
                "record": "records/irrigation/test-weekly",
                "schema_version": "2026.5",
                "target": "irrigation",
                "name": "Test irrigation",
                "source": "ward2016",
                "parameters": {"daywat": dict(weekly_sched)},
            },
            "archetypes/sites/test-bad-weekly-override": {
                "archetype": "archetypes/sites/test-bad-weekly-override",
                "schema_version": "2026.5",
                "target": "site",
                "name": "Bad site archetype overriding daywat with scalar DayProfile",
                "source": "ward2016",
                "uses": {"irrigation": "records/irrigation/test-weekly"},
                "parameters": {
                    "irrigation": {"daywat": {"working_day": 1, "holiday": 0}}
                },
            },
        }
        with self.assertRaisesRegex(ValueError, "weekly profile field"):
            assemble(
                "archetypes/sites/test-bad-weekly-override",
                site_weekly_override,
                sources,
            )

        # Disabled hourly-profile legacy adapters (when-not-used) produce an
        # empty fragment and must be skipped cleanly during archetype assembly
        # when referenced through uses.profiles without selecting a side.
        all_records, all_sources, _ = load_all()
        disabled_adapter_records = {
            **all_records,
            "archetypes/sites/test-disabled-profile-adapter": {
                "archetype": "archetypes/sites/test-disabled-profile-adapter",
                "schema_version": "2026.5",
                "target": "site",
                "name": "Site referencing disabled snow-removal adapter",
                "source": "ward2016",
                "uses": {
                    "profiles": {
                        "snow_removal": (
                            "records/profiles/snow-removal/"
                            "generic--ward2016--when-not-used"
                        )
                    }
                },
            },
        }
        self.assertEqual(
            assemble(
                "archetypes/sites/test-disabled-profile-adapter",
                disabled_adapter_records,
                all_sources,
            ),
            {},
        )

        # Unrelated merges into a configuration containing valid existing empty
        # or nullable SuPy default profile fields ({} / None) must succeed,
        # while explicitly inserting empty {} inside incoming sites lists fails.
        default_empty_cfg = {
            "irrigation": {"daywat": {}},
            "heat": {"ahprof_24hr": {}},
            "building_archetype": {"profile_metabolism": None},
            "description": "original",
        }
        updated_empty_cfg = deep_merge(default_empty_cfg, {"description": "updated"})
        self.assertEqual(updated_empty_cfg["description"], "updated")
        self.assertEqual(updated_empty_cfg["irrigation"]["daywat"], {})
        self.assertEqual(updated_empty_cfg["heat"]["ahprof_24hr"], {})
        self.assertIsNone(updated_empty_cfg["building_archetype"]["profile_metabolism"])

        for label, bad_site_props, pattern in (
            ("daywat_empty", {"irrigation": {"daywat": {}}}, "weekly profile field"),
            ("ahprof_empty", {"heat": {"ahprof_24hr": {}}}, "hourly profile field"),
            (
                "metabolism_null",
                {"building_archetype": {"profile_metabolism": None}},
                "hourly profile field",
            ),
        ):
            with self.subTest(incoming_site_empty=label):
                base_cfg = {"description": "unchanged"}
                with self.assertRaisesRegex(ValueError, pattern):
                    deep_merge(base_cfg, {"sites": [{"properties": bad_site_props}]})
                self.assertEqual(base_cfg, {"description": "unchanged"})

        with self.assertRaisesRegex(ValueError, "expected finite"):
            deep_merge(
                {},
                {"heat": {"baset_heating": {"working_day": 10**309, "holiday": 18.2}}},
            )

        # Complete atomic RefValue replacement and empty no-op merge still work.
        noop_ref = deep_merge({"value": 7, "ref": dict(ref_a)}, {})
        self.assertEqual(noop_ref, {"value": 7, "ref": ref_a})
        replaced_ref = deep_merge(
            {"value": 7, "ref": dict(ref_a)}, {"value": 9, "ref": dict(ref_b)}
        )
        self.assertEqual(replaced_ref, {"value": 9, "ref": ref_b})

        numeric_list_merged = deep_merge(
            {}, {"dz": {"value": [0.1, 0.2], "ref": dict(ref_a)}}
        )
        self.assertEqual(numeric_list_merged["dz"]["value"], [0.1, 0.2])

        # List-contained RefValues (e.g. construction layers) must not alias
        # ref dicts back to the input fragment after deep_merge.
        layer_input = {
            "layers": [{"thickness": {"value": 0.1, "ref": dict(ref_a)}}]
        }
        layer_merged = deep_merge({}, layer_input)
        layer_merged["layers"][0]["thickness"]["ref"]["ID"] = "mutated"
        self.assertEqual(
            layer_input["layers"][0]["thickness"]["ref"]["ID"], ref_a["ID"]
        )

        list_rec = deepcopy(child)
        list_rec["parameters"]["items"] = [{"working_day": 18.2, "holiday": 18.2}]
        with self.assertRaisesRegex(ValueError, "inside a list"):
            assemble(
                "records/anthropogenic/test-child",
                {"records/anthropogenic/test-child": list_rec},
                sources,
            )

        # Non-finite and malformed scalar-profile candidates must be rejected
        # at root, under arbitrary keys, under recognised field names, and in
        # assemble — while genuine hourly-profile dicts still merge cleanly.
        for label, bad_candidate in (
            ("nan_wd", {"working_day": float("nan"), "holiday": 18.2}),
            ("inf_wd", {"working_day": float("inf"), "holiday": 18.2}),
            ("ninf_wd", {"working_day": float("-inf"), "holiday": 18.2}),
            ("nan_hol", {"working_day": 18.2, "holiday": float("nan")}),
            ("inf_hol", {"working_day": 18.2, "holiday": float("inf")}),
            ("ninf_hol", {"working_day": 18.2, "holiday": float("-inf")}),
            ("str_wd", {"working_day": "7", "holiday": 18.2}),
            ("bool_wd", {"working_day": True, "holiday": 18.2}),
            ("null_both", {"working_day": None, "holiday": None}),
            (
                "refvalue_days",
                {
                    "working_day": {"value": 18.2, "ref": dict(ref_a)},
                    "holiday": {"value": 18.2, "ref": dict(ref_a)},
                },
            ),
            (
                "value_dict_days",
                {
                    "working_day": {"value": 18.2},
                    "holiday": {"value": 18.2},
                },
            ),
        ):
            with self.subTest(bad_candidate=label):
                with self.assertRaises(ValueError):
                    deep_merge({}, bad_candidate)
                with self.assertRaises(ValueError):
                    deep_merge({}, {"arbitrary": bad_candidate})
                with self.assertRaises(ValueError):
                    deep_merge({}, {"heat": {"baset_heating": bad_candidate}})
                bad_nf_rec = deepcopy(child)
                bad_nf_rec["parameters"]["heat"]["baset_heating"] = bad_candidate
                with self.assertRaises(ValueError):
                    assemble(
                        "records/anthropogenic/test-child",
                        {"records/anthropogenic/test-child": bad_nf_rec},
                        sources,
                    )

        hourly_merged = deep_merge(
            {"working_day": {1: 0.5}, "holiday": {1: 0.4}},
            {"working_day": {2: 0.6}},
        )
        self.assertEqual(
            hourly_merged, {"working_day": {1: 0.5, 2: 0.6}, "holiday": {1: 0.4}}
        )
        # Sub-hourly profiles (e.g. SuPy's 10-minute profile_appliance with
        # keys 1..144) must pass deep_merge cleanly alongside unrelated merges.
        ten_min_base = {
            "profile_appliance": {
                "working_day": {step: 0.1 for step in range(1, 145)},
                "holiday": {step: 0.1 for step in range(1, 145)},
            }
        }
        ten_min_merged = deep_merge(ten_min_base, {"other": 1})
        self.assertEqual(ten_min_merged["other"], 1)
        self.assertEqual(len(ten_min_merged["profile_appliance"]["working_day"]), 144)
        # Merging an unrelated top-level key into a complete SuPy config dict
        # (where valid scalar DayProfiles sit inside sites[0].properties...)
        # must succeed without falsely rejecting the enclosing sites list.
        full_cfg = {
            "description": "Initial",
            "sites": [
                {
                    "properties": {
                        "anthropogenic_emissions": {
                            "heat": {
                                "baset_heating": {"working_day": 18.2, "holiday": 18.2}
                            }
                        }
                    }
                }
            ],
        }
        updated_cfg = deep_merge(full_cfg, {"description": "Updated"})
        self.assertEqual(updated_cfg["description"], "Updated")
        self.assertEqual(
            updated_cfg["sites"][0]["properties"]["anthropogenic_emissions"]["heat"][
                "baset_heating"
            ],
            {"working_day": 18.2, "holiday": 18.2},
        )
        # Passing a complete SuPy config dict as the incoming mapping also works,
        # while root-level atomic merges still reject colliding numeric keys
        # inside ref.
        copied_cfg = deep_merge({}, full_cfg)
        self.assertEqual(copied_cfg, full_cfg)
        # Pre-existing invalid DayProfiles in base (incomplete inside sites or
        # list-contained under a non-sites key) must still be rejected.
        with self.assertRaisesRegex(ValueError, "invalid scalar DayProfile"):
            deep_merge(
                {
                    "sites": [
                        {
                            "properties": {
                                "heat": {"baset_heating": {"working_day": 18.2}}
                            }
                        }
                    ]
                },
                {"description": "Updated"},
            )
        with self.assertRaisesRegex(ValueError, "inside a list"):
            deep_merge(
                {"items": [{"working_day": 18.2, "holiday": 18.2}]},
                {"description": "Updated"},
            )
        with self.assertRaisesRegex(ValueError, "colliding numeric keys"):
            deep_merge(
                {},
                {
                    "working_day": 18.2,
                    "holiday": 18.2,
                    "ref": {1: "a", "01": "b"},
                },
            )
        # Merging canonical plain-string and integer hour keys across inputs
        # (e.g. SuPy sample_config string keys "1".."24" with repository
        # Helsinki hourly profile int keys 1..24) must normalise cleanly, while
        # collisions within a single input and non-canonical aliases still fail.
        merged_hourly = deep_merge(
            {"working_day": {"1": 0.57, "2": 0.45}},
            {"working_day": {1: 0.30}},
        )
        self.assertEqual(merged_hourly, {"working_day": {"1": 0.30, "2": 0.45}})
        all_records, all_sources, _ = load_all()
        helsinki_profile = assemble(
            "records/profiles/energy-use/helsinki--jarvi2019--energy-use",
            all_records,
            all_sources,
        )
        sample_hourly_base = {
            "working_day": {str(h): 0.5 for h in range(1, 25)},
            "holiday": {str(h): 0.5 for h in range(1, 25)},
        }
        merged_helsinki = deep_merge(sample_hourly_base, helsinki_profile)
        self.assertEqual(len(merged_helsinki["working_day"]), 24)
        self.assertEqual(len(merged_helsinki["holiday"]), 24)
        self.assertEqual(
            merged_helsinki["working_day"]["1"],
            helsinki_profile["working_day"][1],
        )
        with self.assertRaisesRegex(ValueError, "colliding numeric keys"):
            deep_merge({"working_day": {"1": 0.57}}, {"working_day": {"1": 0.30, 1: 0.40}})

        # Non-ASCII Unicode digit keys such as "²" satisfy str.isdigit() in
        # Python but are not ASCII decimal indices and must not raise
        # ValueError during numeric-key normalisation or deep_merge.
        self.assertEqual(
            deep_merge({"²": 1}, {"a": 2}),
            {"²": 1, "a": 2},
        )
        from check_db import _UniqueKeyLoader  # noqa: E402
        import yaml  # noqa: E402

        self.assertEqual(yaml.load('"²": 1\n', Loader=_UniqueKeyLoader), {"²": 1})

        # Atomic replacement must validate both input trees for numeric-key
        # collisions before discarding either input.
        with self.assertRaisesRegex(ValueError, "colliding numeric keys"):
            deep_merge({1: 0.3, "1": 0.4}, {"working_day": 7, "holiday": 7})
        with self.assertRaisesRegex(ValueError, "colliding numeric keys"):
            deep_merge(
                {"value": {1: 0.3, "1": 0.4}, "ref": dict(ref_a)},
                {"value": 1, "ref": dict(ref_b)},
            )

        # A misplaced scalar DayProfile must not silently replace an existing
        # non-DayProfile mapping (e.g. anthropogenic_emissions.heat during site
        # archetype assembly, or root-level non-DayProfile mapping).
        with self.assertRaisesRegex(ValueError, "non-DayProfile mapping"):
            deep_merge({"qf_a": {"working_day": 1, "holiday": 2}}, {"working_day": 7, "holiday": 7})
        bad_site_records = {
            "records/anthropogenic/test-heat": {
                "record": "records/anthropogenic/test-heat",
                "schema_version": "2026.5",
                "target": "anthropogenic_emissions",
                "name": "Test heat",
                "source": "ward2016",
                "parameters": {
                    "heat": {"qf_a": {"working_day": 0.5, "holiday": 0.4}}
                },
            },
            "archetypes/sites/test-misplaced-dp": {
                "archetype": "archetypes/sites/test-misplaced-dp",
                "schema_version": "2026.5",
                "target": "site",
                "name": "Misplaced DayProfile over heat mapping",
                "source": "ward2016",
                "uses": {"anthropogenic_emissions": "records/anthropogenic/test-heat"},
                "parameters": {
                    "anthropogenic_emissions": {
                        "heat": {"working_day": 7, "holiday": 7}
                    }
                },
            },
        }
        with self.assertRaisesRegex(ValueError, "non-DayProfile mapping"):
            assemble("archetypes/sites/test-misplaced-dp", bad_site_records, all_sources)

        # Known scalar DayProfile fields (e.g. qf_a) must also refuse to
        # overwrite an existing non-empty non-DayProfile mapping (such as an
        # indexed schedule) without mutating base.
        known_field_base = {"qf_a": {"working_day": {1: 0.5}}}
        known_field_snap = deepcopy(known_field_base)
        with self.assertRaisesRegex(ValueError, "non-DayProfile mapping"):
            deep_merge(known_field_base, {"qf_a": {"working_day": 7, "holiday": 7}})
        self.assertEqual(known_field_base, known_field_snap)

        # Atomic RefValue replacement must also refuse to overwrite an existing
        # non-empty parameter container at root or during site assembly.
        with self.assertRaisesRegex(ValueError, "non-RefValue mapping"):
            deep_merge(
                {"qf_a": {"working_day": 0.5, "holiday": 0.4, "ref": dict(ref_a)}},
                {"value": 7, "ref": dict(ref_b)},
            )
        bad_ref_site = deepcopy(bad_site_records)
        bad_ref_site["archetypes/sites/test-misplaced-dp"]["parameters"][
            "anthropogenic_emissions"
        ]["heat"] = 7
        with self.assertRaisesRegex(ValueError, "non-RefValue mapping"):
            assemble("archetypes/sites/test-misplaced-dp", bad_ref_site, all_sources)

        # Positive SuPy compatibility: atomic RefValue replacement of a
        # value-only mapping (e.g. sample_config.yml {"value": 0.12}) must
        # succeed at both root and nested levels.
        self.assertEqual(
            deep_merge({"value": 0.12}, {"value": 0.15, "ref": dict(ref_a)}),
            {"value": 0.15, "ref": ref_a},
        )
        self.assertEqual(
            deep_merge(
                {"bldgs": {"alb": {"value": 0.12}}},
                {"bldgs": {"alb": {"value": 0.15, "ref": dict(ref_a)}}},
            ),
            {"bldgs": {"alb": {"value": 0.15, "ref": ref_a}}},
        )

        # Bare scalar (None, str, bool) and list overrides must not replace an
        # existing non-empty parameter container containing DayProfiles.
        for bad_val in (None, "invalid", True, [1]):
            with self.subTest(bare_override=bad_val):
                cont_base = {"heat": {"qf_a": {"working_day": 0.5, "holiday": 0.4}}}
                cont_snap = deepcopy(cont_base)
                with self.assertRaisesRegex(ValueError, "existing parameter mapping"):
                    deep_merge(cont_base, {"heat": bad_val})
                self.assertEqual(cont_base, cont_snap)
        bad_null_site = deepcopy(bad_site_records)
        bad_null_site["archetypes/sites/test-misplaced-dp"]["parameters"][
            "anthropogenic_emissions"
        ]["heat"] = None
        with self.assertRaisesRegex(ValueError, "existing parameter mapping"):
            assemble("archetypes/sites/test-misplaced-dp", bad_null_site, all_sources)

        # Duplicate YAML keys during load_all() must preserve the offending
        # filename (not "<unicode string>") and exit cleanly from both CLIs.
        import check_db  # noqa: E402
        import tempfile  # noqa: E402

        with tempfile.TemporaryDirectory() as tmpdir:
            dup_db = Path(tmpdir) / "db"
            dup_rec_path = dup_db / "records" / "anthropogenic" / "dup-key.yml"
            dup_rec_path.parent.mkdir(parents=True)
            dup_rec_path.write_text(
                "record: records/anthropogenic/dup-key\n"
                "parameters:\n"
                "  baset_heating:\n"
                "    working_day: 18.2\n"
                "    holiday: 18.2\n"
                "    holiday: 19.0\n",
                encoding="utf-8",
            )
            with mock.patch.object(check_db, "DB", dup_db):
                with mock.patch.object(sys, "argv", ["check_db.py"]), mock.patch(
                    "sys.stderr", new=io.StringIO()
                ) as err_buf:
                    rc = check_db.main()
                self.assertEqual(rc, 1)
                self.assertIn("dup-key.yml", err_buf.getvalue())
                self.assertNotIn("<unicode string>", err_buf.getvalue())
                with mock.patch.object(
                    sys, "argv", ["export_record.py", "records/anthropogenic/dup-key"]
                ), mock.patch("sys.stderr", new=io.StringIO()) as err_buf2:
                    rc2 = export_record.main()
                self.assertEqual(rc2, 1)
                self.assertIn("dup-key.yml", err_buf2.getvalue())
                self.assertNotIn("<unicode string>", err_buf2.getvalue())

        # Valid nullable WeeklyProfile weekday values (Optional[float] in SuPy)
        # must pass structural validation, export bare, and survive unrelated
        # deep_merge calls without error.
        nullable_daywat = {"monday": None, "tuesday": 1}
        nullable_rec = {
            "record": "records/irrigation/test-nullable-daywat",
            "schema_version": "2026.5",
            "target": "irrigation",
            "name": "Test nullable daywat",
            "source": "ward2016",
            "parameters": {"daywat": dict(nullable_daywat)},
        }
        self.assertEqual(
            parameter_structure_errors(nullable_rec["record"], nullable_rec), []
        )
        wrapped_nullable = wrap_ref(nullable_rec["parameters"], dict(ref_a))
        self.assertEqual(wrapped_nullable, {"daywat": {"monday": None, "tuesday": 1}})
        self.assertEqual(
            deep_merge({"irrigation": {"daywat": dict(nullable_daywat)}}, {"description": "ok"}),
            {"irrigation": {"daywat": {"monday": None, "tuesday": 1}}, "description": "ok"},
        )

        # Merging an int hour key with a colliding zero-padded string key — or
        # merging into a base that already holds a nested numeric-key collision
        # — must fail rather than leaving both aliases in the merged mapping.
        with self.assertRaisesRegex(ValueError, "colliding numeric keys"):
            deep_merge({"working_day": {1: 0.5}}, {"working_day": {"01": 0.8}})
        with self.assertRaisesRegex(ValueError, "colliding numeric keys"):
            deep_merge({1: 0.5}, {1.0: 0.8})
        with self.assertRaisesRegex(ValueError, "colliding numeric keys"):
            deep_merge({1: 0.5}, {True: 0.8})
        with self.assertRaisesRegex(ValueError, "colliding numeric keys"):
            deep_merge(
                {},
                {
                    "qf_a": {
                        "working_day": 1,
                        "holiday": 2,
                        "ref": {1: "a", "01": "b"},
                    }
                },
            )
        with self.assertRaisesRegex(ValueError, "colliding numeric keys"):
            deep_merge(
                {"working_day": {1: 0.5, "01": 0.8}},
                {"holiday": {1: 0.4}},
            )

        # co2.trafficrate (pinned SuPy 2026.6.5 DayProfile field) rejects {}
        # and exports complete profiles cleanly.
        with self.assertRaises(ValueError):
            deep_merge({}, {"co2": {"trafficrate": {}}})
        traffic_rec = deepcopy(child)
        traffic_rec["parameters"]["co2"] = {
            "trafficrate": {"working_day": 100.0, "holiday": 50.0}
        }
        traffic_frag = assemble(
            "records/anthropogenic/test-child",
            {"records/anthropogenic/test-child": traffic_rec},
            sources,
        )
        self.assertEqual(
            traffic_frag["co2"]["trafficrate"]["ref"]["ID"], "ward2016"
        )

        # CLI main() must report export validation failures cleanly on stderr
        # with exit code 1 instead of propagating an unhandled ValueError.
        bad_cli_rec = deepcopy(child)
        bad_cli_rec["parameters"]["heat"]["baset_heating"] = {"working_day": 18.2}
        stderr = io.StringIO()
        with (
            mock.patch.object(
                export_record,
                "load_all",
                return_value=(
                    {"records/anthropogenic/test-child": bad_cli_rec},
                    sources,
                    {},
                ),
            ),
            mock.patch.object(
                sys,
                "argv",
                ["export_record.py", "records/anthropogenic/test-child"],
            ),
            mock.patch.object(sys, "stderr", stderr),
        ):
            rc = export_record.main()
        self.assertEqual(rc, 1)
        self.assertIn("export error:", stderr.getvalue())

        # CLI main() must also reject unregistered place overrides via places.
        bad_place_rec = deepcopy(child)
        bad_place_rec["parameter_provenance"] = {
            "parameters.heat.baset_heating": {
                "source": "ward2016",
                "place": "missing-place",
            }
        }
        stderr_place = io.StringIO()
        with (
            mock.patch.object(
                export_record,
                "load_all",
                return_value=(
                    {"records/anthropogenic/test-child": bad_place_rec},
                    sources,
                    {"london": {"name": "London"}},
                ),
            ),
            mock.patch.object(
                sys,
                "argv",
                ["export_record.py", "records/anthropogenic/test-child"],
            ),
            mock.patch.object(sys, "stderr", stderr_place),
        ):
            rc = export_record.main()
        self.assertEqual(rc, 1)
        self.assertIn("not in places.yml", stderr_place.getvalue())

    @unittest.skipUnless(
        _SUPY_DAY_PROFILE is not None and _SUPY_CO2_PARAMS is not None,
        "supy not installed",
    )
    def test_scalar_day_profile_fragments_validate_against_supy(self):
        _, sources, _ = load_all()
        ref_a = {"ID": "jarvi2011", "DOI": None, "desc": "london, site"}
        merged_full = deep_merge(
            {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)},
            {
                "working_day": 7.0,
                "holiday": 7.0,
                "ref": {"ID": "ward2016", "DOI": None, "desc": "london, site"},
            },
        )
        merged_wd = deep_merge(
            {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)},
            {"working_day": 7.0, "ref": dict(ref_a)},
        )
        merged_hol = deep_merge(
            {"working_day": 18.2, "holiday": 18.2, "ref": dict(ref_a)},
            {"holiday": 9.0, "ref": dict(ref_a)},
        )
        traffic_rec = {
            "record": "records/anthropogenic/test-traffic",
            "schema_version": "2026.5",
            "target": "anthropogenic_emissions",
            "name": "Test trafficrate",
            "source": "ward2016",
            "parameters": {
                "co2": {"trafficrate": {"working_day": 100.0, "holiday": 50.0}}
            },
        }
        traffic_frag = assemble(
            "records/anthropogenic/test-traffic",
            {"records/anthropogenic/test-traffic": traffic_rec},
            sources,
        )
        loaded_full = _SUPY_DAY_PROFILE.model_validate(merged_full)
        self.assertEqual(loaded_full.working_day, 7.0)
        self.assertEqual(loaded_full.holiday, 7.0)
        self.assertEqual(loaded_full.ref.ID, "ward2016")
        self.assertEqual(loaded_full.ref.desc, "london, site")
        loaded_wd = _SUPY_DAY_PROFILE.model_validate(merged_wd)
        self.assertEqual(loaded_wd.working_day, 7.0)
        self.assertEqual(loaded_wd.holiday, 18.2)
        self.assertEqual(loaded_wd.ref.ID, "jarvi2011")
        loaded_hol = _SUPY_DAY_PROFILE.model_validate(merged_hol)
        self.assertEqual(loaded_hol.working_day, 18.2)
        self.assertEqual(loaded_hol.holiday, 9.0)
        self.assertEqual(loaded_hol.ref.ID, "jarvi2011")
        loaded_co2 = _SUPY_CO2_PARAMS.model_validate(traffic_frag["co2"])
        self.assertEqual(loaded_co2.trafficrate.working_day, 100.0)
        self.assertEqual(loaded_co2.trafficrate.holiday, 50.0)
        self.assertEqual(loaded_co2.trafficrate.ref.ID, "ward2016")

    def test_supy_check_guards_run_without_supy(self):
        # Run every synthetic supy_check guard under standard `make test`
        # (no supy dependency) using lightweight model_validate stubs so CI
        # exercises malformed DayProfiles, hourly-profile guards, placeholder
        # rules, and DayProfile ref.ID retention failure detection directly.
        _, sources, _ = load_all()

        def _to_ns(obj):
            if isinstance(obj, dict):
                return types.SimpleNamespace(
                    **{str(k): _to_ns(v) for k, v in obj.items()}
                )
            return obj

        class _StubModel:
            @classmethod
            def model_validate(cls, data):
                return _to_ns(data)

        class _DropRefModel:
            @classmethod
            def model_validate(cls, data):
                stripped = deepcopy(data)
                for branch in ("heat", "co2"):
                    if isinstance(stripped.get(branch), dict):
                        for val in stripped[branch].values():
                            if isinstance(val, dict):
                                val.pop("ref", None)
                return _to_ns(stripped)

        def _fake_supy_modules(anthro_cls=_StubModel):
            supy_mod = types.ModuleType("supy")
            dm_mod = types.ModuleType("supy.data_model")
            core_mod = types.ModuleType("supy.data_model.core")
            human_activity = types.ModuleType("supy.data_model.core.human_activity")
            human_activity.IrrigationParams = _StubModel
            human_activity.AnthropogenicEmissions = anthro_cls
            hydro = types.ModuleType("supy.data_model.core.hydro")
            ohm = types.ModuleType("supy.data_model.core.ohm")
            ohm.OHMCoefficients = _StubModel
            profile = types.ModuleType("supy.data_model.core.profile")
            profile.HourlyProfile = _StubModel
            site = types.ModuleType("supy.data_model.core.site")
            site.EvetrProperties = _StubModel
            site.DectrProperties = _StubModel
            site.GrassProperties = _StubModel
            site.SnowParams = _StubModel
            site.Conductance = _StubModel
            surface = types.ModuleType("supy.data_model.core.surface")
            surface.PavedProperties = _StubModel
            surface.BldgsProperties = _StubModel
            surface.BsoilProperties = _StubModel
            surface.WaterProperties = _StubModel
            surface.SurfaceProperties = _StubModel
            core_mod.human_activity = human_activity
            core_mod.hydro = hydro
            core_mod.ohm = ohm
            core_mod.profile = profile
            core_mod.site = site
            core_mod.surface = surface
            return {
                "supy": supy_mod,
                "supy.data_model": dm_mod,
                "supy.data_model.core": core_mod,
                "supy.data_model.core.human_activity": human_activity,
                "supy.data_model.core.hydro": hydro,
                "supy.data_model.core.ohm": ohm,
                "supy.data_model.core.profile": profile,
                "supy.data_model.core.site": site,
                "supy.data_model.core.surface": surface,
            }

        traffic_rec = {
            "record": "records/anthropogenic/test-traffic",
            "schema_version": "2026.5",
            "target": "anthropogenic_emissions",
            "name": "Test trafficrate",
            "source": "ward2016",
            "parameters": {
                "co2": {"trafficrate": {"working_day": 100.0, "holiday": 50.0}}
            },
        }
        bad_rec = deepcopy(traffic_rec)
        bad_rec["record"] = "records/anthropogenic/test-bad"
        bad_rec["parameters"]["co2"]["trafficrate"] = {"working_day": 100.0}

        with mock.patch.dict(sys.modules, _fake_supy_modules()):
            supy_errors, n_checked = supy_check(
                {
                    "records/anthropogenic/test-bad": bad_rec,
                    "records/anthropogenic/test-traffic": traffic_rec,
                },
                sources,
            )
            self.assertEqual(n_checked, 1)
            self.assertEqual(len(supy_errors), 1)
            self.assertIn("must be a complete scalar DayProfile", supy_errors[0])

            # Hourly profiles in supy_check must also validate places when given.
            bad_hourly = {
                "record": "records/profiles/energy-use/test-bad-place",
                "schema_version": "2026.5",
                "target": "profile.energy-use",
                "name": "Test hourly profile",
                "source": "ward2016",
                "place": "missing-place",
                "parameters": {
                    "working_day": {h: 1.0 for h in range(1, 25)},
                    "holiday": {h: 1.0 for h in range(1, 25)},
                },
            }
            hourly_errors, n_hourly = supy_check(
                {"records/profiles/energy-use/test-bad-place": bad_hourly},
                sources,
                places={"london": {"name": "London"}},
            )
            self.assertEqual(n_hourly, 0)
            self.assertEqual(len(hourly_errors), 1)
            self.assertIn("not in places.yml", hourly_errors[0])

            # Standalone hourly records with non-indexed day values alongside
            # extra keys (e.g. public_holiday) must fail supy_check and export.
            bad_standalone_hourly = {
                "record": "records/profiles/energy-use/test-non-indexed-extra",
                "schema_version": "2026.5",
                "target": "profile.energy-use",
                "name": "Scalar hourly with public_holiday",
                "source": "ward2016",
                "parameters": {
                    "working_day": 1.0,
                    "holiday": 2.0,
                    "public_holiday": 3.0,
                },
            }
            errs, count = supy_check(
                {bad_standalone_hourly["record"]: bad_standalone_hourly}, sources
            )
            self.assertEqual(count, 0)
            self.assertEqual(len(errs), 1)
            self.assertIn("non-indexed day values", errs[0])
            with self.assertRaisesRegex(ValueError, "non-indexed day values"):
                suews_configuration_fragment(bad_standalone_hourly, sources)

            # Misplaced or bare-container-hidden scalar DayProfiles on profile.* fail.
            for label, params in (
                ("direct_dp", {"qf_a": {"working_day": 1.0, "holiday": 2.0}}),
                (
                    "hidden_dp",
                    {
                        "working_day": {h: 1.0 for h in range(1, 25)},
                        "holiday": {h: 1.0 for h in range(1, 25)},
                        "daywat": {"qf_a": {"working_day": 1.0, "holiday": 2.0}},
                    },
                ),
            ):
                with self.subTest(misplaced_hourly_dp=label):
                    rec = {
                        "record": f"records/profiles/energy-use/test-{label}",
                        "schema_version": "2026.5",
                        "target": "profile.energy-use",
                        "name": "Misplaced scalar DayProfile",
                        "source": "ward2016",
                        "parameters": params,
                    }
                    errs, count = supy_check({rec["record"]: rec}, sources)
                    self.assertEqual(count, 0)
                    self.assertEqual(len(errs), 1)
                    self.assertIn("cannot carry scalar DayProfile", errs[0])

            # Record-level legacy placeholders (matching db/records/profiles/*/when-not-used)
            # are skipped cleanly and export an empty configuration fragment (no legacy leak).
            for label, params in (
                ("empty_with_record_legacy", {}),
                ("context_with_record_legacy", {"context": {"note": "placeholder"}}),
            ):
                with self.subTest(valid_placeholder=label):
                    rec = {
                        "record": f"records/profiles/energy-use/test-{label}",
                        "schema_version": "2026.5",
                        "target": "profile.energy-use",
                        "name": "Record-level legacy placeholder",
                        "source": "ward2016",
                        "parameters": params,
                        "legacy": {"working_day": {0: -999}},
                    }
                    self.assertEqual(
                        suews_configuration_fragment(rec, sources), {}
                    )
                    errs, count = supy_check({rec["record"]: rec}, sources)
                    self.assertEqual(errs, [])
                    self.assertEqual(count, 0)

            # Empty, context-only, unexpected, or parameters.legacy hourly records
            # (including alongside valid hourly sides) must all fail supy_check.
            for label, params in (
                ("empty_without_legacy", {}),
                ("context_only_without_legacy", {"context": {"note": "missing days"}}),
                ("unexpected_key", {"unexpected": 1.0}),
                ("params_legacy_empty_dict", {"legacy": {}}),
                ("params_legacy_empty_list", {"legacy": []}),
                ("params_legacy_zero", {"legacy": 0}),
                ("params_legacy_mapping", {"legacy": {"working_day": {1: -999}}}),
                (
                    "params_legacy_with_valid_hourly",
                    {
                        "working_day": {h: 1.0 for h in range(1, 25)},
                        "holiday": {h: 1.0 for h in range(1, 25)},
                        "legacy": 0,
                    },
                ),
            ):
                with self.subTest(bad_empty_hourly=label):
                    rec = {
                        "record": f"records/profiles/energy-use/test-{label}",
                        "schema_version": "2026.5",
                        "target": "profile.energy-use",
                        "name": "Invalid hourly placeholder",
                        "source": "ward2016",
                        "parameters": params,
                    }
                    errs, count = supy_check({rec["record"]: rec}, sources)
                    self.assertEqual(count, 0)
                    self.assertEqual(len(errs), 1)
                    if "legacy" in params:
                        with self.assertRaisesRegex(ValueError, "cannot carry 'legacy'"):
                            suews_configuration_fragment(rec, sources)

            # Malformed falsy parameters (null, [], 0) must fail both supy_check
            # and export even when record-level legacy exists.
            for label, bad_params in (
                ("null_params", None),
                ("list_params", []),
                ("zero_params", 0),
            ):
                with self.subTest(malformed_placeholder=label):
                    rec = {
                        "record": f"records/profiles/energy-use/test-{label}",
                        "schema_version": "2026.5",
                        "target": "profile.energy-use",
                        "name": "Malformed falsy parameters",
                        "source": "ward2016",
                        "parameters": bad_params,
                        "legacy": {"working_day": {0: -999}},
                    }
                    errs, count = supy_check({rec["record"]: rec}, sources)
                    self.assertEqual(count, 0)
                    self.assertEqual(len(errs), 1)
                    self.assertIn("must be a mapping", errs[0])
                    with self.assertRaisesRegex(ValueError, "must be a mapping"):
                        suews_configuration_fragment(rec, sources)

        # If SuPy drops DayProfile.ref (or drops DOI/desc while keeping ID),
        # supy_check must flag the missing citation field.
        with mock.patch.dict(sys.modules, _fake_supy_modules(_DropRefModel)):
            drop_errors, n_drop = supy_check(
                {"records/anthropogenic/test-traffic": traffic_rec}, sources
            )
            self.assertEqual(n_drop, 0)
            self.assertEqual(len(drop_errors), 1)
            self.assertIn("did not retain DayProfile ref.ID", drop_errors[0])

        traffic_with_place = deepcopy(traffic_rec)
        traffic_with_place["place"] = "london"
        traffic_with_place["representativeness"] = "site"
        for dropped_field in ("DOI", "desc"):
            for mutate_in_place in (False, True):
                with self.subTest(
                    dropped_ref_field=dropped_field,
                    mutate_in_place=mutate_in_place,
                ):

                    class _DropFieldModel:
                        @classmethod
                        def model_validate(
                            cls,
                            data,
                            _field=dropped_field,
                            _in_place=mutate_in_place,
                        ):
                            target_data = data if _in_place else deepcopy(data)
                            target_data["co2"]["trafficrate"]["ref"][_field] = None
                            return _to_ns(target_data)

                    with mock.patch.dict(
                        sys.modules, _fake_supy_modules(_DropFieldModel)
                    ):
                        field_errors, n_field = supy_check(
                            {"records/anthropogenic/test-traffic": traffic_with_place},
                            sources,
                        )
                        self.assertEqual(n_field, 0)
                        self.assertEqual(len(field_errors), 1)
                        self.assertIn(
                            f"did not retain DayProfile ref.{dropped_field}",
                            field_errors[0],
                        )

    def test_hourly_and_weekly_profiles_stay_bare_without_profile_ref(self):
        records, sources, _ = load_all()
        hourly = assemble(
            "records/profiles/energy-use/se-england--ward2016--energy-use",
            records,
            sources,
        )
        self.assertNotIn("ref", hourly)
        self.assertEqual(set(hourly), {"working_day", "holiday"})
        self.assertIsInstance(hourly["working_day"], dict)

        irrigation = assemble(
            "records/irrigation/se-england--ward2016", records, sources
        )
        for field in ("daywat", "daywatper"):
            self.assertNotIn("ref", irrigation[field])
            self.assertNotIn("working_day", irrigation[field])


if __name__ == "__main__":
    unittest.main()
