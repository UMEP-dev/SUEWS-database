"""Regression tests for Ward et al. (2016) coupled base-temperature exports."""

from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from check_db import load_all  # noqa: E402
from export_record import assemble  # noqa: E402
from provenance import load_provenance_sidecars  # noqa: E402


LONDON_RECORD = "records/anthropogenic/london--ward2016"
PINNED_SOURCE = "umep-dev2016a-anthropogenic-heat-table"
PINNED_URL = (
    "https://github.com/UMEP-dev/SUEWS/blob/"
    "57b25c10d05000a862bbf8bd34b0122ce26d267d/"
    "ReleaseRepo/InputTables/2016a/SUEWS_AnthropogenicHeat.txt"
)
EXPECTED_BASET_REF = {
    "ID": LONDON_RECORD,
    "DOI": "10.1016/j.jhydrol.2011.10.001",
    "desc": (
        "Jarvi et al. (2011), Table 2b, general SUEWS anthropogenic heat base "
        "temperature TBaseQF (p. 223)"
    ),
}
EXPECTED_WARD_REF = {
    "ID": LONDON_RECORD,
    "DOI": "10.1016/j.uclim.2016.05.001",
    "desc": (
        "Ward et al. (2016), Table 3, central-London anthropogenic heat "
        "coefficients (p. 12)"
    ),
}
EXPECTED_WARD_COEFFS = {
    "qf_a": {"working_day": 0.3743, "holiday": 0.3412},
    "qf_b": {"working_day": 0, "holiday": 0},
    "qf_c": {"working_day": 0.0073, "holiday": 0.0067},
}


class WardBaseTemperatureExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records, cls.sources, _ = load_all()
        cls.sidecars, cls.sidecar_errors = load_provenance_sidecars()

    def test_v2016a_text_table_source_is_distinct_from_workbook(self):
        self.assertIn(PINNED_SOURCE, self.sources)
        self.assertIn("umep-dev2016a", self.sources)
        self.assertEqual(self.sources[PINNED_SOURCE]["url"], PINNED_URL)
        self.assertEqual(self.sources[PINNED_SOURCE]["year"], 2016)
        self.assertNotEqual(
            self.sources[PINNED_SOURCE]["url"],
            self.sources["umep-dev2016a"]["url"],
        )

    def test_standalone_london_record_exports_coupled_base_temperatures(self):
        rec = self.records[LONDON_RECORD]
        self.assertEqual(rec["legacy"]["BaseT_HC"], 18.2)
        self.assertEqual(
            rec["parameter_provenance"]["parameters.heat.qf_b"],
            {"method": "assumed"},
        )
        for field in ("baset_heating", "baset_cooling"):
            self.assertEqual(
                rec["parameters"]["heat"][field],
                {"working_day": 18.2, "holiday": 18.2},
            )
            self.assertEqual(
                rec["parameter_provenance"][f"parameters.heat.{field}"],
                {
                    "source": "jarvi2011",
                    "method": "literature",
                    "place": "generic",
                    "representativeness": "generic",
                },
            )

        fragment = assemble(LONDON_RECORD, self.records, self.sources)
        heat = fragment["heat"]
        for field in ("baset_heating", "baset_cooling"):
            with self.subTest(field=field):
                self.assertEqual(
                    heat[field],
                    {
                        "working_day": 18.2,
                        "holiday": 18.2,
                        "ref": EXPECTED_BASET_REF,
                    },
                )
        for field, expected_values in EXPECTED_WARD_COEFFS.items():
            with self.subTest(field=field):
                self.assertEqual(
                    heat[field],
                    {**expected_values, "ref": EXPECTED_WARD_REF},
                )

    def test_london_sidecar_evidence_scopes_and_roles(self):
        self.assertEqual(self.sidecar_errors, [])
        sidecar = self.sidecars[LONDON_RECORD]
        evidence = sidecar["assessment"]["evidence"]
        param_sources = [
            item for item in evidence if item.get("role") == "parameter_source"
        ]
        self.assertEqual(len(param_sources), 2)
        by_source = {item["source"]: item for item in param_sources}
        self.assertEqual(set(by_source), {"ward2016", "jarvi2011"})
        ward_paths = set(by_source["ward2016"]["parameter_paths"])
        jarvi_paths = set(by_source["jarvi2011"]["parameter_paths"])
        self.assertEqual(
            ward_paths,
            {
                "parameters.heat.qf_a",
                "parameters.heat.qf_b",
                "parameters.heat.qf_c",
            },
        )
        self.assertEqual(
            jarvi_paths,
            {
                "parameters.heat.baset_heating",
                "parameters.heat.baset_cooling",
            },
        )
        self.assertTrue(ward_paths.isdisjoint(jarvi_paths))

        compilations = [
            item for item in evidence if item.get("role") == "compilation"
        ]
        self.assertEqual(len(compilations), 1)
        self.assertEqual(compilations[0]["source"], PINNED_SOURCE)
        self.assertEqual(
            set(compilations[0]["parameter_paths"]),
            ward_paths | jarvi_paths,
        )

    def test_all_ward_regions_drop_override_and_inherit_18_2(self):
        self.assertEqual(self.sidecar_errors, [])
        regions = sorted(
            path
            for path, rec in self.records.items()
            if path.startswith("archetypes/regions/")
            and rec.get("uses", {}).get("anthropogenic_emissions") == LONDON_RECORD
        )
        self.assertTrue(regions)
        self.assertIn("archetypes/regions/central-africa", regions)
        for path in regions:
            with self.subTest(region=path):
                rec = self.records[path]
                self.assertNotIn("parameters", rec)
                self.assertEqual(rec["legacy"]["BaseT_HC"], 18.2)

                heat = assemble(path, self.records, self.sources)[
                    "anthropogenic_emissions"
                ]["heat"]
                for field in ("baset_heating", "baset_cooling"):
                    self.assertEqual(
                        heat[field],
                        {
                            "working_day": 18.2,
                            "holiday": 18.2,
                            "ref": EXPECTED_BASET_REF,
                        },
                    )
                for field, expected_values in EXPECTED_WARD_COEFFS.items():
                    self.assertEqual(
                        heat[field],
                        {**expected_values, "ref": EXPECTED_WARD_REF},
                    )

                sidecar = self.sidecars[path]
                self.assertEqual(sidecar["provenance_format_version"], "1.1")
                self.assertEqual(
                    sidecar["assessment"]["composition_role"], "legacy_fallback"
                )
                expected_status = (
                    "curation_required"
                    if path
                    in (
                        "archetypes/regions/eastern-asia",
                        "archetypes/regions/eastern-europe",
                    )
                    else "agent_assessed"
                )
                self.assertEqual(sidecar["assessment"]["status"], expected_status)
                self.assertEqual(
                    sidecar["assessment"]["findings"]["values"]["conclusion"],
                    "not_applicable",
                )

    def test_all_ward_countries_inherit_18_2_and_profile_refs(self):
        ward_regions = {
            path
            for path, rec in self.records.items()
            if path.startswith("archetypes/regions/")
            and rec.get("uses", {}).get("anthropogenic_emissions") == LONDON_RECORD
        }
        countries = sorted(
            path
            for path, rec in self.records.items()
            if path.startswith("archetypes/countries/")
            and rec.get("region_ref") in ward_regions
        )
        self.assertTrue(countries)
        self.assertIn("archetypes/countries/ecuador", countries)
        for path in countries:
            with self.subTest(country=path):
                heat = assemble(path, self.records, self.sources)[
                    "anthropogenic_emissions"
                ]["heat"]
                for field in ("baset_heating", "baset_cooling"):
                    self.assertEqual(
                        heat[field],
                        {
                            "working_day": 18.2,
                            "holiday": 18.2,
                            "ref": EXPECTED_BASET_REF,
                        },
                    )
                for field, expected_values in EXPECTED_WARD_COEFFS.items():
                    self.assertEqual(
                        heat[field],
                        {**expected_values, "ref": EXPECTED_WARD_REF},
                    )


if __name__ == "__main__":
    unittest.main()
