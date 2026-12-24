"""The leaf growth records must stay the re-fit that their sidecars describe."""
from __future__ import annotations

import csv
import datetime as dt
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fit_leaf_growth as leaf  # noqa: E402

SUEWS_LAI = ROOT / "tests" / "fixtures" / "leaf_growth_suews.csv"
SURFACES = "records/surfaces/"


class LeafGrowthTests(unittest.TestCase):
    def test_sets_cover_every_surface_entry(self):
        used = {}
        for path in (ROOT / "db" / "archetypes" / "surfaces").glob("*/*.yml"):
            uses = yaml.safe_load(path.read_text(encoding="utf-8")).get("uses", {})
            if "leaf_growth_power" not in uses:
                continue
            name = uses["leaf_growth_power"][len(SURFACES):-len("--lai-power")]
            lai = uses["leaf_area_index"].split("/")[-1]
            phenology = uses["vegetation_growth"].split("/")[-1][:-len("--phenology")]
            used.setdefault(name, set()).add((lai, phenology))
        described = {name: {case[1:] for case in cases}
                     for name, (_, cases) in leaf.SETS.items()}
        self.assertEqual(used, described)

    def test_stored_values_are_the_fit(self):
        temperature = leaf.load_temperature()
        for name in leaf.SETS:
            with self.subTest(record=name):
                self.assertEqual(leaf.stored(name),
                                 leaf.Problem(name, temperature).fit())

    def test_equations_follow_suews(self):
        """Deciduous LAI of SUEWS runs for 2020-2021, before and after the change.

        ``temperature`` is the mean of the daily minimum and maximum air
        temperature that the run used. SUEWS 2026.11.27.dev6, which has the same
        LAI equation as release 2026.6.5, ran the published rates, and
        2026.12.23.dev32 the re-fitted ones. SUEWS counts the hours with
        sunlight where the script uses the astronomical day length.
        """
        runs = {}
        with SUEWS_LAI.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                runs.setdefault((row["version"], row["city"]), []).append(row)
        temperature = leaf.load_temperature()
        for city, latitude, name, lai_type in (
                ("warsaw", 52.23, "dectr/zurich--stagakis-s2024", 1),
                ("beijing", 39.90, "dectr/beijing--zheng-y2023", 0)):
            problem = leaf.Problem(name, temperature)
            _, lai, phenology, _, _ = problem.cases[0]
            for version in ("2026.11.27.dev6", "2026.12.23.dev32"):
                with self.subTest(city=city, version=version):
                    rows = runs[version, city]
                    series = [(dt.date.fromisoformat(row["date"]).timetuple().tm_yday,
                               float(row["temperature"])) for row in rows]
                    if version == "2026.11.27.dev6":
                        model = leaf.accumulated_lai(series, latitude, lai, phenology,
                                                     problem.published, lai_type)
                    else:
                        model = leaf.increment_lai(series, lai, phenology,
                                                   problem.exponents, leaf.stored(name))
                    error = [abs(a - float(row["lai"])) for a, row in zip(model, rows)]
                    self.assertLess(sum(error) / len(error), 0.02)
                    self.assertGreater(max(model) - min(model), 2)


if __name__ == "__main__":
    unittest.main()
