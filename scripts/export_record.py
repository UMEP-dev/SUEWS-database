#!/usr/bin/env python3
"""Export a record or archetype as a model-ready supy YAML fragment.

Numeric scalars and numeric lists are emitted as RefValues --
{value, ref: {ID, DOI, desc}} -- and scalar DayProfile mappings
({working_day, holiday}) keep their day numbers bare with a sibling
profile-level ref, so a fragment assembled from several records keeps
per-value provenance. Standard working_day/holiday HourlyProfile hour dicts
and WeeklyProfile day fields stay bare. The output can be pasted directly
into a SUEWS YAML configuration under the path named by `target` (e.g.
sites[].properties.land_cover.paved).

Usage:
  python scripts/export_record.py records/surfaces/grass/helsinki--jarvi2014--phenology
  python scripts/export_record.py archetypes/surfaces/bldgs/helsinki--kumpula
  python scripts/export_record.py --list archetypes/surfaces
"""

from __future__ import annotations

import argparse
from copy import deepcopy
import sys
from pathlib import Path

import yaml

from check_db import (  # noqa: F401
    DAY_PROFILE_KEYS,
    HOURLY_PROFILE_FIELDS,
    SCALAR_DAY_PROFILE_FIELDS,
    WEEKLY_PROFILE_FIELDS,
    _numeric_key_norm,
    colliding_numeric_keys,
    is_finite_number,
    is_indexed_day_schedule,
    is_scalar_day_profile,
    is_scalar_day_profile_candidate,
    is_valid_hourly_profile_mapping,
    is_valid_weekly_profile_mapping,
    load_all,
    suews_configuration_fragment,
    wrap_ref,
)

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "db"


class PlainDumper(yaml.SafeDumper):
    """No anchors/aliases: repeated citation blocks stay readable."""

    def ignore_aliases(self, data):
        return True


def _is_ref_value_node(value):
    return isinstance(value, dict) and set(value) == {"value", "ref"}


def _is_non_container_ref_target(value):
    """Whether ``value`` is empty, non-mapping, or a RefValue-only mapping."""
    return (
        not isinstance(value, dict)
        or not value
        or set(value).issubset({"value", "ref"})
    )


_is_scalar_day_profile_candidate = is_scalar_day_profile_candidate


def _is_day_profile_node(value):
    """Whether ``value`` is a cited or uncited scalar DayProfile (complete or partial)."""
    if not isinstance(value, dict):
        return False
    body = {k: v for k, v in value.items() if k != "ref"}
    if not body or not set(body).issubset(DAY_PROFILE_KEYS):
        return False
    has_numeric = False
    for item in body.values():
        if item is None:
            continue
        if not is_finite_number(item):
            return False
        has_numeric = True
    return has_numeric


def _is_complete_day_profile_node(value):
    if not isinstance(value, dict):
        return False
    body = {k: v for k, v in value.items() if k != "ref"}
    return is_scalar_day_profile(body)


def _copy_atomic_ref_node(value):
    return deepcopy(value)


def _merge_day_profile(existing, override, key):
    """Merge a scalar DayProfile override without silently dropping day keys.

    A complete override (providing every day key present in ``existing``)
    replaces atomically so stale citations cannot linger. A partial override
    preserves untouched day keys only when both mappings carry identical
    citation status and ``ref`` (both uncited, or both cited with equal
    ``ref``); otherwise it raises ``ValueError`` rather than silently
    substituting SuPy's asymmetric defaults (1.0/0.0) or misattributing an
    inherited day value.
    """
    if not _is_complete_day_profile_node(override):
        existing_days = {k for k in DAY_PROFILE_KEYS if is_finite_number(existing.get(k))}
        override_days = {k for k in DAY_PROFILE_KEYS if is_finite_number(override.get(k))}
        null_days = {k for k in DAY_PROFILE_KEYS if k in override and override[k] is None}
        if null_days:
            raise ValueError(
                f"invalid DayProfile override for {key!r}: null day values {sorted(null_days)}"
            )
        dropped = existing_days - override_days
        same_citation = (
            ("ref" in existing) == ("ref" in override)
            and existing.get("ref") == override.get("ref")
        )
        if dropped and not same_citation:
            raise ValueError(
                f"partial DayProfile override for {key!r} omits {sorted(dropped)} "
                "with incompatible citation ref"
            )
        merged = _copy_atomic_ref_node(existing)
        for day_key in override_days:
            merged[day_key] = override[day_key]
        if "ref" in override:
            merged["ref"] = deepcopy(override["ref"])
        if not _is_complete_day_profile_node(merged):
            missing = sorted(
                k for k in DAY_PROFILE_KEYS if not is_finite_number(merged.get(k))
            )
            raise ValueError(
                f"incomplete scalar DayProfile for {key!r} omits {missing}"
            )
        return merged
    return _copy_atomic_ref_node(override)


