from copy import deepcopy
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import yaml

from build_site import params_table, record_page  # noqa: E402
from check_db import (  # noqa: E402
    SCALAR_DAY_PROFILE_FIELDS,
    _UniqueKeyLoader,
    export_ref_leaf_paths,
    is_scalar_day_profile,
    load_applicable_scales,
    load_all,
    load_urban_settings,
    structural_check,
    suews_configuration_fragment,
)
from export_record import assemble  # noqa: E402


BASE_RECORD = {
    "record": "records/test",
    "schema_version": "2026.5",
    "target": "land_cover.paved",
    "name": "Test paved surface",
    "place": "london",
    "representativeness": "site",
    "source": "paper",
    "parameters": {"alb": 0.12},
}
SOURCES = {"paper": {"doi": "10.0000/example"}}
PLACES = {"london": {"name": "London"}}


class UrbanSettingMetadataTests(unittest.TestCase):
    def errors_for_entry(self, path, entry):
        records, sources, places = load_all()
        records[path] = entry
        sources = {**sources, **SOURCES}
        places = {**places, **PLACES}
        return structural_check(records, sources, places)

    def errors_for(self, record):
        return self.errors_for_entry("records/test", record)

    def test_absent_and_registered_settings_are_valid(self):
        self.assertEqual(self.errors_for(deepcopy(BASE_RECORD)), [])
        for setting in load_urban_settings():
            with self.subTest(setting=setting):
                record = deepcopy(BASE_RECORD)
                record["urban_setting"] = setting
                self.assertEqual(self.errors_for(record), [])

                archetype = {
                    "archetype": "archetypes/test",
                    "schema_version": "2026.5",
                    "target": "land_cover.paved",
                    "name": "Test paved assembly",
                    "place": "london",
                    "representativeness": "site",
                    "urban_setting": setting,
                    "uses": {},
                }
                self.assertEqual(
                    self.errors_for_entry("archetypes/test", archetype), []
                )

    def test_unknown_and_non_string_settings_are_rejected(self):
        for setting in ("downtown", "other_urban", 3):
            with self.subTest(setting=setting):
                record = deepcopy(BASE_RECORD)
                record["urban_setting"] = setting
                errors = self.errors_for(record)
                self.assertTrue(
                    any("urban_setting" in error for error in errors), errors
                )

    def test_export_reference_description_includes_setting(self):
        record = deepcopy(BASE_RECORD)
        record["urban_setting"] = "city_centre"
        fragment = suews_configuration_fragment(record, SOURCES)
        self.assertEqual(
            fragment["alb"]["ref"]["desc"], "london, city_centre, site"
        )

    def test_absent_and_registered_applicable_scales_are_valid(self):
        self.assertEqual(self.errors_for(deepcopy(BASE_RECORD)), [])
        for scale in load_applicable_scales():
            with self.subTest(scale=scale):
                record = deepcopy(BASE_RECORD)
                record["applicable_scale"] = scale
                self.assertEqual(self.errors_for(record), [])

    def test_unknown_and_non_string_applicable_scales_are_rejected(self):
        for scale in ("plot", "city", 3):
            with self.subTest(scale=scale):
                record = deepcopy(BASE_RECORD)
                record["applicable_scale"] = scale
                errors = self.errors_for(record)
                self.assertTrue(
                    any("applicable_scale" in error for error in errors), errors
                )

    def test_export_reference_description_includes_applicable_scale(self):
        record = deepcopy(BASE_RECORD)
        record["applicable_scale"] = "material"
        fragment = suews_configuration_fragment(record, SOURCES)
        self.assertEqual(
            fragment["alb"]["ref"]["desc"], "london, site, material"
        )


