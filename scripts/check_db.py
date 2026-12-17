#!/usr/bin/env python3
"""Integrity checks for the record-format database.

Structural pass (stdlib + PyYAML only):
  - every record/archetype file parses and its `record:`/`archetype:` path
    matches its location on disk
  - required envelope fields are present (schema_version, target, source on
    evidence records)
  - `source:` keys resolve in db/sources.yml, `place:` slugs in db/places.yml
  - every `uses:` reference resolves to an existing record file
  - material references inside construction records resolve
  - schema/families.yml lists every record family the site derives, and
    only those, each with a label

Provenance pass (jsonschema + rfc8785, loaded only by main()):
  - sidecars validate against the Draft 2020-12 schema
  - evidence references, revision fingerprints and derivation graphs resolve
  - attestation envelopes remain offline unless authenticated facts are injected

Classification pass (stdlib + PyYAML):
  - schema/parameter_classification.yml has exactly one entry per
    generalised parameter path carried by db/records, and no other
  - vocabularies and consistency rules hold in it and in
    schema/record_scale.yml, whose keys name existing evidence records

Model pass (--supy, needs supy importable):
  - every evidence record's parameter fragment validates against the supy
    class its `target:` names (wrapped as RefValue with the record's citation,
    exactly as the exporter emits it)
  - every archetype's assembled fragment validates the same way

Exit code 0 = all checks pass.

Usage:
  python scripts/check_db.py            # structural only
  python scripts/check_db.py --supy     # structural + SUEWS configuration validation
"""

from __future__ import annotations

import argparse
from functools import lru_cache
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "db"
URBAN_SETTINGS_FILE = ROOT / "schema" / "urban_settings.yml"
APPLICABLE_SCALES_FILE = ROOT / "schema" / "applicable_scales.yml"
FAMILIES_FILE = ROOT / "schema" / "families.yml"

# Repo-local record targets that have no supy class
LOCAL_TARGETS = {"material", "construction", "typology", "ohm_coefficients"}
PARAMETER_METHODS = {"measured", "fitted", "literature", "calculated", "assumed"}
REPRESENTATIVENESS = {"site", "city", "regional", "generic"}
PARAMETER_PROVENANCE_FIELDS = {
    "source",
    "method",
    "place",
    "representativeness",
    "urban_setting",
    "applicable_scale",
    "source_bounds",
}
DAY_PROFILE_KEYS = frozenset({"working_day", "holiday"})
# Complete set of scalar DayProfile fields in the pinned SuPy 2026.6.5 schema
# (AnthropogenicHeat + CO2Params).
SCALAR_DAY_PROFILE_FIELDS = frozenset({
    "qf0_beu",
    "qf_a",
    "qf_b",
    "qf_c",
    "baset_cooling",
    "baset_heating",
    "ah_min",
    "ah_slope_cooling",
    "ah_slope_heating",
    "popdensdaytime",
    "fcef_v_kgkm",
    "trafficrate",
})
HOURLY_PROFILE_FIELDS = frozenset({
    # SuPy 2026.6.5 HourlyProfile fields (7)
    "ahprof_24hr",
    "humactivity_24hr",
    "popprof_24hr",
    "snow_profile_24hr",
    "traffprof_24hr",
    "wuprofa_24hr",
    "wuprofm_24hr",
    # SuPy 2026.6.5 TenMinuteProfile / setpoint profile fields (5)
    "profile_appliance",
    "profile_flow_hot_water",
    "profile_metabolism",
    "profile_setpoint_temperature_cooling_air",
    "profile_setpoint_temperature_heating_air",
})
HOURLY_SCHEDULE_KEYS = frozenset({"working_day", "holiday", "public_holiday"})
WEEKLY_PROFILE_FIELDS = frozenset({"daywat", "daywatper"})
WEEKDAY_KEYS = frozenset({
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
})
BARE_PARAMETER_CONTAINERS = {"daywat", "daywatper", "working_day", "holiday"}


def is_finite_number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def is_scalar_day_profile(node):
    """Whether ``node`` is a complete scalar DayProfile mapping (working_day and holiday).

    Requires both ``working_day`` and ``holiday`` to be present finite numeric
    scalars so incomplete or non-finite profiles cannot receive a profile-level
    citation while silently acquiring SuPy's asymmetric placeholder defaults.
    Excludes HourlyProfile mappings (hour dictionaries), WeeklyProfile mappings
    (weekday keys), booleans, nulls, NaN/Inf and extra keys.
    """
    if not isinstance(node, dict) or set(node) != DAY_PROFILE_KEYS:
        return False
    return all(is_finite_number(value) for value in node.values())


def _is_indexed_profile_dict(value):
    """Whether ``value`` is a non-empty non-negative integer-keyed profile mapping."""
    if not isinstance(value, dict) or not value:
        return False
    return all(
        (isinstance(hk, int) and not isinstance(hk, bool) and hk >= 0)
        or (isinstance(hk, str) and hk.isascii() and hk.isdigit())
        for hk in value
    )


def is_indexed_day_schedule(node):
    """Whether ``node`` carries an indexed hourly/sub-hourly day schedule."""
    if not isinstance(node, dict) or not node:
        return False
    return any(
        day_key in node and _is_indexed_profile_dict(node[day_key])
        for day_key in DAY_PROFILE_KEYS
    )


def has_non_indexed_day_side(node):
    """Whether ``node`` has a working_day/holiday side that is not an indexed schedule."""
    if not isinstance(node, dict):
        return False
    return any(
        day_key in node and not _is_indexed_profile_dict(node[day_key])
        for day_key in DAY_PROFILE_KEYS
    )


def _contains_scalar_day_profile(node):
    """Whether ``node`` or any descendant contains a scalar DayProfile candidate."""
    if isinstance(node, dict):
        if is_scalar_day_profile_candidate(node):
            return True
        return any(
            k != "ref" and _contains_scalar_day_profile(v)
            for k, v in node.items()
        )
    if isinstance(node, list):
        return any(_contains_scalar_day_profile(item) for item in node)
    return False


def is_valid_hourly_profile_mapping(node, *, allow_partial=False):
    """Whether ``node`` is a valid indexed hourly/sub-hourly schedule mapping."""
    if not isinstance(node, dict) or not node or set(node) == {"value", "ref"}:
        return False
    body = {k: v for k, v in node.items() if k != "ref"}
    if not body or not set(body).issubset(HOURLY_SCHEDULE_KEYS):
        return False
    if not all(_is_indexed_profile_dict(val) for val in body.values()):
        return False
    if not allow_partial and not any(dk in body for dk in DAY_PROFILE_KEYS):
        return False
    return not _contains_scalar_day_profile(node)


def is_valid_weekly_profile_mapping(node):
    """Whether ``node`` is a valid weekday-keyed numeric (or nullable) mapping."""
    if not isinstance(node, dict):
        return False
    body = {k: v for k, v in node.items() if k != "ref"}
    if not body or not set(body).issubset(WEEKDAY_KEYS):
        return False
    return all(v is None or is_finite_number(v) for v in body.values())


def is_scalar_day_profile_candidate(node):
    """Whether ``node`` is a working_day/holiday dict that is not a time-indexed profile.

    Recognises complete, partial, and malformed scalar DayProfile mappings
    (for example ``{"working_day": float("nan"), "holiday": 18.2}``,
    ``{"working_day": "7", "holiday": 18.2}``, or
    ``{"working_day": {"value": 18.2}, "holiday": {"value": 18.2}}``) while
    excluding genuine HourlyProfile and sub-hourly profile dicts (such as
    24-hour or 144-step 10-minute schedules) whose day values are non-empty
    non-negative integer-keyed mappings.
    """
    if not isinstance(node, dict):
        return False
    body = {k: v for k, v in node.items() if k != "ref"}
    if not body or not set(body).issubset(DAY_PROFILE_KEYS):
        return False
    if all(_is_indexed_profile_dict(v) for v in body.values()):
        return False
    return True


def load_urban_settings():
    """Return the controlled intra-urban setting registry."""
    doc = yaml.safe_load(URBAN_SETTINGS_FILE.read_text()) or {}
    return doc.get("urban_settings") or {}


def load_applicable_scales():
    """Return the controlled applicable-scale registry."""
    doc = yaml.safe_load(APPLICABLE_SCALES_FILE.read_text()) or {}
    return doc.get("applicable_scales") or {}


# Surface-record families, matched as "--<family>" in the file name, in the
# order they are tried. "--lai" also matches "--lai-power": LAI and its growth
# coefficients are one coupled family (they are fitted together).
SURFACE_FAMILIES = ("albedo", "emissivity", "anohm", "water-storage",
                    "drainage", "water-state", "snow-lim", "soil",
                    "lai", "phenology", "max-conductance", "porosity",
                    "biogen-co2", "thermal-layers")
# what a surface record matching none of the above falls back to
SURFACE_FALLBACK_FAMILY = "surface"
FAMILY_FIELDS = {"label", "note", "scheme_reference"}