def _require_complete_day_profile(node, where=None):
    """Raise ValueError unless ``node`` is a complete finite scalar DayProfile."""
    if _is_complete_day_profile_node(node):
        return
    location = f" for {where!r}" if where else ""
    if _is_day_profile_node(node):
        missing = sorted(
            dk for dk in DAY_PROFILE_KEYS if not is_finite_number(node.get(dk))
        )
        raise ValueError(f"incomplete scalar DayProfile{location} omits {missing}")
    raise ValueError(
        f"invalid scalar DayProfile{location}: expected finite numeric "
        "working_day and holiday"
    )


def _validate_no_numeric_collisions(node, path=""):
    """Reject colliding numeric keys anywhere inside a mapping or list."""
    if isinstance(node, list):
        for idx, item in enumerate(node):
            child = f"{path}.{idx}" if path else str(idx)
            _validate_no_numeric_collisions(item, child)
        return
    if not isinstance(node, dict):
        return
    collision = colliding_numeric_keys(node)
    if collision is not None:
        where = path or "<root>"
        raise ValueError(
            f"{where!r} has colliding numeric keys "
            f"{collision[0]!r} and {collision[1]!r}"
        )
    for key, value in node.items():
        if isinstance(value, (dict, list)):
            child = f"{path}.{key}" if path else str(key)
            _validate_no_numeric_collisions(value, child)


def _validate_assembled_day_profiles(
    node, path="", in_list=False, allow_root_sites=False, allow_default_empty=False
):
    """Reject any incomplete, malformed, list-contained scalar DayProfile, or numeric collision."""
    if isinstance(node, list):
        for idx, item in enumerate(node):
            child = f"{path}.{idx}" if path else str(idx)
            _validate_assembled_day_profiles(
                item, child, in_list=True, allow_default_empty=allow_default_empty
            )
        return
    if not isinstance(node, dict):
        return
    collision = colliding_numeric_keys(node)
    if collision is not None:
        where = path or "<root>"
        raise ValueError(
            f"{where!r} has colliding numeric keys "
            f"{collision[0]!r} and {collision[1]!r}"
        )
    if _is_ref_value_node(node):
        payload = node["value"]
        if isinstance(payload, dict) and _is_scalar_day_profile_candidate(payload):
            where = path or "<root>"
            raise ValueError(
                f"scalar DayProfile at {where!r} cannot be wrapped inside a RefValue"
            )
        if isinstance(payload, (dict, list)):
            child = f"{path}.value" if path else "value"
            _validate_assembled_day_profiles(
                payload,
                child,
                in_list=in_list or isinstance(payload, list),
                allow_default_empty=allow_default_empty,
            )
        _validate_no_numeric_collisions(
            node["ref"], f"{path}.ref" if path else "ref"
        )
        return
    if _is_scalar_day_profile_candidate(node):
        where = path or "<root>"
        if in_list:
            raise ValueError(
                f"scalar DayProfile is not supported inside a list at {where!r}"
            )
        _require_complete_day_profile(node, where)
        if "ref" in node:
            _validate_no_numeric_collisions(node["ref"], f"{where}.ref")
        return
    if is_indexed_day_schedule(node) and not is_valid_hourly_profile_mapping(node):
        where = path or "<root>"
        raise ValueError(
            f"hourly profile at {where!r} must be a valid indexed day schedule mapping"
        )
    for key, value in node.items():
        child = f"{path}.{key}" if path else str(key)
        if (
            not path
            and allow_root_sites
            and key == "sites"
            and isinstance(value, list)
            and value
            and all(isinstance(item, dict) and "properties" in item for item in value)
        ):
            for idx, item in enumerate(value):
                _validate_assembled_day_profiles(
                    item,
                    f"sites.{idx}",
                    in_list=False,
                    allow_default_empty=allow_default_empty,
                )
            continue
        if (
            key in HOURLY_PROFILE_FIELDS
            and not (allow_default_empty and (value == {} or value is None))
            and not is_valid_hourly_profile_mapping(value)
        ):
            raise ValueError(
                f"hourly profile field {child!r} must be an indexed day schedule mapping"
            )
        if (
            key in WEEKLY_PROFILE_FIELDS
            and not (allow_default_empty and (value == {} or value is None))
            and not is_valid_weekly_profile_mapping(value)
        ):
            raise ValueError(
                f"weekly profile field {child!r} must be a weekday-keyed mapping"
            )
        if key in SCALAR_DAY_PROFILE_FIELDS:
            if in_list:
                raise ValueError(
                    f"scalar DayProfile is not supported inside a list at {child!r}"
                )
            if not _is_complete_day_profile_node(value):
                raise ValueError(
                    f"invalid scalar DayProfile at {child!r}: "
                    "expected finite numeric working_day and holiday"
                )
            if isinstance(value, dict) and "ref" in value:
                _validate_no_numeric_collisions(value["ref"], f"{child}.ref")
            continue
        if isinstance(value, (dict, list)):
            _validate_assembled_day_profiles(
                value,
                child,
                in_list=in_list,
                allow_default_empty=allow_default_empty,
            )