class ParameterProvenanceTests(unittest.TestCase):
    def errors_for_entry(self, path, entry):
        records, sources, places = load_all()
        records[path] = entry
        sources = {**sources, **SOURCES}
        places = {**places, **PLACES}
        return structural_check(records, sources, places)

    def errors_for(self, record):
        return self.errors_for_entry("records/test", record)

    def test_valid_override_changes_only_the_named_leaf_reference(self):
        record = deepcopy(BASE_RECORD)
        record["parameters"] = {"alb": 0.12, "emis": 0.95}
        record["parameter_provenance"] = {
            "parameters.alb": {
                "source": "archive",
                "method": "assumed",
                "place": "generic",
                "representativeness": "generic",
                "applicable_scale": "land_cover",
            }
        }
        sources = {
            **SOURCES,
            "archive": {"doi": "10.0000/archive"},
        }
        places = {**PLACES, "generic": {"name": "Generic"}}
        records, repo_sources, repo_places = load_all()
        records["records/test"] = record
        self.assertEqual(
            structural_check(
                records,
                {**repo_sources, **sources},
                {**repo_places, **places},
            ),
            [],
        )

        fragment = suews_configuration_fragment(record, sources)
        self.assertEqual(fragment["alb"]["ref"]["ID"], "archive")
        self.assertEqual(
            fragment["alb"]["ref"]["desc"],
            "generic, generic, land_cover",
        )
        self.assertEqual(fragment["emis"]["ref"]["ID"], "paper")
        self.assertEqual(fragment["emis"]["ref"]["desc"], "london, site")

    def test_numeric_list_is_one_exportable_leaf(self):
        record = deepcopy(BASE_RECORD)
        record["parameters"] = {"dz": [0.1, 0.2]}
        record["parameter_provenance"] = {
            "parameters.dz": {"source": "paper"}
        }
        self.assertEqual(self.errors_for(record), [])
        fragment = suews_configuration_fragment(record, SOURCES)
        self.assertEqual(fragment["dz"]["value"], [0.1, 0.2])
        self.assertEqual(fragment["dz"]["ref"]["ID"], "paper")

    def test_source_bounds_are_validated_and_exported(self):
        record = deepcopy(BASE_RECORD)
        record["parameter_provenance"] = {
            "parameters.alb": {
                "source_bounds": {
                    "minimum": 0.12,
                    "maximum": 0.14,
                    "active_role": "minimum",
                }
            }
        }
        self.assertEqual(self.errors_for(record), [])
        fragment = suews_configuration_fragment(record, SOURCES)
        self.assertEqual(
            fragment["alb"]["ref"]["desc"],
            "london, site, source bounds 0.12–0.14 (active: minimum)",
        )

    def test_invalid_source_bounds_are_rejected(self):
        candidates = [
            [],
            {"minimum": 0.12, "maximum": 0.14},
            {"minimum": True, "maximum": 0.14, "active_role": "minimum"},
            {"minimum": 0.15, "maximum": 0.14, "active_role": "minimum"},
            {"minimum": 0.10, "maximum": 0.14, "active_role": "minimum"},
            {"minimum": 0.12, "maximum": 0.14, "active_role": "maximum"},
            {"minimum": 0.12, "maximum": 0.14, "active_role": "average"},
        ]
        for bounds in candidates:
            with self.subTest(bounds=bounds):
                record = deepcopy(BASE_RECORD)
                record["parameter_provenance"] = {
                    "parameters.alb": {"source_bounds": bounds}
                }
                errors = self.errors_for(record)
                self.assertTrue(any("source_bounds" in error for error in errors), errors)

    def test_archetype_assembly_preserves_child_field_reference(self):
        record = deepcopy(BASE_RECORD)
        record["parameters"] = {"alb": 0.12, "emis": 0.95}
        record["parameter_provenance"] = {
            "parameters.alb": {"source": "archive"}
        }
        archetype = {
            "archetype": "archetypes/test",
            "schema_version": "2026.5",
            "target": "land_cover.paved",
            "name": "Test assembly",
            "uses": {"albedo": "records/test"},
        }
        fragment = assemble(
            "archetypes/test",
            {"records/test": record, "archetypes/test": archetype},
            {**SOURCES, "archive": {"doi": "10.0000/archive"}},
        )
        self.assertEqual(fragment["alb"]["ref"]["ID"], "archive")
        self.assertEqual(fragment["emis"]["ref"]["ID"], "paper")

    def test_invalid_override_shapes_and_paths_are_rejected(self):
        candidates = [
            {},
            [],
            {"alb": {"source": "paper"}},
            {"parameters.missing": {"source": "paper"}},
            {"parameters.alb": {}},
            {"parameters.alb": "paper"},
            {"parameters.alb": {"source": None}},
        ]
        for overrides in candidates:
            with self.subTest(overrides=overrides):
                record = deepcopy(BASE_RECORD)
                record["parameter_provenance"] = overrides
                errors = self.errors_for(record)
                self.assertTrue(
                    any("parameter_provenance" in error for error in errors),
                    errors,
                )

    def test_non_exportable_leaves_are_rejected(self):
        values = [
            {"context": {"mode": 2}},
            {"label": "summer"},
            {"enabled": True},
            {"working_day": {1: 0.5}},
            {"nested": {"value": 1}},
        ]
        paths = [
            "parameters.context.mode",
            "parameters.label",
            "parameters.enabled",
            "parameters.working_day.1",
            "parameters.nested",
        ]
        for parameters, path in zip(values, paths):
            with self.subTest(path=path):
                record = deepcopy(BASE_RECORD)
                record["parameters"] = parameters
                record["parameter_provenance"] = {
                    path: {"source": "paper"}
                }
                errors = self.errors_for(record)
                self.assertTrue(
                    any("not an exportable parameter leaf" in error for error in errors),
                    errors,
                )

    def test_unknown_metadata_is_rejected(self):
        invalid = {
            "source": "missing-source",
            "method": "modelled",
            "place": "missing-place",
            "representativeness": "hemispheric",
            "urban_setting": "downtown",
            "applicable_scale": "plot",
            "role": "parameter_source",
        }
        for field, value in invalid.items():
            with self.subTest(field=field):
                record = deepcopy(BASE_RECORD)
                record["parameter_provenance"] = {
                    "parameters.alb": {field: value}
                }
                errors = self.errors_for(record)
                self.assertTrue(
                    any("parameter_provenance" in error for error in errors),
                    errors,
                )

    def test_archetype_cannot_declare_parameter_provenance(self):
        archetype = {
            "archetype": "archetypes/test",
            "schema_version": "2026.5",
            "target": "land_cover.paved",
            "name": "Test paved assembly",
            "uses": {},
            "parameters": {"alb": 0.12},
            "parameter_provenance": {
                "parameters.alb": {"source": "paper"}
            },
        }
        errors = self.errors_for_entry("archetypes/test", archetype)
        self.assertTrue(any("allowed only" in error for error in errors), errors)

    def test_scalar_day_profile_override_exports_sibling_ref_with_bare_numbers(self):
        record = {
            "record": "records/test",
            "schema_version": "2026.5",
            "target": "anthropogenic_emissions",
            "name": "Test anthropogenic heat",
            "place": "london",
            "representativeness": "site",
            "source": "paper",
            "parameters": {
                "context": {"qf_model": 2},
                "heat": {
                    "qf_a": {"working_day": 0.3743, "holiday": 0.3412},
                    "baset_heating": {"working_day": 18.2, "holiday": 18.2},
                    "baset_cooling": {"working_day": 18.2, "holiday": 18.2},
                },
            },
            "parameter_provenance": {
                "parameters.heat.baset_heating": {
                    "source": "archive",
                    "method": "literature",
                    "place": "generic",
                    "representativeness": "generic",
                },
                "parameters.heat.baset_cooling": {
                    "source": "archive",
                    "method": "literature",
                    "place": "generic",
                    "representativeness": "generic",
                },
            },
        }
        sources = {
            **SOURCES,
            "archive": {
                "author": "B. Archive",
                "year": 2011,
                "doi": "10.0000/archive",
            },
        }
        places = {**PLACES, "generic": {"name": "Generic"}}
        records, repo_sources, repo_places = load_all()
        records["records/test"] = record
        self.assertEqual(
            structural_check(
                records,
                {**repo_sources, **sources},
                {**repo_places, **places},
            ),
            [],
        )

        fragment = suews_configuration_fragment(record, sources)
        self.assertEqual(fragment["heat"]["qf_a"]["working_day"], 0.3743)
        self.assertEqual(fragment["heat"]["qf_a"]["holiday"], 0.3412)
        self.assertEqual(fragment["heat"]["qf_a"]["ref"]["ID"], "paper")
        self.assertEqual(fragment["heat"]["qf_a"]["ref"]["desc"], "london, site")

        for field in ("baset_heating", "baset_cooling"):
            profile = fragment["heat"][field]
            self.assertEqual(profile["working_day"], 18.2)
            self.assertEqual(profile["holiday"], 18.2)
            self.assertIsInstance(profile["working_day"], float)
            self.assertIsInstance(profile["holiday"], float)
            self.assertEqual(profile["ref"]["ID"], "archive")
            self.assertEqual(profile["ref"]["DOI"], "10.0000/archive")
            self.assertEqual(profile["ref"]["desc"], "generic, generic")

        # Site parameter rows under a DayProfile carry the profile-level chip.
        html = params_table(
            {"heat": record["parameters"]["heat"]},
            record["target"],
            rec=record,
            sources=sources,
        )
        self.assertEqual(html.count("B. Archive 2011"), 4)
        self.assertIn("Applies to parameters.heat.baset_heating", html)
        self.assertIn("Applies to parameters.heat.baset_cooling", html)

    def test_scalar_day_profile_rejects_day_leaf_override_and_source_bounds(self):
        repo_records, repo_sources, repo_places = load_all()
        sources = {**repo_sources, **SOURCES}
        places = {**repo_places, **PLACES}
        base = {
            "record": "records/test",
            "schema_version": "2026.5",
            "target": "anthropogenic_emissions",
            "name": "Test anthropogenic heat",
            "place": "london",
            "representativeness": "site",
            "source": "paper",
            "parameters": {
                "heat": {
                    "baset_heating": {"working_day": 18.2, "holiday": 18.2},
                },
            },
        }
        for bad_path in (
            "parameters.heat.baset_heating.working_day",
            "parameters.heat.baset_heating.holiday",
            "parameters.heat",
        ):
            with self.subTest(path=bad_path):
                record = deepcopy(base)
                record["parameter_provenance"] = {bad_path: {"source": "paper"}}
                errors = structural_check(
                    {**repo_records, "records/test": record}, sources, places
                )
                self.assertTrue(
                    any("not an exportable parameter leaf" in error for error in errors),
                    errors,
                )
                with self.assertRaisesRegex(
                    ValueError, "not an exportable parameter leaf"
                ):
                    suews_configuration_fragment(record, sources)

        bounded = deepcopy(base)
        bounded["parameter_provenance"] = {
            "parameters.heat.baset_heating": {
                "source_bounds": {
                    "minimum": 15.0,
                    "maximum": 20.0,
                    "active_role": "within",
                }
            }
        }
        errors = structural_check(
            {**repo_records, "records/test": bounded}, sources, places
        )
        self.assertTrue(
            any("source_bounds require a numeric scalar leaf" in error for error in errors),
            errors,
        )
        with self.assertRaisesRegex(
            ValueError, "source_bounds require a numeric scalar leaf"
        ):
            suews_configuration_fragment(bounded, sources)

        unregistered = deepcopy(base)
        unregistered["parameter_provenance"] = {
            "parameters.heat.baset_heating": {"source": "typo2011"}
        }
        errors = structural_check(
            {**repo_records, "records/test": unregistered}, sources, places
        )
        self.assertTrue(
            any("not in sources.yml" in error for error in errors),
            errors,
        )
        with self.assertRaisesRegex(ValueError, "not in sources.yml"):
            suews_configuration_fragment(unregistered, sources)

        unregistered_record = deepcopy(base)
        unregistered_record["source"] = "typo2011"
        with self.assertRaisesRegex(ValueError, "not in sources.yml"):
            suews_configuration_fragment(unregistered_record, sources)

        # Arbitrary nested malformed DayProfile candidates (non-finite values
        # or non-hour sub-mappings such as {"value": 18.2}) must fail
        # structural_check and direct fragment export consistently with
        # deep_merge.
        for label, bad_shape in (
            ("nan", {"working_day": float("nan"), "holiday": 18.2}),
            ("value_dict", {"working_day": {"value": 18.2}, "holiday": {"value": 18.2}}),
        ):
            with self.subTest(arbitrary_bad=label):
                arbitrary_bad = deepcopy(base)
                arbitrary_bad["parameters"] = {"heat": {"custom": bad_shape}}
                errors = structural_check(
                    {**repo_records, "records/test": arbitrary_bad}, sources, places
                )
                self.assertTrue(
                    any("must be a complete scalar DayProfile" in error for error in errors),
                    errors,
                )
                with self.assertRaisesRegex(
                    ValueError, "must be a complete scalar DayProfile"
                ):
                    suews_configuration_fragment(arbitrary_bad, sources)

        # Archetypes cannot declare parameter_provenance in direct export either.
        arch_pp = {
            "archetype": "archetypes/test",
            "schema_version": "2026.5",
            "target": "anthropogenic_emissions",
            "name": "Test archetype",
            "parameters": {
                "heat": {"baset_heating": {"working_day": 18.2, "holiday": 18.2}}
            },
            "parameter_provenance": {
                "parameters.heat.baset_heating": {"source": "paper"}
            },
        }
        with self.assertRaisesRegex(
            ValueError, "parameter_provenance is allowed only on evidence records"
        ):
            suews_configuration_fragment(arch_pp, sources)

        # Explicitly null parameter_provenance and non-string override fields
        # must fail cleanly in structural_check and direct export rather than
        # raising AttributeError or TypeError.
        null_pp = deepcopy(base)
        null_pp["parameter_provenance"] = None
        errors = structural_check(
            {**repo_records, "records/test": null_pp}, sources, places
        )
        self.assertTrue(
            any("parameter_provenance must be a non-empty mapping" in error for error in errors),
            errors,
        )
        with self.assertRaisesRegex(
            ValueError, "parameter_provenance must be a non-empty mapping"
        ):
            suews_configuration_fragment(null_pp, sources)

        list_src = deepcopy(base)
        list_src["parameter_provenance"] = {
            "parameters.heat.baset_heating": {"source": ["paper"]}
        }
        errors = structural_check(
            {**repo_records, "records/test": list_src}, sources, places
        )
        self.assertTrue(
            any("source must be a string" in error for error in errors),
            errors,
        )
        with self.assertRaisesRegex(ValueError, "source must be a string"):
            suews_configuration_fragment(list_src, sources)

        # Site rendering helpers must not crash on null or non-string
        # parameter_provenance entries.
        params_table(
            null_pp["parameters"],
            "anthropogenic_emissions",
            rec=null_pp,
            sources=sources,
        )
        params_table(
            list_src["parameters"],
            "anthropogenic_emissions",
            rec=list_src,
            sources=sources,
        )

        # Controlled-vocabulary checks (e.g. representativeness) must also
        # reject invalid DayProfile overrides in direct export.
        bad_rep = deepcopy(base)
        bad_rep["parameter_provenance"] = {
            "parameters.heat.baset_heating": {
                "source": "paper",
                "representativeness": "invalid",
            }
        }
        with self.assertRaisesRegex(ValueError, "invalid representativeness"):
            suews_configuration_fragment(bad_rep, sources)

        # Mixed non-string/string keys inside an override (e.g. {source: None, 1: None})
        # must report clean validation errors without crashing sorted() with TypeError.
        mixed_keys = deepcopy(base)
        mixed_keys["parameter_provenance"] = {
            "parameters.heat.baset_heating": {"source": None, 1: None}
        }
        errors = structural_check(
            {**repo_records, "records/test": mixed_keys}, sources, places
        )
        self.assertTrue(
            any("has unknown fields" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("has null fields" in error for error in errors),
            errors,
        )
        with self.assertRaisesRegex(ValueError, "has unknown fields"):
            suews_configuration_fragment(mixed_keys, sources)

        # Unregistered place on a DayProfile override fails when places is passed.
        bad_place = deepcopy(base)
        bad_place["parameter_provenance"] = {
            "parameters.heat.baset_heating": {
                "source": "paper",
                "place": "missing-place",
            }
        }
        with self.assertRaisesRegex(ValueError, "not in places.yml"):
            suews_configuration_fragment(bad_place, sources, places=places)
        page_html = record_page(
            "records/test",
            bad_place,
            {"records/test": bad_place},
            sources,
            {},
            {},
            places=places,
        )
        self.assertNotIn("Model-ready fragment", page_html)

        # Colliding numeric YAML keys (unquoted 1/01, mixed 1/"01", or quoted
        # "1"/"01") must all be refused by _UniqueKeyLoader at parse time,
        # while valid YAML merge keys (<<: *defaults) remain supported.
        for bad_yaml in (
            "1: 0.5\n01: 0.8\n",
            '1: 0.5\n"01": 0.8\n',
            '"1": 0.5\n"01": 0.8\n',
            'defaults: &d\n  1: 0.5\nitem:\n  <<: *d\n  "01": 0.8\n',
            "defaults: &d\n  1: 0.5\nitem:\n  <<: *d\n  01: 0.8\n",
            "item:\n  01: 0.8\n  <<: {1: 0.5}\n",
            "working_day:\n  <<: {1: 0.5}\n  1.0: 0.8\n",
            "item:\n  <<: {1: 0.5, 1: 0.8}\n",
            "qf_a:\n  <<: {working_day: 1, holiday: 2}\n  <<: {working_day: 3}\n",
            "qf_a: &p\n  <<: *p\n  working_day: 1\n  holiday: 2\n",
            "a: &a\n  nested: &b\n    <<: *a\n  <<: *b\n",
        ):
            with self.subTest(bad_yaml=bad_yaml):
                with self.assertRaises(yaml.constructor.ConstructorError):
                    yaml.load(bad_yaml, Loader=_UniqueKeyLoader)
        merged_doc = yaml.load(
            "defaults: &d\n  a: 1\n  b: 2\n  1: 0.5\n"
            "extra: &x\n  b: 9\n  c: 4\n"
            "derived: &e\n  <<: [*d, *x]\n  b: 3\n  1: 0.9\n"
            "item:\n  <<: *e\n",
            Loader=_UniqueKeyLoader,
        )
        self.assertEqual(merged_doc["derived"], {"a": 1, "b": 3, "c": 4, 1: 0.9})
        self.assertEqual(merged_doc["item"], {"a": 1, "b": 3, "c": 4, 1: 0.9})

        # Direct fragment export must copy numeric lists instead of aliasing
        # the canonical record's list object.
        list_rec = deepcopy(BASE_RECORD)
        list_rec["parameters"] = {"thermal_layers": {"dz": [0.1, 0.2]}}
        list_frag = suews_configuration_fragment(list_rec, SOURCES)
        list_frag["thermal_layers"]["dz"]["value"][0] = 9.9
        self.assertEqual(list_rec["parameters"]["thermal_layers"]["dz"][0], 0.1)

    def test_hourly_and_weekly_profiles_are_excluded_from_day_profile_citations(self):
        repo_records, repo_sources, repo_places = load_all()
        sources = {**repo_sources, **SOURCES}
        places = {**repo_places, **PLACES}
        cases = [
            (
                "hourly_root",
                {
                    "working_day": {1: 0.5, 2: 0.5},
                    "holiday": {1: 0.4, 2: 0.4},
                },
                "parameters.working_day",
            ),
            (
                "hourly_nested",
                {
                    "ahprof_24hr": {
                        "working_day": {1: 0.5, 2: 0.5},
                        "holiday": {1: 0.4, 2: 0.4},
                    }
                },
                "parameters.ahprof_24hr",
            ),
            (
                "weekly_daywat",
                {
                    "daywat": {
                        "monday": 1,
                        "tuesday": 1,
                        "wednesday": 1,
                        "thursday": 1,
                        "friday": 1,
                        "saturday": 1,
                        "sunday": 1,
                    }
                },
                "parameters.daywat",
            ),
            (
                "weekly_daywatper",
                {
                    "daywatper": {
                        "monday": 0.5,
                        "tuesday": 0.5,
                        "wednesday": 0.5,
                        "thursday": 0.5,
                        "friday": 0.5,
                        "saturday": 0.5,
                        "sunday": 0.5,
                    }
                },
                "parameters.daywatper.monday",
            ),
            (
                "extra_key_day_profile",
                {
                    "heat": {
                        "three_day": {
                            "working_day": 1.0,
                            "holiday": 1.0,
                            "public_holiday": 1.0,
                        }
                    }
                },
                "parameters.heat.three_day",
            ),
            (
                "context_day_profile",
                {"context": {"qf_a": {"working_day": 1.0, "holiday": 1.0}}},
                "parameters.context.qf_a",
            ),
        ]
        for label, parameters, target_path in cases:
            with self.subTest(case=label):
                record = deepcopy(BASE_RECORD)
                record["parameters"] = parameters
                self.assertNotIn(target_path, export_ref_leaf_paths(record))
                fragment = suews_configuration_fragment(record, SOURCES)
                self.assertNotIn("ref", fragment)
                if "ahprof_24hr" in fragment:
                    self.assertNotIn("ref", fragment["ahprof_24hr"])
                if "daywat" in fragment:
                    self.assertNotIn("ref", fragment["daywat"])
                if "daywatper" in fragment:
                    self.assertNotIn("ref", fragment["daywatper"])
                record["parameter_provenance"] = {target_path: {"source": "paper"}}
                errors = structural_check(
                    {**repo_records, "records/test": record}, sources, places
                )
                self.assertTrue(
                    any("not an exportable parameter leaf" in error for error in errors),
                    errors,
                )

        # Malformed scalar DayProfile candidates (booleans, all-null, or a
        # scalar DayProfile placed directly at root without a field name) are
        # rejected consistently by structural_check and direct export.
        for label, parameters, expected_error in (
            (
                "boolean_day_profile",
                {"heat": {"flag": {"working_day": True, "holiday": False}}},
                "must be a complete scalar DayProfile",
            ),
            (
                "all_null_day_profile",
                {"heat": {"empty": {"working_day": None, "holiday": None}}},
                "must be a complete scalar DayProfile",
            ),
            (
                "root_scalar_day_profile",
                {"working_day": 1.0, "holiday": 1.0},
                "cannot place a scalar DayProfile directly at root",
            ),
            (
                "root_scalar_day_profile_with_context",
                {"context": {"qf_model": 2}, "working_day": 18.2, "holiday": 18.2},
                "cannot place a scalar DayProfile directly at root",
            ),
        ):
            with self.subTest(rejected_case=label):
                record = deepcopy(BASE_RECORD)
                record["parameters"] = parameters
                errors = structural_check(
                    {**repo_records, "records/test": record}, sources, places
                )
                self.assertTrue(
                    any(expected_error in error for error in errors),
                    errors,
                )
                with self.assertRaisesRegex(ValueError, expected_error):
                    suews_configuration_fragment(record, SOURCES)

        self.assertTrue(is_scalar_day_profile({"working_day": 0, "holiday": 0}))
        self.assertFalse(is_scalar_day_profile({"working_day": 18.2}))
        self.assertFalse(is_scalar_day_profile({"holiday": 18.2}))
        self.assertFalse(is_scalar_day_profile({"working_day": 18.2, "holiday": None}))
        self.assertFalse(is_scalar_day_profile({}))
        self.assertFalse(is_scalar_day_profile({"working_day": {1: 0.5}}))
        self.assertFalse(is_scalar_day_profile({"working_day": True, "holiday": False}))

    def test_embedded_ref_and_malformed_day_profile_fields_are_rejected(self):
        repo_records, repo_sources, repo_places = load_all()
        sources = {**repo_sources, **SOURCES}
        places = {**repo_places, **PLACES}

        base = {
            "record": "records/test",
            "schema_version": "2026.5",
            "target": "anthropogenic_emissions",
            "name": "Test anthropogenic heat",
            "place": "london",
            "representativeness": "site",
            "source": "paper",
            "parameters": {"heat": {}},
        }
        embedded_ref = deepcopy(base)
        embedded_ref["parameters"]["heat"]["baset_heating"] = {
            "working_day": 18.2,
            "holiday": 18.2,
            "ref": {"ID": "paper"},
        }
        errors = structural_check(
            {**repo_records, "records/test": embedded_ref}, sources, places
        )
        self.assertTrue(
            any("cannot embed citation metadata ('ref')" in error for error in errors),
            errors,
        )
        with self.assertRaisesRegex(ValueError, "cannot embed citation metadata"):
            suews_configuration_fragment(embedded_ref, sources)

        for label, bad_value in (
            ("empty", {}),
            ("string_day", {"working_day": "7"}),
            ("extra_key", {"working_day": 7, "extra": 1}),
            ("ref_only", {"ref": {"ID": "paper"}}),
            ("scalar", 7),
            ("one_sided", {"working_day": 18.2}),
            ("nan_working_day", {"working_day": float("nan"), "holiday": 18.2}),
            ("inf_working_day", {"working_day": float("inf"), "holiday": 18.2}),
            ("ninf_working_day", {"working_day": float("-inf"), "holiday": 18.2}),
            ("nan_holiday", {"working_day": 18.2, "holiday": float("nan")}),
            ("inf_holiday", {"working_day": 18.2, "holiday": float("inf")}),
            ("ninf_holiday", {"working_day": 18.2, "holiday": float("-inf")}),
        ):
            with self.subTest(bad_day_profile=label):
                record = deepcopy(base)
                record["parameters"]["heat"]["baset_heating"] = bad_value
                errors = structural_check(
                    {**repo_records, "records/test": record}, sources, places
                )
                self.assertTrue(
                    any("must be a complete scalar DayProfile" in error for error in errors),
                    errors,
                )
                with self.assertRaises(ValueError):
                    suews_configuration_fragment(record, sources)

        # Embedded 'ref' is forbidden anywhere in canonical parameters,
        # including top-level, nested, and list-contained 'context' mappings.
        for label, params in (
            ("nested_context_ref", {"heat": {"context": {"ref": {"ID": "paper"}}}}),
            ("top_context_ref", {"context": {"qf_model": 2, "ref": {"ID": "paper"}}}),
            (
                "deep_top_context_ref",
                {"context": {"details": {"ref": {"ID": "paper"}}}},
            ),
            (
                "list_top_context_ref",
                {"context": {"items": [{"ref": {"ID": "paper"}}]}},
            ),
        ):
            with self.subTest(embedded_context=label):
                record = deepcopy(base)
                record["parameters"] = params
                errors = structural_check(
                    {**repo_records, "records/test": record}, sources, places
                )
                self.assertTrue(
                    any("cannot embed citation metadata ('ref')" in error for error in errors),
                    errors,
                )
                with self.assertRaisesRegex(ValueError, "cannot embed citation metadata"):
                    suews_configuration_fragment(record, sources)

        # Scalar DayProfiles inside lists are rejected consistently across
        # structural checks and direct export.
        for label, params in (
            ("anonymous_list_dp", {"items": [{"working_day": 1.0, "holiday": 1.0}]}),
            (
                "named_list_dp",
                {"items": [{"baset_heating": {"working_day": 1.0, "holiday": 1.0}}]},
            ),
        ):
            with self.subTest(list_day_profile=label):
                record = deepcopy(base)
                record["parameters"] = params
                errors = structural_check(
                    {**repo_records, "records/test": record}, sources, places
                )
                self.assertTrue(
                    any("inside a list" in error for error in errors),
                    errors,
                )
                with self.assertRaisesRegex(ValueError, "inside a list"):
                    suews_configuration_fragment(record, sources)

        # Every recognised SuPy 2026.6.5 scalar DayProfile field (including
        # co2.trafficrate) accepts complete finite profiles and rejects {}.
        self.assertIn("trafficrate", SCALAR_DAY_PROFILE_FIELDS)
        for field in sorted(SCALAR_DAY_PROFILE_FIELDS):
            branch = "co2" if field in {"fcef_v_kgkm", "trafficrate"} else "heat"
            with self.subTest(field=field):
                good = deepcopy(base)
                good["parameters"] = {
                    branch: {field: {"working_day": 1.5, "holiday": 0.5}}
                }
                self.assertEqual(
                    structural_check(
                        {**repo_records, "records/test": good}, sources, places
                    ),
                    [],
                )
                frag = suews_configuration_fragment(good, sources)
                self.assertEqual(frag[branch][field]["ref"]["ID"], "paper")

                bad = deepcopy(base)
                bad["parameters"] = {branch: {field: {}}}
                errors = structural_check(
                    {**repo_records, "records/test": bad}, sources, places
                )
                self.assertTrue(
                    any("must be a complete scalar DayProfile" in error for error in errors),
                    errors,
                )
                with self.assertRaises(ValueError):
                    suews_configuration_fragment(bad, sources)

        # Hourly profile targets cannot carry scalar DayProfile fields (direct
        # or nested inside bare containers alongside valid hourly sides).
        for label, params in (
            ("direct_dp", {"qf_a": {"working_day": 1.0, "holiday": 2.0}}),
            (
                "bare_container_dp",
                {
                    "working_day": {h: 1.0 for h in range(1, 25)},
                    "holiday": {h: 1.0 for h in range(1, 25)},
                    "daywat": {"qf_a": {"working_day": 1.0, "holiday": 2.0}},
                },
            ),
        ):
            with self.subTest(hourly_scalar_dp=label):
                bad_profile_target = deepcopy(base)
                bad_profile_target["target"] = "profile.energy-use"
                bad_profile_target["parameters"] = params
                profile_errors = structural_check(
                    {**repo_records, "records/test": bad_profile_target},
                    sources,
                    places,
                )
                self.assertTrue(
                    any(
                        "cannot carry scalar DayProfile" in error
                        for error in profile_errors
                    ),
                    profile_errors,
                )
                with self.assertRaisesRegex(
                    ValueError, "cannot carry scalar DayProfile"
                ):
                    suews_configuration_fragment(bad_profile_target, sources)

        # Known hourly-profile fields (even on site archetypes or with extra
        # keys like public_holiday, or scalar values) cannot carry non-indexed
        # day values, standalone profile.* records with non-indexed day values
        # plus extra keys fail, nested parameters.*.legacy fails, and
        # non-mapping parameters (including on construction records) fail cleanly.
        for label, ahprof_val in (
            ("scalar_pair", {"working_day": 1.0, "holiday": 2.0}),
            (
                "scalar_with_public_holiday",
                {"working_day": 1.0, "holiday": 2.0, "public_holiday": 3.0},
            ),
            ("bare_scalar", 7),
            ("value_only_dict", {"value": 7}),
            (
                "nested_scalar_dp_in_public_holiday",
                {
                    "working_day": {1: 0.5, 2: 0.5},
                    "public_holiday": {"working_day": 1.0, "holiday": 2.0},
                },
            ),
        ):
            with self.subTest(bad_hourly_field=label):
                bad_hourly_field = deepcopy(base)
                bad_hourly_field["target"] = "site"
                bad_hourly_field["parameters"] = {"heat": {"ahprof_24hr": ahprof_val}}
                hourly_field_errors = structural_check(
                    {**repo_records, "records/test": bad_hourly_field}, sources, places
                )
                self.assertTrue(
                    any("hourly profile field" in error for error in hourly_field_errors),
                    hourly_field_errors,
                )
                with self.assertRaisesRegex(ValueError, "hourly profile field"):
                    suews_configuration_fragment(bad_hourly_field, sources)

        bad_standalone_hourly = deepcopy(base)
        bad_standalone_hourly["target"] = "profile.energy-use"
        bad_standalone_hourly["parameters"] = {
            "working_day": 1.0,
            "holiday": 2.0,
            "public_holiday": 3.0,
        }
        standalone_errors = structural_check(
            {**repo_records, "records/test": bad_standalone_hourly}, sources, places
        )
        self.assertTrue(
            any("non-indexed day values" in error for error in standalone_errors),
            standalone_errors,
        )
        with self.assertRaisesRegex(ValueError, "non-indexed day values"):
            suews_configuration_fragment(bad_standalone_hourly, sources)

        bad_standalone_extra_key = deepcopy(base)
        bad_standalone_extra_key["target"] = "profile.energy-use"
        bad_standalone_extra_key["parameters"] = {
            "working_day": {1: 0.5, 2: 0.5},
            "holiday": {1: 0.4, 2: 0.4},
            "value": 7,
        }
        extra_key_errors = structural_check(
            {**repo_records, "records/test": bad_standalone_extra_key}, sources, places
        )
        self.assertTrue(
            any("valid indexed day schedule" in error for error in extra_key_errors),
            extra_key_errors,
        )
        with self.assertRaisesRegex(ValueError, "valid indexed day schedule"):
            suews_configuration_fragment(bad_standalone_extra_key, sources)

        bad_new_indexed = deepcopy(base)
        bad_new_indexed["parameters"] = {
            "custom_schedule": {"working_day": {1: 0.5}, "value": 7}
        }
        new_idx_errors = structural_check(
            {**repo_records, "records/test": bad_new_indexed}, sources, places
        )
        self.assertTrue(
            any("valid indexed day schedule" in error for error in new_idx_errors),
            new_idx_errors,
        )
        with self.assertRaisesRegex(ValueError, "valid indexed day schedule"):
            suews_configuration_fragment(bad_new_indexed, sources)

        bad_root_indexed = deepcopy(base)
        bad_root_indexed["target"] = "anthropogenic_emissions"
        bad_root_indexed["parameters"] = {"working_day": {1: 0.5}, "value": 7}
        root_idx_errors = structural_check(
            {**repo_records, "records/test": bad_root_indexed}, sources, places
        )
        self.assertTrue(
            any("valid indexed day schedule" in error for error in root_idx_errors),
            root_idx_errors,
        )
        with self.assertRaisesRegex(ValueError, "valid indexed day schedule"):
            suews_configuration_fragment(bad_root_indexed, sources)

        # List-indexed construction layer paths stay outside the default
        # parameter_provenance override surface (matching origin/main,
        # source_bounds resolution, and construction table display).
        list_override_rec = deepcopy(base)
        list_override_rec["target"] = "construction"
        list_override_rec["parameters"] = {
            "roof": [{"material": "records/materials/generic--hertwig2024a--steel", "thickness": 0.1}]
        }
        self.assertNotIn(
            "parameters.roof.0.thickness", export_ref_leaf_paths(list_override_rec)
        )

        # Dotted or empty string parameter keys are rejected so they cannot
        # collide with list-indexed, nested, or root paths.
        for label, bad_params in (
            ("dotted_key", {"layers": [{"thickness": 0.1}], "layers.0.thickness": 0.2}),
            ("empty_key", {"": {"heat": {"qf_a": {"working_day": 1.0, "holiday": 1.0}}}}),
        ):
            with self.subTest(ambiguous_key=label):
                bad_key_rec = deepcopy(base)
                bad_key_rec["parameters"] = bad_params
                key_errors = structural_check(
                    {**repo_records, "records/test": bad_key_rec}, sources, places
                )
                self.assertTrue(
                    any("empty or '.'" in error for error in key_errors),
                    key_errors,
                )
                with self.assertRaisesRegex(ValueError, "empty or"):
                    suews_configuration_fragment(bad_key_rec, sources)

        # Direct wrap_ref calls must ignore list-indexed ref_overrides for both
        # scalar and numeric-list children inside lists of mappings.
        from check_db import wrap_ref

        base_ref = {"ID": "paper", "DOI": None, "desc": "base"}
        ovr_ref = {"ID": "other", "DOI": None, "desc": "override"}
        wrapped_list = wrap_ref(
            {"layers": [{"thickness": 0.1, "dz": [0.05, 0.05]}]},
            base_ref,
            {
                "parameters.layers.0.thickness": ovr_ref,
                "parameters.layers.0.dz": ovr_ref,
            },
        )
        self.assertEqual(wrapped_list["layers"][0]["thickness"]["ref"], base_ref)
        self.assertEqual(wrapped_list["layers"][0]["dz"]["ref"], base_ref)

        # All five SuPy 2026.6.5 ten-minute profile fields reject fresh scalar
        # DayProfile dicts in structural validation and direct export.
        for tm_field in (
            "profile_appliance",
            "profile_flow_hot_water",
            "profile_metabolism",
            "profile_setpoint_temperature_cooling_air",
            "profile_setpoint_temperature_heating_air",
        ):
            with self.subTest(ten_minute_field=tm_field):
                tm_rec = deepcopy(base)
                tm_rec["parameters"] = {
                    "stebbs": {tm_field: {"working_day": 1.0, "holiday": 2.0}}
                }
                tm_errors = structural_check(
                    {**repo_records, "records/test": tm_rec}, sources, places
                )
                self.assertTrue(
                    any("hourly profile field" in error for error in tm_errors),
                    tm_errors,
                )
                with self.assertRaisesRegex(ValueError, "hourly profile field"):
                    suews_configuration_fragment(tm_rec, sources)

        for label, target, params in (
            (
                "top_legacy_with_hourly",
                "profile.energy-use",
                {
                    "working_day": {h: 1.0 for h in range(1, 25)},
                    "holiday": {h: 1.0 for h in range(1, 25)},
                    "legacy": 0,
                },
            ),
            (
                "nested_heat_legacy",
                "anthropogenic_emissions",
                {"heat": {"legacy": {"BaseT_HC": 18.2}}},
            ),
        ):
            with self.subTest(bad_params_legacy=label):
                bad_params_legacy = deepcopy(base)
                bad_params_legacy["target"] = target
                bad_params_legacy["parameters"] = params
                legacy_errors = structural_check(
                    {**repo_records, "records/test": bad_params_legacy}, sources, places
                )
                self.assertTrue(
                    any("cannot carry 'legacy'" in error for error in legacy_errors),
                    legacy_errors,
                )
                with self.assertRaisesRegex(ValueError, "cannot carry 'legacy'"):
                    suews_configuration_fragment(bad_params_legacy, sources)

        for target in ("anthropogenic_emissions", "construction"):
            for label, bad_params in (("null", None), ("list", []), ("zero", 0)):
                with self.subTest(target=target, non_mapping_params=label):
                    bad_non_map = deepcopy(base)
                    bad_non_map["target"] = target
                    bad_non_map["parameters"] = bad_params
                    bad_non_map["legacy"] = {"working_day": {0: -999}}
                    nm_errors = structural_check(
                        {**repo_records, "records/test": bad_non_map}, sources, places
                    )
                    self.assertTrue(
                        any("must be a mapping" in error for error in nm_errors),
                        nm_errors,
                    )
                    with self.assertRaisesRegex(ValueError, "must be a mapping"):
                        suews_configuration_fragment(bad_non_map, sources)

        # Weekly profile fields cannot carry scalar DayProfiles, and malformed
        # construction roof/wall layer containers must report structural errors
        # instead of being silently skipped.
        bad_weekly = deepcopy(base)
        bad_weekly["target"] = "site"
        bad_weekly["parameters"] = {
            "irrigation": {"daywat": {"working_day": 1, "holiday": 0}}
        }
        weekly_errors = structural_check(
            {**repo_records, "records/test": bad_weekly}, sources, places
        )
        self.assertTrue(
            any("weekly profile field" in error for error in weekly_errors),
            weekly_errors,
        )
        with self.assertRaisesRegex(ValueError, "weekly profile field"):
            suews_configuration_fragment(bad_weekly, sources)

        bad_const_non_list = deepcopy(base)
        bad_const_non_list["target"] = "construction"
        bad_const_non_list["parameters"] = {
            "roof": {1: {"material": "records/materials/missing", "thickness": 0.1}}
        }
        const_errors = structural_check(
            {**repo_records, "records/test": bad_const_non_list}, sources, places
        )
        self.assertTrue(
            any("parameters.roof must be a list of layers" in error for error in const_errors),
            const_errors,
        )

        bad_const_non_map_layer = deepcopy(base)
        bad_const_non_map_layer["target"] = "construction"
        bad_const_non_map_layer["parameters"] = {"wall": ["not-a-dict"]}
        const_layer_errors = structural_check(
            {**repo_records, "records/test": bad_const_non_map_layer}, sources, places
        )
        self.assertTrue(
            any("parameters.wall[0] must be a mapping" in error for error in const_layer_errors),
            const_layer_errors,
        )

        oversized_int = deepcopy(base)
        oversized_int["parameters"] = {
            "heat": {"baset_heating": {"working_day": 10**309, "holiday": 18.2}}
        }
        oversized_errors = structural_check(
            {**repo_records, "records/test": oversized_int}, sources, places
        )
        self.assertTrue(
            any(
                "must be a complete scalar DayProfile" in error
                for error in oversized_errors
            ),
            oversized_errors,
        )
        with self.assertRaisesRegex(ValueError, "must be a complete scalar DayProfile"):
            suews_configuration_fragment(oversized_int, sources)


if __name__ == "__main__":
    unittest.main()
