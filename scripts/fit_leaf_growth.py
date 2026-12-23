#!/usr/bin/env python3
"""Re-fit the leaf growth coefficients to the daily-increment LAI equation.

SUEWS releases up to 2026.6.5 change LAI by the degree days accumulated since
the start of the season. Later versions use the degree days of the current day,
within fixed seasons. Published coefficients belong to the first form and give
a wrong or much weaker seasonal cycle in the second.

For each published set this script runs the first form with the published
coefficients, then searches for the four coefficients with which the second
form comes closest to that LAI series: ``growth_gdd``, ``senescence_sdd``,
``gdd_base`` and ``sdd_base``. The LAI range, the base temperatures and the two
exponents are not fitted. A set used with more than one LAI range or
base-temperature record is fitted to all of those series at once.

The result is a translation between two equations. It is no closer to observed
LAI than the published set was.

``scripts/data/leaf_growth_temperature.csv`` holds the daily mean of the
minimum and maximum 2 m air temperature (degC, local solar time) computed from
the hourly NASA POWER series at ``COORDINATES``, 2012-2023.

SUEWS starts one leaf-off branch when the day has at most 12 h of sunlight,
counted from the radiation input. This script uses the astronomical day length.

The reanalysis cells are cooler than the cities. Warming the three mid-latitude
series by 1 K raises the misfit of the stored values by at most 0.03 over that
of a new fit, except for deciduous trees in Zurich (0.04).

    python3 scripts/fit_leaf_growth.py           # fit and print
    python3 scripts/fit_leaf_growth.py --check   # misfit of the stored records
"""
from __future__ import annotations

import csv
import datetime as dt
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
TEMPERATURE = ROOT / "scripts" / "data" / "leaf_growth_temperature.csv"
COORDINATES = {  # latitude, longitude
    "london": (51.5, -0.12),
    "beijing": (39.97, 116.37),
    "zurich": (47.38, 8.52),
    "helsinki": (60.2, 24.96),
}
SPIN_UP_DAYS = 366

# Published coefficients: growth_lai, growth_gdd, senescence_lai, senescence_sdd
JARVI2014 = (0.04, 0.001, -1.5, 0.0015)
ZHENG2023 = (-1.42, 0.00258, 2, 0.0001)
STAGAKIS2025 = (0.04, 0.0005, -1.5, 0.0025)
HAVU2024 = (0.04, 0.002, -1.5, 0.0005)

# lai-power record: published set, then the city, LAI-range record and
# base-temperature record of every surface entry that uses it. London also
# stands for Swindon.
WARD_LAI = "se-england--ward2016--lai"
SETS = {
    "dectr/beijing--zheng-y2023": (ZHENG2023, [
        ("beijing", "beijing--ward2013--lai", "beijing--zheng-y2023")]),
    "dectr/helsinki--havu-m2024": (HAVU2024, [
        ("helsinki", WARD_LAI, "helsinki--havu-m2024"),
        ("helsinki", "zurich--jarvi2011--lai--deciduous-tree-sample-data-c",
         "helsinki--havu-m2024"),
        ("helsinki", WARD_LAI, "helsinki--jarvi2014")]),
    "dectr/se-england--ward2016": (JARVI2014, [
        ("london", WARD_LAI, "se-england--ward2016"),
        ("helsinki", WARD_LAI, "helsinki--jarvi2014")]),
    "dectr/zurich--stagakis-s2024": (STAGAKIS2025, [
        ("zurich", "zurich--stagakis-s2024--lai", "zurich--stagakis-s2024")]),
    "evetr/beijing--zheng-y2023": (ZHENG2023, [
        ("beijing", "beijing--ward2016--lai", "beijing--zheng-y2023")]),
    "evetr/helsinki--havu-m2024": (JARVI2014, [
        ("helsinki", WARD_LAI, "helsinki--havu-m2024"),
        ("helsinki", WARD_LAI, "helsinki--jarvi2014")]),
    "evetr/se-england--ward2016": (JARVI2014, [
        ("london", WARD_LAI, "se-england--ward2016")]),
    "evetr/zurich--stagakis-s2024": (STAGAKIS2025, [
        ("zurich", WARD_LAI, "zurich--stagakis-s2024")]),
    "grass/beijing--zheng-y2023": (ZHENG2023, [
        ("beijing", WARD_LAI, "beijing--zheng-y2023")]),
    "grass/helsinki--havu-m2024": (HAVU2024, [
        ("helsinki", "se-england--havu-m2024--lai", "helsinki--havu-m2024")]),
    "grass/se-england--ward2016": (JARVI2014, [
        ("london", WARD_LAI, "se-england--ward2016"),
        ("helsinki", "se-england--havu-m2024--lai", "helsinki--jarvi2014")]),
    "grass/zurich--stagakis-s2024": (STAGAKIS2025, [
        ("zurich", "zurich--ao2018--lai", "zurich--stagakis-s2024")]),
}