def _is_canonical_int_key(key, norm):
    """Whether ``key`` is a canonical ``int`` or plain decimal string for ``norm``."""
    if isinstance(key, bool):
        return False
    if isinstance(key, int):
        return key == norm
    if isinstance(key, str):
        return key == str(norm)
    return False


def deep_merge(base, extra, *, _validate_result=True, _is_root=True):
    """Merge extra into base, extra winning on conflicts.

    Citation-bearing RefValues and scalar DayProfiles (cited or uncited, at
    root or nested) are merged without aliasing shared ``ref`` dicts. Newly
    inserted subtrees, RefValue payloads, and list elements are recursively
    validated so incomplete or malformed scalar DayProfiles, list-contained
    DayProfiles (outside top-level ``SUEWSConfig.sites`` site objects),
    malformed DayProfile overrides, numeric-key collisions, and partial
    RefValue or citation-only replacements are rejected atomically before
    mutating ``base``.
    """
    if _validate_result:
        _validate_no_numeric_collisions(base)
        _validate_no_numeric_collisions(extra)
        staged = deepcopy(base)
        deep_merge(staged, extra, _validate_result=False, _is_root=True)
        _validate_assembled_day_profiles(
            staged, allow_root_sites=True, allow_default_empty=True
        )
        base.clear()
        base.update(staged)
        return base
    if _is_scalar_day_profile_candidate(base):
        if not _is_day_profile_node(base):
            raise ValueError(
                "invalid scalar DayProfile base: expected finite numeric "
                "working_day and holiday"
            )
        if not _is_day_profile_node(extra):
            raise ValueError(
                "invalid DayProfile override: expected finite scalar "
                "working_day/holiday mapping"
            )
        merged = _merge_day_profile(base, extra, "<root>")
        base.clear()
        base.update(merged)
        return base
    if is_indexed_day_schedule(base) and (
        not isinstance(extra, dict)
        or (extra and not is_valid_hourly_profile_mapping(extra, allow_partial=True))
    ):
        raise ValueError(
            "cannot overwrite indexed hourly profile with a RefValue or "
            "non-indexed value"
        )
    if (
        not is_indexed_day_schedule(base)
        and is_indexed_day_schedule(extra)
        and not is_valid_hourly_profile_mapping(extra)
    ):
        raise ValueError(
            "hourly profile must be a valid indexed day schedule mapping"
        )
    if _is_ref_value_node(extra):
        if not _is_non_container_ref_target(base):
            raise ValueError(
                "RefValue cannot replace an existing non-RefValue mapping"
            )
        payload = extra["value"]
        if isinstance(payload, dict) and _is_scalar_day_profile_candidate(payload):
            raise ValueError(
                "scalar DayProfile cannot be wrapped inside a RefValue"
            )
        if isinstance(payload, (dict, list)):
            _validate_assembled_day_profiles(
                payload, "value", in_list=isinstance(payload, list)
            )
        copied = _copy_atomic_ref_node(extra)
        base.clear()
        base.update(copied)
        return base
    if _is_ref_value_node(base) or (set(base) | set(extra)) == {"value", "ref"}:
        prospective_payload = extra["value"] if "value" in extra else base.get("value")
        if isinstance(prospective_payload, dict) and _is_scalar_day_profile_candidate(
            prospective_payload
        ):
            raise ValueError(
                "scalar DayProfile cannot be wrapped inside a RefValue"
            )
        if isinstance(prospective_payload, (dict, list)):
            _validate_assembled_day_profiles(
                prospective_payload,
                "value",
                in_list=isinstance(prospective_payload, list),
            )
        if not _is_scalar_day_profile_candidate(extra):
            if _is_ref_value_node(base) and not extra:
                return base
            raise ValueError(
                "partial RefValue override is not allowed: replace both "
                "'value' and 'ref' atomically"
            )
    if _is_scalar_day_profile_candidate(extra):
        if base and not _is_ref_value_node(base):
            raise ValueError(
                "scalar DayProfile cannot replace an existing non-DayProfile mapping"
            )
        _require_complete_day_profile(extra)
        copied = _copy_atomic_ref_node(extra)
        base.clear()
        base.update(copied)
        return base

    base_numeric = {}
    for bk in base:
        norm = _numeric_key_norm(bk)
        if norm is not None:
            if norm in base_numeric:
                raise ValueError(
                    f"mapping has colliding numeric keys "
                    f"{base_numeric[norm]!r} and {bk!r}"
                )
            base_numeric[norm] = bk
    extra_numeric = {}
    for ek in extra:
        norm = _numeric_key_norm(ek)
        if norm is not None:
            if norm in extra_numeric:
                raise ValueError(
                    f"mapping has colliding numeric keys "
                    f"{extra_numeric[norm]!r} and {ek!r}"
                )
            extra_numeric[norm] = ek
    key_remap = {}
    for norm, ek in extra_numeric.items():
        if norm in base_numeric:
            existing_key = base_numeric[norm]
            if type(existing_key) is not type(ek) or existing_key != ek:
                if _is_canonical_int_key(existing_key, norm) and _is_canonical_int_key(
                    ek, norm
                ):
                    key_remap[ek] = existing_key
                else:
                    raise ValueError(
                        f"merged mapping has colliding numeric keys "
                        f"{existing_key!r} and {ek!r}"
                    )

    for raw_k, v in extra.items():
        k = (
            key_remap[raw_k]
            if not isinstance(raw_k, (bool, float)) and raw_k in key_remap
            else raw_k
        )
        existing = base.get(k)
        if _is_scalar_day_profile_candidate(existing) or k in SCALAR_DAY_PROFILE_FIELDS:
            if _is_scalar_day_profile_candidate(existing) and not _is_day_profile_node(
                existing
            ):
                raise ValueError(
                    f"invalid scalar DayProfile base for {k!r}: expected finite "
                    "numeric working_day and holiday"
                )
            if not _is_day_profile_node(v):
                raise ValueError(
                    f"invalid DayProfile override for {k!r}: expected finite "
                    "scalar working_day/holiday mapping"
                )
            if _is_day_profile_node(existing):
                base[k] = _merge_day_profile(existing, v, k)
            else:
                if (
                    isinstance(existing, dict)
                    and existing
                    and not _is_ref_value_node(existing)
                ):
                    raise ValueError(
                        f"scalar DayProfile at {k!r} cannot replace an existing "
                        "non-DayProfile mapping"
                    )
                if not _is_complete_day_profile_node(v):
                    missing = sorted(
                        dk for dk in DAY_PROFILE_KEYS if not is_finite_number(v.get(dk))
                    )
                    raise ValueError(
                        f"incomplete scalar DayProfile for {k!r} omits {missing}"
                    )
                base[k] = _copy_atomic_ref_node(v)
        elif (
            k in HOURLY_PROFILE_FIELDS
            or is_indexed_day_schedule(existing)
            or is_indexed_day_schedule(v)
        ) and not is_valid_hourly_profile_mapping(
            v, allow_partial=is_indexed_day_schedule(existing)
        ):
            raise ValueError(
                f"hourly profile {k!r} cannot be overwritten with a RefValue or "
                "non-indexed value"
            )
        elif k in WEEKLY_PROFILE_FIELDS and not is_valid_weekly_profile_mapping(v):
            raise ValueError(
                f"weekly profile field {k!r} must be a weekday-keyed mapping"
            )
        elif _is_ref_value_node(v):
            if not _is_non_container_ref_target(existing):
                raise ValueError(
                    f"RefValue at {k!r} cannot replace an existing "
                    "non-RefValue mapping"
                )
            payload = v["value"]
            if isinstance(payload, dict) and _is_scalar_day_profile_candidate(payload):
                raise ValueError(
                    f"scalar DayProfile at {k!r} cannot be wrapped inside a RefValue"
                )
            if isinstance(payload, (dict, list)):
                _validate_assembled_day_profiles(
                    payload, f"{k}.value", in_list=isinstance(payload, list)
                )
            base[k] = _copy_atomic_ref_node(v)
        elif _is_scalar_day_profile_candidate(v):
            if isinstance(existing, dict) and existing and not _is_ref_value_node(existing):
                raise ValueError(
                    f"scalar DayProfile at {k!r} cannot replace an existing "
                    "non-DayProfile mapping"
                )
            _require_complete_day_profile(v, k)
            base[k] = _copy_atomic_ref_node(v)
        elif k == "ref" and isinstance(v, dict):
            base[k] = deepcopy(v)
        elif isinstance(v, dict):
            if isinstance(existing, dict):
                deep_merge(existing, v, _validate_result=False, _is_root=False)
            else:
                base[k] = deep_merge({}, v, _validate_result=False, _is_root=False)
        elif isinstance(v, list):
            if not _is_non_container_ref_target(existing):
                raise ValueError(
                    f"cannot replace existing parameter mapping at {k!r} with list"
                )
            if (
                _is_root
                and k == "sites"
                and v
                and all(isinstance(item, dict) and "properties" in item for item in v)
            ):
                for idx, item in enumerate(v):
                    _validate_assembled_day_profiles(
                        item, f"sites.{idx}", in_list=False
                    )
            else:
                _validate_assembled_day_profiles(v, str(k), in_list=True)
            base[k] = deepcopy(v)
        else:
            if not _is_non_container_ref_target(existing):
                raise ValueError(
                    f"cannot replace existing parameter mapping at {k!r} "
                    f"with {type(v).__name__}"
                )
            base[k] = v
    return base


