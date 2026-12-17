"""Regression tests for the repo-local mixed_thermal_layers target (#1204)."""

from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_site import (  # noqa: E402
    build_graph,
    build_search_index,
    doc_url,
    load_site_policy,
    load_site_provenance,
    record_page,
    surface_of,
)
from check_db import LOCAL_TARGETS, load_all  # noqa: E402
from export_record import assemble  # noqa: E402


LODZ_MIXED = "records/surfaces/bsoil/lodz--offerle2005--thermal-layers"


class MixedThermalLayersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records, cls.sources, cls.places = load_all()
        cls.sidecars = load_site_provenance()
        cls.policy = load_site_policy()
        cls.used_by, cls.cluster = build_graph(cls.records)
        cls.classification = yaml.safe_load(
            (ROOT / "schema/parameter_classification.yml").read_text()
        )["parameters"]
        cls.record_scale = yaml.safe_load(
            (ROOT / "schema/record_scale.yml").read_text()
        )["records"]

    def test_target_is_registered_and_classified(self):
        self.assertIn("mixed_thermal_layers", LOCAL_TARGETS)
        for field in ("dz", "k", "rho_cp"):
            key = f"mixed_thermal_layers.thermal_layers.{field}"
            self.assertIn(key, self.classification)
            entry = self.classification[key]
            self.assertEqual(entry["admission"], "held")
            self.assertEqual(entry["type"], "physical_attribute")
            self.assertEqual(entry["status"], "clear")
            self.assertIs(entry["activity"], False)

    def test_lodz_record_metadata_values_and_scale(self):
        rec = self.records[LODZ_MIXED]
        self.assertEqual(rec["record"], LODZ_MIXED)
        self.assertEqual(rec["target"], "mixed_thermal_layers")
        self.assertEqual(rec["name"], "Road and soil (mixed)")
        self.assertEqual(rec["legacy_id"], 52240004)
        self.assertEqual(rec["source"], "offerle2005")
        self.assertEqual(rec["place"], "lodz")
        self.assertEqual(
            rec["parameters"]["thermal_layers"],
            {
                "dz": [0.1, 0.25, 1, 3],
                "k": [0.76, 0.74, 0.63, 0.63],
                "rho_cp": [1500000, 1900000, 1200000, 1200000],
            },
        )
        self.assertEqual(self.record_scale[LODZ_MIXED]["scale"], "facet_typology")

    def test_surface_of_prefers_target_over_directory(self):
        self.assertIsNone(surface_of(LODZ_MIXED, self.records[LODZ_MIXED]))
        self.assertIsNone(
            surface_of(
                "records/surfaces/bsoil/synthetic--test--thermal-layers",
                {"target": "mixed_thermal_layers"},
            )
        )
        self.assertEqual(
            surface_of(
                "records/surfaces/bsoil/synthetic--bsoil--thermal-layers",
                {"target": "land_cover.bsoil"},
            ),
            "bsoil",
        )
        self.assertEqual(
            surface_of("records/surfaces/bsoil/no-target", {}),
            "bsoil",
        )

    def test_site_rendering_and_search_index_exclude_bare_soil(self):
        self.assertIsNone(doc_url("mixed_thermal_layers", "thermal_layers.dz"))

        index = build_search_index(
            self.records, self.sources, self.places, self.sidecars, self.policy
        )
        entry = next(item for item in index if item["path"] == LODZ_MIXED)
        self.assertIsNone(entry["surface"])
        self.assertEqual(entry["name"], "Road and soil (mixed)")
        self.assertEqual(entry["family"], "thermal-layers")

        page = record_page(
            LODZ_MIXED,
            self.records[LODZ_MIXED],
            self.records,
            self.sources,
            self.used_by,
            self.cluster,
            sidecars=self.sidecars,
            policy=self.policy,
        )
        body = page.split("</head>", 1)[1]
        self.assertIn("Road and soil (mixed)", body)
        self.assertNotIn("Bare soil", body)
        self.assertNotIn("surface=bsoil", body)
        self.assertNotIn("acc-soil", body)
        self.assertIn("hv acc-none", body)
        self.assertIn("Mixed thermal-layers record export", body)
        self.assertNotIn("Model-ready fragment", body)
        self.assertNotIn("Paste under", body)
        self.assertNotIn("paste under <code>land_cover.bsoil", body.lower())
        self.assertNotIn("paste under <code>land_cover.common", body.lower())

    def test_direct_and_archetype_export_behaviour(self):
        fragment = assemble(LODZ_MIXED, self.records, self.sources)
        self.assertIn("thermal_layers", fragment)
        self.assertEqual(fragment["thermal_layers"]["dz"]["value"], [0.1, 0.25, 1, 3])
        self.assertEqual(
            fragment["thermal_layers"]["dz"]["ref"]["DOI"], "10.1002/joc.1198"
        )

        extended = deepcopy(self.records)
        extended["archetypes/surfaces/bsoil/synthetic--mixed-ref"] = {
            "archetype": "archetypes/surfaces/bsoil/synthetic--mixed-ref",
            "schema_version": "2026.5",
            "target": "land_cover.bsoil",
            "name": "Synthetic mixed ref",
            "uses": {
                "mixed_thermal_layers": LODZ_MIXED,
                "thermal_layers": LODZ_MIXED,
            },
        }
        assembled = assemble(
            "archetypes/surfaces/bsoil/synthetic--mixed-ref",
            extended,
            self.sources,
        )
        self.assertEqual(assembled, {})

        result = subprocess.run(
            [sys.executable, "scripts/export_record.py", LODZ_MIXED],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn(
            "# target: mixed_thermal_layers  (repo-local; not a direct SUEWS YAML paste path)",
            result.stdout,
        )
        self.assertNotIn("paste under this path", result.stdout)

    def test_sidecar_is_reassessed_and_cites_issue_and_comment(self):
        sidecar = self.sidecars[LODZ_MIXED]
        assessment = sidecar["assessment"]
        self.assertEqual(assessment["status"], "agent_assessed")
        for key in ("name", "target", "identity", "values", "source", "place",
                    "representativeness", "urban_setting", "method"):
            self.assertEqual(assessment["findings"][key]["conclusion"], "supported")
        self.assertIn(
            "https://github.com/UMEP-dev/SUEWS-database/issues/990#issuecomment-7769466119",
            assessment["findings"]["target"]["note"],
        )
        self.assertIn(
            "https://github.com/UMEP-dev/SUEWS-database/issues/1204",
            assessment["findings"]["target"]["issue_urls"],
        )
        self.assertEqual(sidecar["verification"]["attestations"], [])


if __name__ == "__main__":
    unittest.main()