def family_of(path):
    """Derive the parameter family from an entry's path."""
    parts = path.split("/")
    if parts[0] == "records":
        if parts[1] == "surfaces":
            slug = parts[-1]
            for fam in SURFACE_FAMILIES:
                if f"--{fam}" in slug:
                    return fam
            return SURFACE_FALLBACK_FAMILY
        if parts[1] == "profiles":
            return f"profile: {parts[2]}"
        return parts[1]
    return parts[1]  # archetype group


def load_families():
    """Return the family registry document (schema/families.yml)."""
    return yaml.safe_load(FAMILIES_FILE.read_text()) or {}


def derivable_record_families(records):
    """Every family the site can derive for an evidence record: those the
    current record paths produce, plus every surface family family_of can
    return even when no record holds it yet."""
    fams = {family_of(path) for path in records if path.startswith("records/")}
    fams.update(SURFACE_FAMILIES)
    fams.add(SURFACE_FALLBACK_FAMILY)
    return fams


def family_registry_check(records, sources, registry=None):
    """schema/families.yml: complete, derivable, and each entry well formed."""
    doc = load_families() if registry is None else registry
    where = "families.yml"
    errors = []
    families = doc.get("families")
    if not isinstance(families, dict):
        return [f"{where}: no families mapping"]
    derivable = derivable_record_families(records)
    for fam in sorted(derivable - set(families)):
        errors.append(f"{where}: family {fam!r} is derived by the site but "
                      "not listed")
    for fam in sorted(set(families) - derivable):
        errors.append(f"{where}: {fam!r} is not a family the site derives "
                      "for any record")
    for fam, entry in families.items():
        prefix = f"{where}: {fam}"
        if not isinstance(entry, dict):
            errors.append(f"{prefix} must be a mapping")
            continue
        unknown = sorted(set(entry) - FAMILY_FIELDS)
        if unknown:
            errors.append(f"{prefix} has unknown fields {unknown}")
        if not isinstance(entry.get("label"), str) or not entry["label"].strip():
            errors.append(f"{prefix} needs a non-empty label")
        if "note" in entry and (not isinstance(entry["note"], str)
                                or not entry["note"].strip()):
            errors.append(f"{prefix} note must be non-empty text")
        if "scheme_reference" in entry:
            ref = entry["scheme_reference"]
            if not isinstance(ref, str) or ref not in sources:
                errors.append(f"{prefix} scheme_reference {ref!r} not in "
                              "sources.yml")
            elif ref == "unreferenced":
                errors.append(f"{prefix} scheme_reference cannot be "
                              "'unreferenced'")
    return errors


def _numeric_key_norm(key):
    """Return the shared integer identity for Python-equal or digit-string keys."""
    if isinstance(key, bool):
        return int(key)
    if isinstance(key, int):
        return key
    if isinstance(key, float) and math.isfinite(key) and key.is_integer():
        return int(key)
    if isinstance(key, str) and key.isascii() and key.isdigit():
        return int(key)
    return None