def at_dotted_path(path, value):
    """Nest value under a dotted SUEWS configuration path."""
    result = value
    for part in reversed(path.split(".")):
        result = {part: result}
    return result


def iter_profile_uses(value, selected_side=None):
    """Yield profile references with an optional working-day/holiday side."""
    if isinstance(value, dict):
        for key, nested in value.items():
            side = key if key in ("working_day", "holiday") else selected_side
            yield from iter_profile_uses(nested, side)
    elif isinstance(value, str):
        yield value, selected_side


def assemble(path, records, sources, depth=0, places=None):
    """Build the SUEWS configuration fragment for a record or archetype path."""
    rec = records[path]
    if depth > 4:
        raise RuntimeError(f"reference chain too deep at {path}")
    fragment = {}
    region_ref = rec.get("region_ref")
    if isinstance(region_ref, str):
        if region_ref not in records:
            raise RuntimeError(f"unresolved region_ref {region_ref!r} at {path}")
        deep_merge(
            fragment,
            assemble(region_ref, records, sources, depth + 1, places=places),
        )
    uses = rec.get("uses", {})
    for slot, ref in uses.items():
        if slot == "ohm":
            coef = {}
            for season, season_ref in ref.items():
                sub = suews_configuration_fragment(
                    records[season_ref], sources, places=places
                )
                coef[season] = sub
            deep_merge(fragment, {"ohm_coef": coef})
        elif slot == "land_cover" and isinstance(ref, dict):
            surfaces = {}
            for surface, surface_ref in ref.items():
                surfaces[surface] = assemble(
                    surface_ref, records, sources, depth + 1, places=places
                )
            deep_merge(fragment, {"land_cover": surfaces})
        elif slot == "profiles" and isinstance(ref, dict):
            for profile_ref, selected_side in iter_profile_uses(ref):
                profile = records[profile_ref]
                attaches_to = profile.get("attaches_to")
                if not attaches_to:
                    raise RuntimeError(
                        f"profile {profile_ref!r} used by {path} has no attaches_to"
                    )
                sub = suews_configuration_fragment(profile, sources, places=places)
                if selected_side:
                    if selected_side not in sub:
                        raise RuntimeError(
                            f"profile {profile_ref!r} used for {selected_side} "
                            f"by {path} does not provide that side"
                        )
                    sub = {selected_side: sub[selected_side]}
                elif (
                    not sub
                    and isinstance(profile.get("legacy"), dict)
                    and profile["legacy"]
                ):
                    continue
                deep_merge(fragment, at_dotted_path(attaches_to, sub))
        elif slot in ("albedo", "emissivity", "water_storage", "drainage",
                      "water_state", "leaf_area_index", "leaf_growth_power",
                      "max_vegetation_conductance", "porosity", "biogen_co2",
                      "snow_lim_patch", "vegetation_growth"):
            deep_merge(
                fragment,
                suews_configuration_fragment(records[ref], sources, places=places),
            )
        elif slot == "construction":
            # layered fabric feeds vertical_layers, not a flat surface
            # parameter; it stays a reference (visible under uses:) rather
            # than entering the fragment
            continue
        elif isinstance(ref, str) and ref in records:
            deep_merge(
                fragment,
                {slot: assemble(ref, records, sources, depth + 1, places=places)},
            )
        elif isinstance(ref, dict):
            raise RuntimeError(f"unsupported structured use {slot!r} at {path}")
        # unresolved references are a data error make check reports; they
        # never enter a fragment
    own = suews_configuration_fragment(rec, sources, places=places)
    deep_merge(fragment, own)
    if depth == 0:
        _validate_assembled_day_profiles(fragment)
    return fragment


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", help="record/archetype path (as in the file's record: field)")
    ap.add_argument("--list", action="store_true", help="list entries under a prefix")
    args = ap.parse_args()

    try:
        records, sources, places = load_all()
    except yaml.YAMLError as exc:
        print(f"export error: {exc}", file=sys.stderr)
        return 1
    if args.list:
        for p in sorted(records):
            if p.startswith(args.path):
                print(p)
        return 0
    path = args.path.removesuffix(".yml").removeprefix("db/")
    if path not in records:
        print(f"not found: {path}", file=sys.stderr)
        return 1
    rec = records[path]
    try:
        fragment = assemble(path, records, sources, places=places)
    except ValueError as exc:
        print(f"export error: {exc}", file=sys.stderr)
        return 1
    header = (
        f"# {path}\n"
        f"# target: {rec.get('target')}  (paste under this path in a SUEWS YAML config)\n"
        f"# schema_version: {rec.get('schema_version')}\n"
    )
    print(header + yaml.dump(fragment, Dumper=PlainDumper, sort_keys=False,
                             allow_unicode=True, width=88))
    return 0


if __name__ == "__main__":
    sys.exit(main())