def load_lai(name):
    path = ROOT / "db" / "records" / "surfaces" / f"{name}.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))["parameters"]["lai"]


def load_temperature():
    """Return {city: [(day of year, temperature), ...]}."""
    with TEMPERATURE.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    days = [dt.date.fromisoformat(row["date"]).timetuple().tm_yday for row in rows]
    return {city: [(day, float(row[city])) for day, row in zip(days, rows)]
            for city in COORDINATES}


def day_length(latitude, day):
    declination = math.radians(-23.44 * math.cos(2 * math.pi * (day + 10) / 365))
    cosine = -math.tan(math.radians(latitude)) * math.tan(declination)
    return 24 / math.pi * math.acos(max(-1.0, min(1.0, cosine)))


def accumulated_lai(series, latitude, lai, phenology, published, lai_type):
    """LAI from accumulated degree days, as in SUEWS 2026.6.5 (north of 0 N)."""
    crit_days = 50
    low, high = lai["lai_min"], lai["lai_max"]
    a, b, c, d = published
    gdd_full, sdd_full = phenology["gdd_full"], phenology["sdd_full"]
    value, gdd, sdd = low, 0.0, float(sdd_full)
    out = [value]
    for day, temperature in series[1:]:
        delta = temperature - phenology["base_temperature"]
        cold = delta < 0
        gdd += max(delta, 0.0)
        sdd += min(temperature - phenology["base_temperature_senescence"], 0.0)
        if sdd <= sdd_full and cold:
            gdd = 0.0
        if gdd >= gdd_full:
            gdd = gdd_full
            if sdd < -crit_days:
                gdd = 0.0
        if sdd <= sdd_full:
            sdd = sdd_full
            if gdd > crit_days:
                sdd = 0.0
        if -crit_days > sdd > sdd_full:
            gdd = 0.0
        if crit_days < gdd < gdd_full:
            sdd = 0.0
        if day == 140 or (gdd > crit_days and day < 170):
            sdd = 0.0
        if sdd < -crit_days and day > 170:
            gdd = 0.0

        if 0 < gdd < gdd_full:
            value += value**a * gdd * b
        elif lai_type == 0:
            if sdd_full < sdd < 0:
                value += value**c * sdd * d
        elif day_length(latitude, day) <= 12 and sdd > sdd_full:
            value += value * c * (1 - sdd) * d
        value = max(low, min(high, value))
        out.append(value)
    return out


def increment_lai(series, lai, phenology, exponents, fitted):
    """LAI from daily degree days in fixed seasons (north of 0 N)."""
    low, high = lai["lai_min"], lai["lai_max"]
    base, base_senescence = (phenology["base_temperature"],
                             phenology["base_temperature_senescence"])
    a, c = exponents
    b, d, gdd_base, sdd_base = fitted
    value, gdd, sdd = low, 0.0, 0.0
    out = [value]
    for day, temperature in series[1:]:
        if day in (15, 196):
            gdd = sdd = 0.0
        if 15 <= day < 196:
            step = max(temperature - base, 0.0)
            gdd += step
            if step and gdd >= gdd_base:
                value += value**a * step * b
        else:
            step = min(temperature - base_senescence, 0.0)
            sdd += step
            if step and sdd <= sdd_base:
                value += value**c * step * d
        value = max(low, min(high, value))
        out.append(value)
    return out