def colliding_numeric_keys(mapping):
    """Return the first ``(existing, colliding)`` key pair sharing one int value, or None."""
    seen = {}
    for key in mapping:
        norm = _numeric_key_norm(key)
        if norm is None:
            continue
        if norm in seen:
            return seen[norm], key
        seen[norm] = key
    return None


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that refuses duplicate and unhashable mapping keys.

    Plain safe_load keeps the last of two identical keys silently, which
    would let a record or registry carry two entries for one key unnoticed
    (for example unquoted ``1`` and ``01``).
    """


def _validate_mapping_node(loader, node, deep=False):
    """Validate explicit keys and merged mapping nodes for duplicates/numeric collisions.

    Memoises each validated ``MappingNode`` on ``loader`` before PyYAML's
    in-place ``flatten_mapping`` runs so reused merged anchors (``&e``) are
    not re-scanned after flattening. Cross-checks explicit and merged numeric
    keys in both orderings so aliases (``1`` vs ``01`` or ``"01"``) are
    refused while exact same-key overrides remain allowed.
    """
    cache = getattr(loader, "_validated_mapping_nodes", None)
    if cache is None:
        cache = {}
        loader._validated_mapping_nodes = cache
    in_progress = getattr(loader, "_validating_mapping_nodes", None)
    if in_progress is None:
        in_progress = set()
        loader._validating_mapping_nodes = in_progress
    node_id = id(node)
    if node_id in cache:
        return cache[node_id]
    if node_id in in_progress:
        raise yaml.constructor.ConstructorError(
            None,
            None,
            "recursive YAML merge cycle",
            node.start_mark,
        )

    in_progress.add(node_id)
    try:
        seen = set()
        seen_merge = False
        seen_numeric = {}
        merged_numeric = {}
        for key_node, value_node in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                if seen_merge:
                    raise yaml.constructor.ConstructorError(
                        None,
                        None,
                        "duplicate merge key '<<'",
                        key_node.start_mark,
                    )
                seen_merge = True
                merge_nodes = (
                    [value_node]
                    if isinstance(value_node, yaml.MappingNode)
                    else list(value_node.value)
                    if isinstance(value_node, yaml.SequenceNode)
                    else []
                )
                for subnode in merge_nodes:
                    if isinstance(subnode, yaml.MappingNode):
                        sub_numeric = _validate_mapping_node(loader, subnode, deep=deep)
                        for norm, token in sub_numeric.items():
                            if norm in merged_numeric and merged_numeric[norm] != token:
                                raise yaml.constructor.ConstructorError(
                                    None,
                                    None,
                                    f"colliding numeric keys {merged_numeric[norm][1]!r} "
                                    f"and {token[1]!r}",
                                    subnode.start_mark,
                                )
                            merged_numeric[norm] = token
                continue
            key = loader.construct_object(key_node, deep=deep)
            try:
                duplicate = key in seen
            except TypeError:
                raise yaml.constructor.ConstructorError(
                    None, None, f"unhashable key of type {type(key).__name__}",
                    key_node.start_mark) from None
            if duplicate:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark)
            seen.add(key)
            norm = _numeric_key_norm(key)
            if norm is not None:
                raw_token = (
                    type(key),
                    key_node.value if isinstance(key_node, yaml.ScalarNode) else repr(key),
                )
                if norm in seen_numeric:
                    raise yaml.constructor.ConstructorError(
                        None,
                        None,
                        f"colliding numeric keys {seen_numeric[norm][1]!r} and {raw_token[1]!r}",
                        key_node.start_mark,
                    )
                seen_numeric[norm] = raw_token
        for norm, explicit_token in seen_numeric.items():
            if norm in merged_numeric and merged_numeric[norm] != explicit_token:
                raise yaml.constructor.ConstructorError(
                    None,
                    None,
                    f"colliding numeric keys {merged_numeric[norm][1]!r} "
                    f"and {explicit_token[1]!r}",
                    node.start_mark,
                )
        combined = dict(merged_numeric)
        combined.update(seen_numeric)
        cache[node_id] = combined
        return combined
    finally:
        in_progress.discard(node_id)


def _construct_unique_mapping(loader, node, deep=False):
    _validate_mapping_node(loader, node, deep=deep)
    mapping = yaml.SafeLoader.construct_mapping(loader, node, deep=deep)
    collision = colliding_numeric_keys(mapping)
    if collision is not None:
        raise yaml.constructor.ConstructorError(
            None,
            None,
            f"colliding numeric keys {collision[0]!r} and {collision[1]!r}",
            node.start_mark,
        )
    return mapping


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)


def _load_yaml_file(fp):
    """Parse a YAML file with ``_UniqueKeyLoader``, retaining its filename on errors."""
    with fp.open(encoding="utf-8") as fh:
        return yaml.load(fh, Loader=_UniqueKeyLoader)


def load_all():
    records = {}
    for sub in ("records", "archetypes"):
        base = DB / sub
        if not base.exists():
            continue
        for fp in sorted(base.rglob("*.yml")):
            rel = fp.relative_to(DB).with_suffix("")
            records[str(rel)] = _load_yaml_file(fp)
    sources = _load_yaml_file(DB / "sources.yml")["sources"]
    places = _load_yaml_file(DB / "places.yml")["places"]
    return records, sources, places


def iter_uses(uses):
    """Yield every record reference inside a `uses:` block."""
    for v in uses.values():
        if isinstance(v, dict):
            yield from iter_uses(v)
        elif isinstance(v, str):
            yield v


def scalar_day_profile_paths(rec):
    """Return dotted paths of exportable scalar DayProfiles mapped to active day keys."""
    profiles = {}

    def visit(node, path="", bare=False):
        if isinstance(node, dict):
            if not bare and path and is_scalar_day_profile(node):
                profiles[f"parameters.{path}"] = tuple(
                    key for key, value in node.items() if is_finite_number(value)
                )
                return
            for key, value in node.items():
                child = f"{path}.{key}" if path else str(key)
                is_top_context = not path and key == "context"
                visit(
                    value,
                    child,
                    bare or key in BARE_PARAMETER_CONTAINERS or is_top_context,
                )

    visit(rec.get("parameters", {}))
    return profiles


def bare_parameter_paths(rec):
    """Return bare container paths mapped to their active leaf paths outside context."""
    containers = {}

    def leaf_paths(node, prefix):
        if isinstance(node, dict):
            result = []
            for key, value in node.items():
                result.extend(leaf_paths(value, f"{prefix}.{key}"))
            return tuple(result)
        if isinstance(node, list):
            result = []
            for idx, item in enumerate(node):
                result.extend(leaf_paths(item, f"{prefix}.{idx}"))
            return tuple(result)
        return (prefix,)

    def visit(node, path="", in_top_context=False):
        if isinstance(node, dict):
            if not in_top_context and path and is_scalar_day_profile(node):
                return
            for key, value in node.items():
                child = f"{path}.{key}" if path else str(key)
                child_top_context = in_top_context or (not path and key == "context")
                if child_top_context:
                    continue
                if key in BARE_PARAMETER_CONTAINERS:
                    full = f"parameters.{child}"
                    containers[full] = leaf_paths(value, full)
                    continue
                visit(value, child, child_top_context)
        elif isinstance(node, list) and not in_top_context:
            for idx, item in enumerate(node):
                visit(item, f"{path}.{idx}" if path else str(idx), in_top_context)

    visit(rec.get("parameters", {}))
    return containers


def export_ref_leaf_paths(rec, *, include_list_leaves=False):
    """Return exact parameter paths that carry an exported citation ref.

    Includes numeric scalars and numeric lists (wrapped as RefValue dicts) as
    well as scalar DayProfile mappings (which export a sibling profile-level
    ``ref`` while keeping their ``working_day``/``holiday`` numbers bare).
    Pass ``include_list_leaves=True`` for full coverage auditing (matching
    ``wrap_ref`` inside lists of mappings such as ``layers: [{thickness: 0.1}]``)
    without opening list-indexed ``parameter_provenance`` override paths that
    are outside the ``source_bounds`` and construction-table display contract.
    """
    paths = set()

    def visit(node, path="", bare=False):
        if isinstance(node, dict):
            if not bare and path and is_scalar_day_profile(node):
                paths.add(f"parameters.{path}")
                return
            for key, value in node.items():
                child = f"{path}.{key}" if path else str(key)
                is_top_context = not path and key == "context"
                visit(
                    value,
                    child,
                    bare or key in BARE_PARAMETER_CONTAINERS or is_top_context,
                )
            return
        if isinstance(node, list):
            if all(
                value is None or isinstance(value, (int, float)) for value in node
            ):
                if not bare:
                    paths.add(f"parameters.{path}")
                return
            if include_list_leaves:
                for idx, value in enumerate(node):
                    visit(value, f"{path}.{idx}" if path else str(idx), bare)
            return
        if not bare and node is not None and not isinstance(node, (str, bool)):
            paths.add(f"parameters.{path}")

    visit(rec.get("parameters", {}))
    return paths


def _all_scalar_day_profile_paths(rec):
    """Find all scalar DayProfile paths (including inside bare containers) under parameters."""
    found = []

    def visit(node, prefix="", in_top_context=False):
        if isinstance(node, dict):
            if (
                prefix
                and not in_top_context
                and is_scalar_day_profile_candidate(node)
            ):
                found.append(f"parameters.{prefix}")
                return
            for key, value in node.items():
                if key == "ref":
                    continue
                child = f"{prefix}.{key}" if prefix else str(key)
                child_top_context = in_top_context or (not prefix and key == "context")
                if not child_top_context and key in SCALAR_DAY_PROFILE_FIELDS:
                    found.append(f"parameters.{child}")
                    continue
                visit(value, child, child_top_context)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                visit(item, f"{prefix}.{idx}" if prefix else str(idx), in_top_context)

    visit(rec.get("parameters", {}))
    return found


def parameter_structure_errors(path, rec):
    """Validate canonical parameter shapes for embedded citations and scalar DayProfiles."""
    errors = []
    raw_params = rec.get("parameters", {})
    if not isinstance(raw_params, dict):
        errors.append(
            f"{path}: parameters must be a mapping, got {type(raw_params).__name__}"
        )
        return errors
    non_context = {k: v for k, v in raw_params.items() if k != "context"}
    if is_scalar_day_profile_candidate(non_context):
        errors.append(
            f"{path}: parameters cannot place a scalar DayProfile "
            "directly at root"
        )
    target = rec.get("target")
    if isinstance(target, str) and target.startswith("profile."):
        if has_non_indexed_day_side(non_context):
            errors.append(
                f"{path}: hourly profile target {target!r} cannot carry "
                "non-indexed day values"
            )
        dp_paths = _all_scalar_day_profile_paths(rec)
        if dp_paths:
            errors.append(
                f"{path}: hourly profile target {target!r} cannot carry "
                f"scalar DayProfile fields: {sorted(dp_paths)}"
            )
        if non_context and not dp_paths and not has_non_indexed_day_side(non_context):
            if not is_valid_hourly_profile_mapping(non_context):
                errors.append(
                    f"{path}: hourly profile target {target!r} must be a valid "
                    "indexed day schedule mapping"
                )
    elif is_indexed_day_schedule(non_context) and not is_valid_hourly_profile_mapping(
        non_context
    ):
        errors.append(
            f"{path}: parameters is an hourly profile and must be a valid "
            "indexed day schedule mapping"
        )

    def visit(
        node,
        prefix="",
        in_top_context=False,
        in_list=False,
        reported_day_profile=False,
    ):
        if isinstance(node, dict):
            collision = colliding_numeric_keys(node)
            if collision is not None:
                where = f"parameters.{prefix}" if prefix else "parameters"
                errors.append(
                    f"{path}: {where} has colliding numeric keys "
                    f"{collision[0]!r} and {collision[1]!r}"
                )
            if "ref" in node:
                where = f"parameters.{prefix}" if prefix else "parameters"
                errors.append(
                    f"{path}: {where} cannot embed citation metadata ('ref')"
                )
            if (
                prefix
                and not in_top_context
                and not reported_day_profile
                and is_scalar_day_profile_candidate(node)
            ):
                where = f"parameters.{prefix}"
                if in_list:
                    errors.append(
                        f"{path}: {where} cannot place a scalar DayProfile inside a list"
                    )
                elif not is_scalar_day_profile(node):
                    errors.append(
                        f"{path}: {where} must be a complete "
                        "scalar DayProfile ({working_day, holiday})"
                    )
            elif (
                prefix
                and not in_top_context
                and not reported_day_profile
                and is_indexed_day_schedule(node)
                and not is_valid_hourly_profile_mapping(node)
            ):
                errors.append(
                    f"{path}: parameters.{prefix} is an hourly profile and "
                    "must be a valid indexed day schedule mapping"
                )
            for key, value in node.items():
                if key == "ref":
                    continue
                child = f"{prefix}.{key}" if prefix else str(key)
                child_top_context = in_top_context or (not prefix and key == "context")
                if not in_top_context and isinstance(key, str) and (
                    not key or "." in key
                ):
                    errors.append(
                        f"{path}: parameters.{child} contains an empty or '.' "
                        "parameter key"
                    )
                    continue
                if not in_top_context and key == "legacy":
                    errors.append(
                        f"{path}: parameters.{child} cannot carry 'legacy' "
                        "(place legacy values under top-level 'legacy:' instead)"
                    )
                    continue
                if (
                    not child_top_context
                    and key in HOURLY_PROFILE_FIELDS
                    and not is_valid_hourly_profile_mapping(value)
                ):
                    errors.append(
                        f"{path}: parameters.{child} is an hourly profile field "
                        "and must be an indexed day schedule mapping"
                    )
                    if isinstance(value, (dict, list)):
                        visit(
                            value,
                            child,
                            child_top_context,
                            in_list=in_list,
                            reported_day_profile=True,
                        )
                    continue
                if (
                    not child_top_context
                    and key in WEEKLY_PROFILE_FIELDS
                    and not is_valid_weekly_profile_mapping(value)
                ):
                    errors.append(
                        f"{path}: parameters.{child} is a weekly profile field "
                        "and must be a weekday-keyed mapping"
                    )
                    if isinstance(value, (dict, list)):
                        visit(
                            value,
                            child,
                            child_top_context,
                            in_list=in_list,
                            reported_day_profile=True,
                        )
                    continue
                if not child_top_context and key in SCALAR_DAY_PROFILE_FIELDS:
                    if in_list:
                        errors.append(
                            f"{path}: parameters.{child} cannot place a scalar "
                            "DayProfile inside a list"
                        )
                        if isinstance(value, (dict, list)):
                            visit(
                                value,
                                child,
                                child_top_context,
                                in_list=True,
                                reported_day_profile=True,
                            )
                        continue
                    if not is_scalar_day_profile(value):
                        errors.append(
                            f"{path}: parameters.{child} must be a complete "
                            "scalar DayProfile ({working_day, holiday})"
                        )
                        if isinstance(value, (dict, list)):
                            visit(
                                value,
                                child,
                                child_top_context,
                                in_list=in_list,
                                reported_day_profile=True,
                            )
                        continue
                visit(value, child, child_top_context, in_list=in_list)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                visit(
                    item,
                    f"{prefix}.{idx}" if prefix else str(idx),
                    in_top_context,
                    in_list=True,
                )

    visit(rec.get("parameters", {}))
    return errors


@lru_cache(maxsize=1)
def _cached_urban_settings():
    return load_urban_settings()


@lru_cache(maxsize=1)
def _cached_applicable_scales():
    return load_applicable_scales()


def parameter_provenance_shape_errors(
    path,
    rec,
    sources=None,
    places=None,
    urban_settings=None,
    applicable_scales=None,
):
    """Validate canonical per-leaf override targets, fields, vocabularies, and source_bounds.

    Shared by structural checking, direct fragment export, and provenance
    alignment/sign-off checks so archetype overrides, day-leaf overrides,
    invalid controlled-vocabulary values, unregistered override sources/places
    (when registries are supplied), and profile-level ``source_bounds`` are
    rejected consistently everywhere.
    """
    is_archetype = "archetype" in rec or (
        isinstance(path, str) and path.startswith("archetypes/")
    )
    if is_archetype:
        if "parameter_provenance" in rec:
            return [
                f"{path}: parameter_provenance is allowed only on evidence records"
            ]
        return []
    if "parameter_provenance" not in rec:
        return []
    overrides = rec["parameter_provenance"]
    if not isinstance(overrides, dict) or not overrides:
        return [f"{path}: parameter_provenance must be a non-empty mapping"]

    if urban_settings is None:
        urban_settings = _cached_urban_settings()
    if applicable_scales is None:
        applicable_scales = _cached_applicable_scales()

    errors = []
    exportable_paths = export_ref_leaf_paths(rec)
    string_fields = (
        "source",
        "method",
        "place",
        "representativeness",
        "urban_setting",
        "applicable_scale",
    )
    for parameter_path, override in overrides.items():
        prefix = f"{path}: parameter_provenance {parameter_path!r}"
        if parameter_path not in exportable_paths:
            errors.append(f"{prefix} is not an exportable parameter leaf")
            continue
        if not isinstance(override, dict) or not override:
            errors.append(f"{prefix} must be a non-empty mapping")
            continue
        unknown = sorted(set(override) - PARAMETER_PROVENANCE_FIELDS, key=str)
        if unknown:
            errors.append(f"{prefix} has unknown fields {unknown}")
        null_fields = sorted(
            (key for key, value in override.items() if value is None), key=str
        )
        if null_fields:
            errors.append(f"{prefix} has null fields {null_fields}")
        for field in string_fields:
            val = override.get(field)
            if val is not None and not isinstance(val, str):
                errors.append(f"{prefix} {field} must be a string")
        if sources is not None:
            source = override.get("source")
            if isinstance(source, str) and source not in sources:
                errors.append(f"{prefix} source {source!r} not in sources.yml")
        method = override.get("method")
        if isinstance(method, str) and method not in PARAMETER_METHODS:
            errors.append(f"{prefix} has invalid method {method!r}")
        if places is not None:
            place = override.get("place")
            if isinstance(place, str) and place not in places:
                errors.append(f"{prefix} place {place!r} not in places.yml")
        representativeness = override.get("representativeness")
        if (
            isinstance(representativeness, str)
            and representativeness not in REPRESENTATIVENESS
        ):
            errors.append(
                f"{prefix} has invalid representativeness "
                f"{representativeness!r}"
            )
        urban_setting = override.get("urban_setting")
        if isinstance(urban_setting, str) and urban_setting not in urban_settings:
            errors.append(f"{prefix} has invalid urban_setting {urban_setting!r}")
        applicable_scale = override.get("applicable_scale")
        if (
            isinstance(applicable_scale, str)
            and applicable_scale not in applicable_scales
        ):
            errors.append(
                f"{prefix} has invalid applicable_scale {applicable_scale!r}"
            )
        bounds = override.get("source_bounds")
        if bounds is not None:
            if not isinstance(bounds, dict):
                errors.append(f"{prefix} source_bounds must be a mapping")
                continue
            expected = {"minimum", "maximum", "active_role"}
            if set(bounds) != expected:
                errors.append(
                    f"{prefix} source_bounds must contain exactly "
                    "minimum, maximum and active_role"
                )
                continue
            minimum = bounds["minimum"]
            maximum = bounds["maximum"]
            active_role = bounds["active_role"]
            if not is_finite_number(minimum) or not is_finite_number(maximum):
                errors.append(
                    f"{prefix} source_bounds minimum and maximum must be finite numbers"
                )
                continue
            if minimum > maximum:
                errors.append(f"{prefix} source_bounds minimum exceeds maximum")
                continue
            if not isinstance(active_role, str) or active_role not in {
                "minimum",
                "maximum",
                "within",
            }:
                errors.append(
                    f"{prefix} source_bounds active_role must be minimum, maximum or within"
                )
                continue
            node = rec.get("parameters", {})
            for part in parameter_path.removeprefix("parameters.").split("."):
                node = node.get(part) if isinstance(node, dict) else None
            if not is_finite_number(node):
                errors.append(f"{prefix} source_bounds require a numeric scalar leaf")
            elif not minimum <= node <= maximum:
                errors.append(f"{prefix} active value lies outside source_bounds")
            elif active_role == "minimum" and node != minimum:
                errors.append(
                    f"{prefix} active value is not the source_bounds minimum"
                )
            elif active_role == "maximum" and node != maximum:
                errors.append(
                    f"{prefix} active value is not the source_bounds maximum"
                )
            elif active_role == "within" and not minimum < node < maximum:
                errors.append(
                    f"{prefix} active value is not within source_bounds"
                )
    return errors


def parameter_provenance_errors(path, rec, sources, places, urban_settings,
                                applicable_scales):
    """Validate canonical per-leaf provenance overrides."""
    return parameter_provenance_shape_errors(
        path,
        rec,
        sources=sources,
        places=places,
        urban_settings=urban_settings,
        applicable_scales=applicable_scales,
    )


def structural_check(records, sources, places):
    errors = []
    urban_settings = load_urban_settings()
    applicable_scales = load_applicable_scales()
    for path, rec in records.items():
        kind = "record" if path.startswith("records/") else "archetype"
        declared = rec.get("record") or rec.get("archetype")
        if declared != path:
            errors.append(f"{path}: declared path {declared!r} != file location")
        if not rec.get("schema_version"):
            errors.append(f"{path}: missing schema_version")
        if not rec.get("target"):
            errors.append(f"{path}: missing target")
        if kind == "record":
            src = rec.get("source")
            if src is None:
                errors.append(f"{path}: missing source")
            elif src not in sources:
                errors.append(f"{path}: source {src!r} not in sources.yml")
        else:
            src = rec.get("source")
            if src is not None and src not in sources:
                errors.append(f"{path}: source {src!r} not in sources.yml")
        place = rec.get("place")
        if place is not None and place not in places:
            errors.append(f"{path}: place {place!r} not in places.yml")
        urban_setting = rec.get("urban_setting")
        if urban_setting is not None and urban_setting not in urban_settings:
            errors.append(
                f"{path}: urban_setting {urban_setting!r} not in "
                "schema/urban_settings.yml"
            )
        applicable_scale = rec.get("applicable_scale")
        if (
            applicable_scale is not None
            and applicable_scale not in applicable_scales
        ):
            errors.append(
                f"{path}: applicable_scale {applicable_scale!r} not in "
                "schema/applicable_scales.yml"
            )
        errors += parameter_structure_errors(path, rec)
        if kind == "record":
            errors += parameter_provenance_errors(
                path,
                rec,
                sources,
                places,
                urban_settings,
                applicable_scales,
            )
        elif "parameter_provenance" in rec:
            errors.append(
                f"{path}: parameter_provenance is allowed only on evidence records"
            )
        for ref in iter_uses(rec.get("uses", {})):
            if ref not in records:
                errors.append(f"{path}: uses unresolved reference {ref!r}")
        if rec.get("target") == "construction":
            params_map = rec.get("parameters", {})
            if isinstance(params_map, dict):
                for side in ("roof", "wall"):
                    if side not in params_map:
                        continue
                    layers = params_map[side]
                    if not isinstance(layers, list):
                        errors.append(
                            f"{path}: parameters.{side} must be a list of layers, "
                            f"got {type(layers).__name__}"
                        )
                        continue
                    for idx, layer in enumerate(layers):
                        if not isinstance(layer, dict):
                            errors.append(
                                f"{path}: parameters.{side}[{idx}] must be a mapping, "
                                f"got {type(layer).__name__}"
                            )
                            continue
                        mat = layer.get("material")
                        if isinstance(mat, str) and mat not in records:
                            errors.append(f"{path}: material ref {mat!r} unresolved")
        region_ref = rec.get("region_ref")
        if isinstance(region_ref, str) and region_ref.startswith("archetypes/"):
            if region_ref not in records:
                errors.append(f"{path}: region_ref {region_ref!r} unresolved")
    errors += image_check(records)
    return errors


IMAGE_FIELDS = ("file", "origin_url", "description_page", "credit",
                "licence", "licence_url", "sha256", "bytes", "width", "height")


def image_check(records):
    """db/images.yml: every shown photograph carries its attribution.

    The photographs the site publishes are released under licences that
    require attribution wherever the image appears, so an entry without a
    credit and a licence is an error rather than a warning: the site renders
    an image only if it is listed here, and a listing without attribution
    would be exactly the thing the licence forbids.

    A typology that carries a `url` but whose licence could not be
    established from its source belongs under `unresolved`, saying why and
    what would settle it. Requiring every such record to appear in one
    section or the other keeps an omission deliberate rather than silent.

    Offline by design: this checks the manifest against the records, never
    the network. Whether the release actually holds the assets is settled at
    build time, where a mismatch stops the site being published.
    """
    errors = []
    manifest_file = DB / "images.yml"
    if not manifest_file.exists():
        return errors
    doc = yaml.safe_load(manifest_file.read_text()) or {}
    images = doc.get("images") or {}
    unresolved = doc.get("unresolved") or {}
    if not doc.get("release"):
        errors.append("images.yml: no release named for the image assets")

    seen_files = {}
    for path, entry in images.items():
        if path not in records:
            errors.append(f"images.yml: {path!r} is not a record")
            continue
        if not path.startswith("archetypes/typologies/"):
            errors.append(f"images.yml: {path!r} is not a typology")
        missing = [f for f in IMAGE_FIELDS if not entry.get(f)]
        if missing:
            errors.append(f"images.yml: {path}: missing {', '.join(missing)}")
        name = entry.get("file")
        if name in seen_files:
            errors.append(f"images.yml: {path}: file {name!r} already used by "
                          f"{seen_files[name]}")
        elif name:
            seen_files[name] = path

    for path, entry in unresolved.items():
        if path not in records:
            errors.append(f"images.yml: unresolved {path!r} is not a record")
        if path in images:
            errors.append(f"images.yml: {path} is both shown and unresolved")
        for field in ("reason", "what_would_settle_it"):
            if not entry.get(field):
                errors.append(f"images.yml: unresolved {path}: missing {field}")

    for path, rec in records.items():
        if not path.startswith("archetypes/typologies/"):
            continue
        if rec.get("url") and path not in images and path not in unresolved:
            errors.append(f"{path}: carries a url but images.yml neither "
                          "publishes it nor records why it cannot be")
    return errors


# ---------------- SUEWS configuration validation via SuPy ----------------


def wrap_ref(params, ref_info, ref_overrides=None):
    """Attach export citation refs to each citation-bearing parameter.

    Numeric scalars and numeric lists wrap as ``{value, ref}`` RefValue dicts
    (a list of scalars wraps as one RefValue holding the whole list, such as
    ``thermal_layers.dz``). Scalar DayProfile mappings (``{working_day,
    holiday}``) keep their day numbers bare and receive a sibling
    profile-level ``ref``. WeeklyProfile day fields (``daywat``/``daywatper``),
    standard ``working_day``/``holiday`` HourlyProfile hour dictionaries, and
    strings/booleans stay bare (extra profile keys outside those containers,
    such as ``public_holiday``, follow standard leaf wrapping).
    """
    ref_overrides = ref_overrides or {}

    def copy_ref(ref):
        return dict(ref) if isinstance(ref, dict) else ref

    def wrap(node, path="", bare=False, in_list=False, in_top_context=False):
        if isinstance(node, dict):
            collision = colliding_numeric_keys(node)
            if collision is not None:
                where = f"parameters.{path}" if path else "parameters"
                raise ValueError(
                    f"{where} has colliding numeric keys "
                    f"{collision[0]!r} and {collision[1]!r}"
                )
            if "ref" in node:
                where = f"parameters.{path}" if path else "parameters"
                raise ValueError(
                    f"embedded citation metadata 'ref' is not allowed at {where!r}"
                )
            if (
                not bare
                and not in_top_context
                and is_indexed_day_schedule(node)
                and not is_valid_hourly_profile_mapping(node)
            ):
                where = f"parameters.{path}" if path else "parameters"
                raise ValueError(
                    f"hourly profile at {where!r} must be a valid indexed "
                    "day schedule mapping"
                )
            if not bare and is_scalar_day_profile_candidate(node):
                where = f"parameters.{path}" if path else "parameters"
                if in_list:
                    raise ValueError(
                        f"scalar DayProfile is not supported inside a list at {where!r}"
                    )
                if not is_scalar_day_profile(node):
                    raise ValueError(
                        f"invalid scalar DayProfile at {where!r}: "
                        "expected finite numeric working_day and holiday"
                    )
                if not path:
                    raise ValueError(
                        "invalid scalar DayProfile at 'parameters': "
                        "scalar DayProfile must live under a named parameter field"
                    )
                effective_ref = ref_overrides.get(f"parameters.{path}", ref_info)
                wrapped = dict(node)
                wrapped["ref"] = copy_ref(effective_ref)
                return wrapped
            result = {}
            for k, v in node.items():
                child = f"{path}.{k}" if path else str(k)
                child_top_context = in_top_context or (not path and k == "context")
                child_bare = bare or k in BARE_PARAMETER_CONTAINERS or child_top_context
                if not in_top_context and isinstance(k, str) and (
                    not k or "." in k
                ):
                    raise ValueError(
                        f"parameter key {k!r} at {'parameters.' + child!r} "
                        "cannot be empty or contain '.'"
                    )
                if not in_top_context and k == "legacy":
                    raise ValueError(
                        f"parameters.{child} cannot carry 'legacy' "
                        "(place legacy values under top-level 'legacy:' instead)"
                    )
                if isinstance(v, dict) and "ref" in v:
                    raise ValueError(
                        "embedded citation metadata 'ref' is not allowed at "
                        f"{'parameters.' + child!r}"
                    )
                if not bare and not child_top_context and k in HOURLY_PROFILE_FIELDS:
                    if not is_valid_hourly_profile_mapping(v):
                        raise ValueError(
                            f"hourly profile field {'parameters.' + child!r} "
                            "must be an indexed day schedule mapping"
                        )
                if not bare and not child_top_context and k in WEEKLY_PROFILE_FIELDS:
                    if not is_valid_weekly_profile_mapping(v):
                        raise ValueError(
                            f"weekly profile field {'parameters.' + child!r} "
                            "must be a weekday-keyed mapping"
                        )
                if not bare and not child_top_context and k in SCALAR_DAY_PROFILE_FIELDS:
                    if in_list:
                        raise ValueError(
                            "scalar DayProfile is not supported inside a list at "
                            f"{'parameters.' + child!r}"
                        )
                    if not is_scalar_day_profile(v):
                        raise ValueError(
                            f"invalid scalar DayProfile at {'parameters.' + child!r}: "
                            "expected finite numeric working_day and holiday"
                        )
                result[k] = wrap(
                    v,
                    child,
                    child_bare,
                    in_list=in_list,
                    in_top_context=child_top_context,
                )
            return result
        if isinstance(node, list):
            if all(v is None or isinstance(v, (int, float)) for v in node):
                effective_ref = (
                    ref_info
                    if in_list
                    else ref_overrides.get(f"parameters.{path}", ref_info)
                )
                copied = list(node)
                return copied if bare else {"value": copied, "ref": copy_ref(effective_ref)}
            return [
                wrap(
                    v,
                    f"{path}.{i}" if path else str(i),
                    bare,
                    in_list=True,
                    in_top_context=in_top_context,
                )
                for i, v in enumerate(node)
            ]
        if bare or node is None or isinstance(node, (str, bool)):
            return node
        effective_ref = (
            ref_info if in_list else ref_overrides.get(f"parameters.{path}", ref_info)
        )
        return {"value": node, "ref": copy_ref(effective_ref)}

    return wrap(params)


def reference_info(rec, sources, override=None):
    """Build one export citation from the record envelope plus an override."""
    metadata = {
        key: rec.get(key)
        for key in (
            "source",
            "place",
            "representativeness",
            "urban_setting",
            "applicable_scale",
        )
    }
    metadata.update(override or {})
    src_key = metadata.get("source")
    src = sources.get(src_key, {}) if src_key else {}
    desc_bits = []
    if metadata.get("place"):
        desc_bits.append(metadata["place"])
    if metadata.get("urban_setting"):
        desc_bits.append(metadata["urban_setting"])
    if metadata.get("representativeness"):
        desc_bits.append(metadata["representativeness"])
    if metadata.get("applicable_scale"):
        desc_bits.append(metadata["applicable_scale"])
    bounds = metadata.get("source_bounds")
    if isinstance(bounds, dict):
        desc_bits.append(
            f"source bounds {bounds.get('minimum')}–{bounds.get('maximum')} "
            f"(active: {bounds.get('active_role')})"
        )
    return {
        "ID": src_key,
        "DOI": src.get("doi"),
        "desc": ", ".join(desc_bits) or None,
    }


def suews_configuration_fragment(rec, sources, places=None):
    """Build the SUEWS configuration fragment emitted for a record."""
    entry_label = rec.get("record") or rec.get("archetype") or "<entry>"
    struct_errors = parameter_structure_errors(entry_label, rec)
    rec_source = rec.get("source")
    if rec_source is not None and (
        not isinstance(rec_source, str) or rec_source not in sources
    ):
        struct_errors.append(f"{entry_label}: source {rec_source!r} not in sources.yml")
    if places is not None:
        rec_place = rec.get("place")
        if rec_place is not None and (
            not isinstance(rec_place, str) or rec_place not in places
        ):
            struct_errors.append(f"{entry_label}: place {rec_place!r} not in places.yml")
    struct_errors.extend(
        parameter_provenance_shape_errors(
            entry_label, rec, sources=sources, places=places
        )
    )
    if struct_errors:
        raise ValueError("; ".join(struct_errors))
    ref_info = reference_info(rec, sources)
    ref_overrides = {
        path: reference_info(rec, sources, override)
        for path, override in (rec.get("parameter_provenance") or {}).items()
    }
    raw_params = rec.get("parameters", {})
    params = {k: v for k, v in raw_params.items() if k != "context"}
    return wrap_ref(params, ref_info, ref_overrides)


def supy_check(records, sources, places=None):
    from supy.data_model.core import human_activity, hydro, ohm, profile, site, surface

    class_for = {
        "land_cover.paved": surface.PavedProperties,
        "land_cover.bldgs": surface.BldgsProperties,
        "land_cover.bsoil": surface.BsoilProperties,
        "land_cover.water": surface.WaterProperties,
        "land_cover.evetr": site.EvetrProperties,
        "land_cover.dectr": site.DectrProperties,
        "land_cover.grass": site.GrassProperties,
        "land_cover.common": surface.SurfaceProperties,
        "snow": site.SnowParams,
        "conductance": site.Conductance,
        "irrigation": human_activity.IrrigationParams,
        "anthropogenic_emissions": human_activity.AnthropogenicEmissions,
        "ohm_coefficients": ohm.OHMCoefficients,
    }
    errors = []
    n_checked = 0
    for path, rec in records.items():
        target = rec.get("target")
        if target in ("site", "typology", "material", "construction"):
            continue
        params = rec.get("parameters", {})
        has_record_legacy = isinstance(rec.get("legacy"), dict) and bool(rec["legacy"])
        if (
            isinstance(params, dict)
            and not params
            and not (isinstance(target, str) and target.startswith("profile."))
        ):
            continue
        try:
            if not isinstance(params, dict):
                raise ValueError(
                    f"parameters must be a mapping, got {type(params).__name__}"
                )
            if target.startswith("profile."):
                cls = profile.HourlyProfile
                if not params:
                    if has_record_legacy:
                        continue  # placeholder rows live entirely under record-level legacy
                    raise ValueError(
                        "hourly profile target has empty parameters without legacy data"
                    )
                dp_paths = _all_scalar_day_profile_paths(rec)
                if dp_paths:
                    raise ValueError(
                        "hourly profile target cannot carry scalar DayProfile "
                        f"fields: {sorted(dp_paths)}"
                    )
                full_frag = suews_configuration_fragment(rec, sources, places=places)
                frag = {
                    k: v for k, v in full_frag.items() if k in ("working_day", "holiday")
                }
                if not frag:
                    if not full_frag and has_record_legacy:
                        continue  # placeholder rows live entirely under record-level legacy
                    raise ValueError(
                        "hourly profile target has no working_day or holiday "
                        f"profile (found keys {sorted(full_frag)})"
                    )
                if len(frag) == 1:
                    # one-sided source data; mirror the present side purely to
                    # exercise the format check (the record itself stays one-sided)
                    only = next(iter(frag.values()))
                    frag = {"working_day": only, "holiday": only}
            elif target == "ohm_coefficients":
                cls = class_for[target]
                frag = suews_configuration_fragment(rec, sources, places=places)
            elif target in class_for:
                cls = class_for[target]
                frag = suews_configuration_fragment(rec, sources, places=places)
                # site-level observation config is exported separately
                frag.pop("soil_observation", None)
            else:
                errors.append(f"{path}: unknown target {target!r}")
                continue
            expected_dp_refs = []
            for dp_path in scalar_day_profile_paths(rec):
                parts = dp_path.removeprefix("parameters.").split(".")
                frag_node = frag
                for part in parts:
                    frag_node = frag_node[part]
                expected_ref = frag_node["ref"]
                expected_dp_refs.append(
                    (
                        dp_path,
                        parts,
                        {
                            field: expected_ref.get(field)
                            for field in ("ID", "DOI", "desc")
                        },
                    )
                )
            validated = cls.model_validate(frag)
            for dp_path, parts, expected_ref in expected_dp_refs:
                model_node = validated
                for part in parts:
                    model_node = getattr(model_node, part)
                actual_ref = getattr(model_node, "ref", None)
                for field, expected_val in expected_ref.items():
                    actual_val = getattr(actual_ref, field, None)
                    if actual_val != expected_val:
                        raise ValueError(
                            f"{dp_path}: supy did not retain DayProfile ref.{field} "
                            f"(expected {expected_val!r}, got {actual_val!r})"
                        )
            n_checked += 1
        except Exception as e:  # noqa: BLE001 - report every failure
            msg = str(e).split("\n")[0:4]
            errors.append(f"{path}: {target}: " + " | ".join(msg))
    return errors, n_checked


def _leaves(node, prefix=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _leaves(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _leaves(v, f"{prefix}.{i}")
    else:
        yield prefix, node


SUSPECT_MARKERS = ("sample run", "sample data", "test", "placeholder",
                   "dummy", "not recommended", "unclear")


def quality_check(records):
    """Data-quality warnings for human adjudication, never auto-fixed.

    - duplicate records: same target with an identical parameter-leaf set
      (candidates for merging, or evidence of copied rather than measured
      values)
    - suspect entries: names that read as test fixtures or bookkeeping
      rather than data
    """
    warnings = []
    by_content = {}
    profile_groups = {}
    for path, rec in sorted(records.items()):
        if not path.startswith("records/"):
            continue
        params = rec.get("parameters")
        if not params:
            continue
        key = (str(rec.get("target")),
               tuple(sorted((k, str(v)) for k, v in _leaves(params))))
        if path.startswith("records/profiles/"):
            # per-country profiles share value sets by design (a handful of
            # classes applied to many countries): summarise, don't spam
            group = path.rsplit("/", 1)[0]
            profile_groups.setdefault(group, {}).setdefault(key, []).append(path)
            continue
        if key in by_content:
            warnings.append(f"duplicate values: {path} repeats "
                            f"{by_content[key]} exactly")
        else:
            by_content[key] = path
    for group, sets in sorted(profile_groups.items()):
        n = sum(len(v) for v in sets.values())
        if n > len(sets):
            warnings.append(f"shared profiles: {group}: {n} records carry "
                            f"{len(sets)} distinct value sets")
    for path, rec in sorted(records.items()):
        name = str(rec.get("name") or "").lower()
        hits = [m for m in SUSPECT_MARKERS if m in name]
        if hits:
            warnings.append(f"suspect name: {path} ({rec.get('name')!r} "
                            f"reads as {'/'.join(hits)})")
    return warnings


def linkage_check(records):
    """Cross-record coupling rules from schema/parameter_groups.yml.

    Reported as warnings, not errors: they flag scientifically inconsistent
    COMBINATIONS in curated archetypes, which need judgement to resolve.
    """
    warnings = []
    for path, rec in records.items():
        uses = rec.get("uses", {})
        lai_ref = uses.get("leaf_area_index")
        lgp_ref = uses.get("leaf_growth_power")
        if lai_ref and lgp_ref and lai_ref in records and lgp_ref in records:
            lai_params = records[lai_ref].get("parameters", {})
            lgp_params = records[lgp_ref].get("parameters", {})
            lai_node = lai_params.get("lai", {}) if isinstance(lai_params, dict) else {}
            lgp_node = lgp_params.get("lai", {}) if isinstance(lgp_params, dict) else {}
            a = lai_node.get("lai_type") if isinstance(lai_node, dict) else None
            b = lgp_node.get("lai_type") if isinstance(lgp_node, dict) else None
            if a is not None and b is not None and a != b:
                warnings.append(
                    f"{path}: mixes LAI records fitted for different equations "
                    f"(lai_type {a} in {lai_ref} vs {b} in {lgp_ref})"
                )
    return warnings


# ---------------- parameter classification registry ----------------
#
# Classification lives beside the records, never in them: editing a record
# file stales its provenance sign-offs, and the classification of a quantity
# is a judgement about the parameter, not a property of one stored value.
# schema/parameter_classification.yml holds one entry per generalised
# parameter path; schema/record_scale.yml holds per-record scale results.
#
# The check reports every problem as an error line and never raises on a
# malformed registry: a list where a mapping belongs, a list-valued field,
# a non-string or unhashable key.

CLASSIFICATION_FILE = ROOT / "schema" / "parameter_classification.yml"
RECORD_SCALE_FILE = ROOT / "schema" / "record_scale.yml"

CLASSIFICATION_VOCABULARY = {
    "admission": {"held", "not_exported", "sources_only", "site_input",
                  "not_a_parameter"},
    "type": {"model_setting", "physical_attribute", "model_coefficient"},
    "status": {"unclassified", "clear", "pending_review"},
    "reason": {"insufficient_evidence", "conflicting_evidence"},
}
RECORD_SCALE_VOCABULARY = {
    "scale": {"material", "facet_typology", "neighbourhood"},
    "status": {"clear", "not_applicable", "pending_review"},
    "reason": CLASSIFICATION_VOCABULARY["reason"],
    "basis": {"declared", "record_states", "source_states", "target_only"},
    "flags": {"footprint_fitted", "grid_wide", "declaration_conflict"},
}
CLASSIFICATION_FIELDS = ("admission", "type", "status", "reason", "activity",
                         "note")
# an exception replaces these fields wholesale (omitted ones are null) ...
CLASSIFICATION_EXCEPTION_FIELDS = ("type", "status", "reason", "note")
# ... and may also set admission, which otherwise stays the path's
CLASSIFICATION_EXCEPTION_ALLOWED = set(CLASSIFICATION_EXCEPTION_FIELDS) | {
    "admission"}
RECORD_SCALE_FIELDS = ("scale", "status", "reason", "basis", "flags", "note")


def generalise_segment(segment):
    """An integer key (a layer index, an hour) generalises to ``*``."""
    if isinstance(segment, bool):
        return str(segment)
    if isinstance(segment, int) or (isinstance(segment, str)
                                    and segment.isdigit()):
        return "*"
    return str(segment)


def generalised_paths(node, prefix):
    """Yield the generalised path of every leaf under ``node``.

    ``prefix`` is the path of ``node`` itself (for a whole parameter block,
    the record's target). Integer keys become ``*``; a list of mappings
    (construction layers) is summarised as ``.*`` followed by the mapping's
    keys; a list of scalars (``thermal_layers.dz``) is one leaf. A null leaf
    counts as a path, because the record still carries the field. Empty
    mappings and lists carry no leaf and yield nothing.
    """
    if isinstance(node, dict):
        for key, value in node.items():
            yield from generalised_paths(
                value, f"{prefix}.{generalise_segment(key)}")
    elif isinstance(node, list):
        if not node:
            return
        if all(isinstance(item, dict) for item in node):
            for item in node:
                yield from generalised_paths(item, f"{prefix}.*")
        else:
            yield prefix
    else:
        yield prefix


def record_parameter_paths(rec):
    """The set of generalised parameter paths an evidence record carries."""
    params = rec.get("parameters") or {}
    target = rec.get("target")
    if not isinstance(params, dict) or not target:
        return set()
    return set(generalised_paths(params, str(target)))


def load_registry_text(text):
    """Parse registry YAML, refusing duplicate and unhashable keys.

    An empty document reads as an empty mapping; any other top level is
    returned as it is, for the check to report.
    """
    doc = yaml.load(text, Loader=_UniqueKeyLoader)
    return {} if doc is None else doc


def load_classification(path=CLASSIFICATION_FILE):
    """Return the parameter-classification document (empty if absent)."""
    return load_registry_text(path.read_text()) if path.exists() else {}


def load_record_scale(path=RECORD_SCALE_FILE):
    """Return the record-scale document (empty if absent)."""
    return load_registry_text(path.read_text()) if path.exists() else {}


def effective_classification(entry, record_path):
    """An entry with any record exception for ``record_path`` applied.

    The exception replaces type, status, reason and note (any it omits are
    null, never inherited); it may also set admission, which otherwise
    stays the path's. Activity is always the path's.
    """
    if not isinstance(entry, dict):
        return None
    out = {k: entry.get(k) for k in CLASSIFICATION_FIELDS}
    exceptions = entry.get("record_exceptions") or {}
    exception = exceptions.get(record_path) if isinstance(exceptions, dict) \
        else None
    if isinstance(exception, dict):
        out.update({k: exception.get(k)
                    for k in CLASSIFICATION_EXCEPTION_FIELDS})
        if "admission" in exception:
            out["admission"] = exception["admission"]
    return out


def _in_vocabulary(value, values):
    """True for a string in ``values``; never raises on a list or mapping."""
    return isinstance(value, str) and value in values


def _string_keys(mapping, prefix, errors):
    """The items of ``mapping`` whose keys are strings; report the rest."""
    items = []
    for key, value in mapping.items():
        if isinstance(key, str):
            items.append((key, value))
        else:
            errors.append(f"{prefix}: key {key!r} must be a string")
    return items


def _vocabulary_block_errors(doc, expected, where):
    """The file's documented vocabulary must match what the checker enforces."""
    block = doc.get("vocabulary")
    if not isinstance(block, dict):
        return [f"{where}: missing vocabulary block"]
    errors = []
    for field, values in expected.items():
        documented = block.get(field)
        if not isinstance(documented, dict) or set(documented) != values:
            errors.append(
                f"{where}: vocabulary.{field} must document exactly "
                f"{sorted(values)}")
    return errors


def _classification_value_errors(prefix, values, entry_level=True):
    """Vocabulary and consistency rules shared by entries and exceptions.

    ``values`` carries the effective admission. At entry level an
    unclassified status also requires a null activity; an exception cannot
    set activity, so that part does not apply to it.
    """
    errors = []
    vocab = CLASSIFICATION_VOCABULARY
    for field in ("admission", "type", "status", "reason"):
        value = values.get(field)
        if value is not None and not _in_vocabulary(value, vocab[field]):
            errors.append(f"{prefix}: invalid {field} {value!r}")
    admission = values.get("admission")
    if admission is None:
        errors.append(f"{prefix}: admission is required")
    status = values.get("status")
    if status is None:
        errors.append(f"{prefix}: status is required")
    activity = values.get("activity")
    if activity is not None and not isinstance(activity, bool):
        errors.append(f"{prefix}: activity must be true, false or null")
    note = values.get("note")
    if note is not None and not isinstance(note, str):
        errors.append(f"{prefix}: note must be text or null")
    if status == "unclassified":
        fields = ("type", "activity", "reason") if entry_level \
            else ("type", "reason")
        set_fields = [f for f in fields if values.get(f) is not None]
        if set_fields:
            errors.append(f"{prefix}: unclassified requires null "
                          f"{', '.join(set_fields)}")
    if status == "pending_review" and values.get("reason") is None:
        errors.append(f"{prefix}: pending_review requires a reason")
    if status == "clear" and values.get("reason") is not None:
        errors.append(f"{prefix}: reason is allowed only with pending_review")
    if status == "clear" and admission == "held" and values.get("type") is None:
        errors.append(f"{prefix}: a clear held parameter requires a type")
    if admission != "held" and values.get("type") is not None:
        errors.append(f"{prefix}: admission {admission!r} requires a null type")
    return errors


def _record_scale_value_errors(prefix, values):
    errors = []
    vocab = RECORD_SCALE_VOCABULARY
    for field in ("scale", "status", "reason", "basis"):
        value = values.get(field)
        if value is not None and not _in_vocabulary(value, vocab[field]):
            errors.append(f"{prefix}: invalid {field} {value!r}")
    flags = values.get("flags")
    if flags is not None:
        if not isinstance(flags, list):
            errors.append(f"{prefix}: flags must be a list or null")
        else:
            for flag in flags:
                if not _in_vocabulary(flag, vocab["flags"]):
                    errors.append(f"{prefix}: invalid flag {flag!r}")
            names = [f for f in flags if isinstance(f, str)]
            if len(names) != len(set(names)):
                errors.append(f"{prefix}: flags repeat a value")
    status = values.get("status")
    if status is None:
        errors.append(f"{prefix}: status is required")
    if status == "clear":
        if values.get("scale") is None:
            errors.append(f"{prefix}: a clear scale requires a scale")
        if values.get("basis") is None:
            errors.append(f"{prefix}: a clear scale requires a basis")
    if status == "not_applicable" and values.get("scale") is not None:
        errors.append(f"{prefix}: not_applicable requires a null scale")
    if status == "pending_review" and values.get("reason") is None:
        errors.append(f"{prefix}: pending_review requires a reason")
    if status != "pending_review" and values.get("reason") is not None:
        errors.append(f"{prefix}: reason is allowed only with pending_review")
    note = values.get("note")
    if note is not None and not isinstance(note, str):
        errors.append(f"{prefix}: note must be text or null")
    return errors


def classification_check(records, classification=None, record_scale=None):
    """Check both classification registries against the evidence records.

    Returns ``(errors, summary)`` where ``summary`` is a one-line count of
    registry entries by status. Completeness runs over evidence records
    (``records/``) only: archetypes assemble evidence and are not
    classified in their own right.
    """
    errors = []
    try:
        if classification is None:
            classification = load_classification()
        if record_scale is None:
            record_scale = load_record_scale()
    except yaml.YAMLError as exc:
        error = f"classification registries: {exc}".replace("\n", " ")
        return [error], "classification: registry unreadable, 1 errors"
    reg_name = "parameter_classification.yml"
    scale_name = "record_scale.yml"
    if not isinstance(classification, dict):
        errors.append(f"{reg_name}: top level must be a mapping")
        classification = {}
    if not isinstance(record_scale, dict):
        errors.append(f"{scale_name}: top level must be a mapping")
        record_scale = {}

    evidence = {p: r for p, r in records.items() if p.startswith("records/")}
    carried = {}
    for path, rec in evidence.items():
        for gpath in record_parameter_paths(rec):
            carried.setdefault(gpath, set()).add(path)

    errors += _vocabulary_block_errors(
        classification, CLASSIFICATION_VOCABULARY, reg_name)
    entries = classification.get("parameters")
    if not isinstance(entries, dict):
        errors.append(f"{reg_name}: parameters must be a mapping")
        entries = {}
    entry_items = _string_keys(entries, reg_name, errors)
    entry_paths = {gpath for gpath, _ in entry_items}

    for gpath in sorted(set(carried) - entry_paths):
        errors.append(f"{reg_name}: no entry for {gpath} "
                      f"(carried by {len(carried[gpath])} records)")
    for gpath in sorted(entry_paths - set(carried)):
        errors.append(f"{reg_name}: {gpath} matches no evidence record")

    counts = {}
    not_param = 0
    for gpath, entry in entry_items:
        prefix = f"{reg_name}: {gpath}"
        if not isinstance(entry, dict):
            errors.append(f"{prefix}: entry must be a mapping")
            continue
        allowed = set(CLASSIFICATION_FIELDS) | {"record_exceptions"}
        unknown = sorted(set(entry) - allowed, key=str)
        if unknown:
            errors.append(f"{prefix}: unknown fields {unknown}")
        missing = [f for f in CLASSIFICATION_FIELDS if f not in entry]
        if missing:
            errors.append(f"{prefix}: missing fields {missing}")
        errors += _classification_value_errors(prefix, entry)
        status = entry.get("status")
        key = status if _in_vocabulary(
            status, CLASSIFICATION_VOCABULARY["status"]) else "invalid"
        counts[key] = counts.get(key, 0) + 1
        if entry.get("admission") == "not_a_parameter":
            not_param += 1

        exceptions = entry.get("record_exceptions") or {}
        if not isinstance(exceptions, dict):
            errors.append(f"{prefix}: record_exceptions must be a mapping")
            continue
        for rpath, exception in _string_keys(
                exceptions, f"{prefix}: record_exceptions", errors):
            eprefix = f"{prefix}: record_exceptions {rpath}"
            if rpath not in evidence:
                errors.append(f"{eprefix} is not an evidence record")
                continue
            if rpath not in carried.get(gpath, set()):
                errors.append(f"{eprefix} does not carry this path")
            if not isinstance(exception, dict) or not exception:
                errors.append(f"{eprefix} must be a non-empty mapping")
                continue
            unknown = sorted(set(exception) - CLASSIFICATION_EXCEPTION_ALLOWED,
                             key=str)
            if unknown:
                errors.append(f"{eprefix} has unknown fields {unknown}")
            # rules apply after the exception, so an exception's admission
            # decides whether its type must be null
            errors += _classification_value_errors(
                eprefix, effective_classification(entry, rpath),
                entry_level=False)

    errors += _vocabulary_block_errors(
        record_scale, RECORD_SCALE_VOCABULARY, scale_name)
    scales = record_scale.get("records")
    if scales is None:
        scales = {}
    if not isinstance(scales, dict):
        errors.append(f"{scale_name}: records must be a mapping")
        scales = {}
    for rpath, entry in _string_keys(scales, scale_name, errors):
        prefix = f"{scale_name}: {rpath}"
        if rpath not in evidence:
            errors.append(f"{prefix} is not an evidence record")
            continue
        if not isinstance(entry, dict):
            errors.append(f"{prefix}: entry must be a mapping")
            continue
        allowed = set(RECORD_SCALE_FIELDS) | {"path_exceptions"}
        unknown = sorted(set(entry) - allowed, key=str)
        if unknown:
            errors.append(f"{prefix}: unknown fields {unknown}")
        errors += _record_scale_value_errors(prefix, entry)
        path_exceptions = entry.get("path_exceptions") or {}
        if not isinstance(path_exceptions, dict):
            errors.append(f"{prefix}: path_exceptions must be a mapping")
            continue
        own_paths = record_parameter_paths(evidence[rpath])
        for gpath, exception in _string_keys(
                path_exceptions, f"{prefix}: path_exceptions", errors):
            eprefix = f"{prefix}: path_exceptions {gpath}"
            if gpath not in own_paths:
                errors.append(f"{eprefix} is not a path this record carries")
            if not isinstance(exception, dict) or not exception:
                errors.append(f"{eprefix} must be a non-empty mapping")
                continue
            unknown = sorted(set(exception) - set(RECORD_SCALE_FIELDS),
                             key=str)
            if unknown:
                errors.append(f"{eprefix} has unknown fields {unknown}")
            # replaces the record's scale fields, flags included; omitted
            # ones are null
            merged = {k: exception.get(k) for k in RECORD_SCALE_FIELDS}
            errors += _record_scale_value_errors(eprefix, merged)

    by_status = ", ".join(
        f"{counts.get(s, 0)} {s}"
        for s in ("unclassified", "clear", "pending_review"))
    if counts.get("invalid"):
        by_status += f", {counts['invalid']} invalid"
    summary = (f"classification: {len(entry_items)} parameter paths "
               f"({by_status}; {not_param} not_a_parameter), "
               f"{len(scales)} record scales, {len(errors)} errors")
    return errors, summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--supy", action="store_true", help="also validate against supy")
    ap.add_argument("--strict", action="store_true",
                    help="treat linkage warnings as errors")
    args = ap.parse_args()

    try:
        records, sources, places = load_all()
    except yaml.YAMLError as exc:
        print(f"structural: YAML load error: {exc}", file=sys.stderr)
        return 1
    errors = structural_check(records, sources, places)
    print(f"structural: {len(records)} files checked, {len(errors)} errors")
    for e in errors[:30]:
        print("  -", e)

    # repository-level, so kept out of structural_check(), which tests also
    # run over synthetic record sets
    registry = load_families()
    family_errors = family_registry_check(records, sources, registry)
    print(
        f"families: {len(registry.get('families') or {})} families checked, "
        f"{len(family_errors)} errors"
    )
    for e in family_errors[:30]:
        print("  -", e)
    errors += family_errors

    # Keep the provenance dependencies out of this module's import path:
    # build_site.py, export_record.py and migration checks reuse load_all()
    # in PyYAML-only environments.
    from provenance import check_provenance, load_provenance_sidecars

    sidecars, provenance_errors = load_provenance_sidecars()
    provenance_errors += check_provenance(records, sources, places, sidecars)
    print(
        f"provenance: {len(sidecars)} sidecars checked, "
        f"{len(provenance_errors)} errors"
    )
    for e in provenance_errors[:30]:
        print("  -", e)
    errors += provenance_errors

    classification_errors, classification_summary = classification_check(
        records)
    print(classification_summary)
    for e in classification_errors[:30]:
        print("  -", e)
    errors += classification_errors

    warnings = linkage_check(records)
    print(f"linkage: {len(warnings)} warnings")
    for w in warnings:
        print("  ~", w)
    if args.strict:
        errors += warnings

    quality = quality_check(records)
    print(f"quality: {len(quality)} warnings (for review, never auto-fixed)")
    for w in quality[:40]:
        print("  ~", w)
    if len(quality) > 40:
        print(f"  ~ ... and {len(quality) - 40} more")

    if args.supy:
        supy_errors, n = supy_check(records, sources, places=places)
        print(
            "SUEWS configuration validation: "
            f"{n} configuration fragments validated, {len(supy_errors)} errors"
        )
        for e in supy_errors[:30]:
            print("  -", e)
        errors += supy_errors

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