class Problem:
    """One published set and the LAI series it has to approximate."""

    def __init__(self, name, temperature):
        self.published, uses = SETS[name]
        surface = name.split("/")[0]
        lai_type = 0 if self.published is ZHENG2023 else 1
        self.exponents = self.published[0], self.published[2]
        self.cases = []
        for city, lai_name, phenology_name in uses:
            lai = load_lai(f"{surface}/{lai_name}")
            phenology = load_lai(f"{surface}/{phenology_name}--phenology")
            series = temperature[city]
            target = accumulated_lai(series, COORDINATES[city][0], lai, phenology,
                                     self.published, lai_type)
            self.cases.append((city, lai, phenology, series, target))

    def misfits(self, fitted):
        """Root-mean-square LAI difference for each case."""
        out = []
        for _, lai, phenology, series, target in self.cases:
            model = increment_lai(series, lai, phenology, self.exponents, fitted)
            squares = [(x - y) ** 2 for x, y in
                       zip(model[SPIN_UP_DAYS:], target[SPIN_UP_DAYS:])]
            out.append(math.sqrt(sum(squares) / len(squares)))
        return out

    def coefficients(self, growth_span, gdd_base, senescence_span, sdd_onset):
        """Turn degree-day spans between the LAI limits into rates."""
        _, lai, _, _, _ = self.cases[0]

        def rate(exponent, span):
            k = 1 - exponent
            return float(f"{(lai['lai_max']**k - lai['lai_min']**k) / (k * span):.3g}")

        return (rate(self.exponents[0], growth_span),
                rate(self.exponents[1], senescence_span),
                gdd_base, -sdd_onset if sdd_onset else 0)

    def fit(self):
        def score(point):
            misfits = self.misfits(self.coefficients(*point))
            return sum(x * x for x in misfits), point

        best = min(score((g, onset, 200, 60)) for g in (60, 150, 300, 450)
                   for onset in (0, 60, 120, 200, 300))
        best = min(score((*best[1][:2], s, onset))
                   for s in (30, 60, 120, 250, 500, 900)
                   for onset in (0, 10, 30, 60, 120, 200, 300))
        for factor, step in ((1.5, 40), (1.25, 20), (1.12, 10), (1.06, 10)):
            for _ in range(2):
                for i in (0, 2):
                    point = best[1]
                    trials = [best]
                    for f in (1 / factor, 1, factor):
                        for shift in (-step, 0, step):
                            new = list(point)
                            new[i] *= f
                            new[i + 1] = max(new[i + 1] + shift, 0)
                            trials.append(score(tuple(new)))
                    best = min(trials)
        return self.coefficients(*best[1])


def stored(name):
    lai = load_lai(f"{name}--lai-power")
    return (lai["lai_power"]["growth_gdd"], lai["lai_power"]["senescence_sdd"],
            lai["gdd_base"], lai["sdd_base"])


def main():
    temperature = load_temperature()
    for name in SETS:
        problem = Problem(name, temperature)
        fitted = stored(name) if "--check" in sys.argv[1:] else problem.fit()
        misfits = ", ".join(f"{case[0]} {misfit:.2f}" for case, misfit
                            in zip(problem.cases, problem.misfits(fitted)))
        print(f"{name}: growth_gdd {fitted[0]}, senescence_sdd {fitted[1]}, "
              f"gdd_base {fitted[2]}, sdd_base {fitted[3]}; RMS LAI: {misfits}")


if __name__ == "__main__":
    main()
