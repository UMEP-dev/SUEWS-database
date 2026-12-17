"""Offline validation and state derivation for provenance sidecars.

GitHub event authentication is deliberately outside this module.  Callers may
pass event identities that a trusted GitHub-aware service has authenticated;
without that input, an offline check can never derive ``verified``.
"""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from pathlib import Path
import re

import rfc8785
import yaml
from jsonschema import Draft202012Validator, FormatChecker

from check_db import (
    bare_parameter_paths,
    export_ref_leaf_paths,
    parameter_provenance_shape_errors,
    parameter_structure_errors,
    scalar_day_profile_paths,
)


ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "db"
SCHEMA_PATH = ROOT / "schema" / "provenance-assessment.schema.yml"
PROVENANCE_FORMAT_VERSION = "1.0"
GITHUB_REPOSITORY = "UMEP-dev/SUEWS-database"

REVIEWED_ASSESSMENT_FIELDS = (
    "status",
    "method",
    "findings",
    "evidence",
    "derivation",
    "attempted_sources",
    "scientific_note",
)
SIGNOFF_FINDINGS = {"supported", "not_applicable"}
EXTERNAL_METHODS = {"measured", "fitted", "literature"}
INTERNAL_METHODS = {"calculated", "assumed"}
UNRESOLVED_METHOD_EVIDENCE_ROLES = frozenset({"compilation", "input", "input_data"})

EVENT_URLS = {
    "issue": re.compile(
        r"^https://github\.com/UMEP-dev/SUEWS-database/issues/(\d+)$"
    ),
}


def _json_compatible(value):
    """Project parsed YAML into JSON without losing integer map keys.

    Hour-indexed profiles use integer YAML keys. JSON object keys are strings,
    so the canonical projection uses their exact decimal spelling and rejects
    any collision with an already-string key.
    """
    if isinstance(value, dict):
        projected = {}
        for key, item in value.items():
            if isinstance(key, str):
                json_key = key
            elif isinstance(key, int) and not isinstance(key, bool):
                json_key = str(key)
            else:
                raise TypeError(
                    f"object key {key!r} is neither a string nor an integer"
                )
            if json_key in projected:
                raise TypeError(
                    f"object keys collide after JSON projection: {json_key!r}"
                )
            projected[json_key] = _json_compatible(item)
        return projected
    if isinstance(value, list):
        return [_json_compatible(item) for item in value]
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise TypeError(f"value {value!r} is not JSON-compatible")


def canonical_revision(value):
    """Return the RFC 8785 SHA-256 revision for a JSON-compatible value."""
    return "sha256:" + sha256(rfc8785.dumps(_json_compatible(value))).hexdigest()


def evidence_revision(sidecar):
    """Recompute the reviewed evidence projection documented in FORMAT.md."""
    assessment = sidecar["assessment"]
    projection = {
        "provenance_format_version": sidecar["provenance_format_version"],
        "record_revision": sidecar["record_revision"],
        "dependency_revisions": sidecar["dependency_revisions"],
        "assessment": {
            key: assessment[key]
            for key in REVIEWED_ASSESSMENT_FIELDS
            if key in assessment
        },
    }
    if "review_type" in sidecar:
        projection["review_type"] = sidecar["review_type"]
    return canonical_revision(projection)


def load_provenance_sidecars(base=DB / "provenance"):
    """Load sidecars keyed by their path below ``db/provenance`` sans suffix."""
    sidecars = {}
    errors = []
    if not base.exists():
        return sidecars, errors
    files = sorted(set(base.rglob("*.yml")) | set(base.rglob("*.yaml")))
    for fp in files:
        rel = fp.relative_to(base)
        key = str(rel.with_suffix(""))
        if fp.suffix != ".yml":
            errors.append(f"provenance/{rel}: sidecars must use the .yml suffix")
        try:
            parsed = yaml.safe_load(fp.read_text())
        except (OSError, yaml.YAMLError) as exc:
            errors.append(f"provenance/{rel}: cannot parse YAML: {exc}")
            continue
        if key in sidecars:
            errors.append(f"provenance/{rel}: duplicate sidecar path {key!r}")
            continue
        sidecars[key] = parsed
    return sidecars, errors


def _schema_errors(sidecar, schema):
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    for error in sorted(
        validator.iter_errors(sidecar),
        key=lambda item: tuple(str(part) for part in item.absolute_path),
    ):
        path = ".".join(str(part) for part in error.absolute_path) or "<root>"
        yield f"schema {path}: {error.message}"


def _event_key(attestation):
    event = attestation.get("event", {})
    kind = event.get("kind")
    event_id = event.get("id")
    if kind not in EVENT_URLS or not isinstance(event_id, int):
        return None
    return kind, event_id


def _event_url_matches(attestation):
    event = attestation.get("event", {})
    pattern = EVENT_URLS.get(event.get("kind"))
    if pattern is None:
        return False
    match = pattern.fullmatch(str(event.get("url", "")))
    return bool(match and int(match.group(1)) == event.get("id"))


def _normalise_handle(handle):
    """Return a GitHub handle in the case-insensitive comparison form."""
    return handle.casefold() if isinstance(handle, str) else None


def _parameter_path_exists(record, path):
    """Whether a dotted ``parameters.*`` path resolves in the reviewed entry."""
    if not isinstance(path, str):
        return False
    parts = path.split(".")
    if len(parts) < 2 or parts[0] != "parameters":
        return False
    node = record
    for part in parts:
        if isinstance(node, dict):
            key = part
            if key not in node and part.isascii() and part.isdigit():
                norm_int = int(part)
                norm_str = str(norm_int)
                if norm_int in node:
                    key = norm_int
                elif norm_str in node:
                    key = norm_str
                else:
                    matched = next(
                        (
                            candidate
                            for candidate in node
                            if isinstance(candidate, str)
                            and candidate.isascii()
                            and candidate.isdigit()
                            and int(candidate) == norm_int
                        ),
                        None,
                    )
                    if matched is not None:
                        key = matched
            if key not in node:
                return False
            node = node[key]
        elif isinstance(node, list) and part.isdigit():
            index = int(part)
            if index >= len(node):
                return False
            node = node[index]
        else:
            return False
    return True


def _event_fact_matches(attestation, fact, provenance_record):
    """Match an attestation to facts authenticated by a GitHub-aware caller."""
    if not isinstance(fact, dict):
        return False
    event = attestation.get("event", {})
    return (
        _normalise_handle(fact.get("author"))
        == _normalise_handle(attestation.get("verifier"))
        and fact.get("author_id") == attestation.get("verifier_id")
        and fact.get("signed_at") == attestation.get("signed_at")
        and fact.get("url") == event.get("url")
        and fact.get("repository") == GITHUB_REPOSITORY
        and fact.get("decision") == attestation.get("decision")
        and fact.get("provenance_record") == provenance_record
        and fact.get("evidence_revision")
        == attestation.get("evidence_revision")
        and fact.get("verifier_policy_revision")
        == attestation.get("verifier_policy_revision")
        and fact.get("scope") == attestation.get("scope")
        and fact.get("supersedes_event") == attestation.get("supersedes_event")
    )


def _normalise_parameter_path(path):
    """Normalise numeric path segments (for example ``01`` -> ``1``)."""
    if not isinstance(path, str):
        return ""
    return ".".join(
        str(int(part)) if (part.isascii() and part.isdigit()) else part
        for part in path.split(".")
    )


def _evidence_covers_path(item, path):
    scopes = item.get("parameter_paths")
    if not scopes:
        return True
    norm_path = _normalise_parameter_path(path)
    return any(
        norm_path == norm_scope or norm_path.startswith(norm_scope + ".")
        for norm_scope in (_normalise_parameter_path(scope) for scope in scopes)
    )


def _safe_overrides(record):
    """Return valid mapping entries from ``record['parameter_provenance']``."""
    overrides = record.get("parameter_provenance")
    if not isinstance(overrides, dict):
        return {}
    return {
        path: override
        for path, override in overrides.items()
        if isinstance(override, dict)
    }


def _effective_leaf_metadata(record, assessment):
    """Yield each exported path with its effective canonical source and method."""
    overrides = _safe_overrides(record)
    for path in export_ref_leaf_paths(record, include_list_leaves=True):
        override = overrides.get(path, {})
        source = override.get("source", record.get("source"))
        method = override.get(
            "method", record.get("method", assessment.get("method"))
        )
        yield path, source, method


def _evidence_overlaps_path(item, path):
    """Whether ``item`` covers ``path`` or claims any descendant beneath ``path``."""
    if _evidence_covers_path(item, path):
        return True
    prefix = f"{_normalise_parameter_path(path)}."
    return any(
        isinstance(declared, str)
        and _normalise_parameter_path(declared).startswith(prefix)
        for declared in (item.get("parameter_paths") or ())
    )


def _day_profile_coverage(parameter_sources, path, day_keys):
    """Return ``(fully_covered, any_covered, covering_sources)`` for a DayProfile.

    A scalar DayProfile exports one profile-level ``ref`` covering its active
    ``working_day``/``holiday`` scalars. An evidence item may scope the
    profile itself (or an ancestor, or the whole record) or the day leaves
    beneath it. Coverage is complete only when every active day key is
    covered, and consistent only when every covering ``parameter_source``
    (including any child scope under ``path``) agrees on a single source.
    """
    per_day = {
        day_key: [
            item
            for item in parameter_sources
            if _evidence_covers_path(item, f"{path}.{day_key}")
        ]
        for day_key in day_keys
    }
    norm_path = _normalise_parameter_path(path)
    descendant_items = [
        item
        for item in parameter_sources
        if any(
            norm_scope == norm_path or norm_scope.startswith(norm_path + ".")
            for norm_scope in (
                _normalise_parameter_path(scope)
                for scope in (item.get("parameter_paths") or ())
            )
        )
    ]
    all_covering = [item for items in per_day.values() for item in items]
    all_covering.extend(descendant_items)
    any_covered = bool(all_covering)
    fully_covered = bool(day_keys) and all(bool(items) for items in per_day.values())
    covering_sources = {item.get("source") for item in all_covering}
    return fully_covered, any_covered, covering_sources


def _bare_container_coverage(parameter_sources, path, leaf_paths):
    """Return ``(fully_covered, any_covered, covering_sources)`` for a bare container.

    Coverage may be declared at ``path`` (or an ancestor, or unscoped) or via
    complete, consistent leaf-level scopes covering every active leaf under
    ``path`` (for example every hour or weekday). Descendant scopes are also
    included in ``covering_sources`` so conflicting sub-leaf claims cannot
    hide beneath a matching container-level item.
    """
    if leaf_paths:
        per_leaf = {
            leaf: [
                item for item in parameter_sources if _evidence_covers_path(item, leaf)
            ]
            for leaf in leaf_paths
        }
        covered_items = [item for items in per_leaf.values() for item in items]
        fully_covered = all(bool(items) for items in per_leaf.values())
    else:
        covered_items = [
            item for item in parameter_sources if _evidence_covers_path(item, path)
        ]
        fully_covered = bool(covered_items)
    norm_path = _normalise_parameter_path(path)
    descendants = [
        item
        for item in parameter_sources
        if any(
            norm_scope == norm_path or norm_scope.startswith(norm_path + ".")
            for norm_scope in (
                _normalise_parameter_path(scope)
                for scope in (item.get("parameter_paths") or ())
            )
        )
    ]
    all_covering = covered_items + descendants
    return (
        fully_covered,
        bool(all_covering),
        {item.get("source") for item in all_covering},
    )


# Pre-DayProfile mixed-source compilation records whose DayProfile parameters
# predate profile-level `parameter_provenance`. Each entry pins the exact
# canonical record path and revision, the exact reviewed compilation evidence
# item (by id and canonical RFC 8785 revision, binding its source and locators),
# and the reviewed DayProfile exceptions (a source key pins the reviewed
# day-level `parameter_source`, while None marks a compilation-only profile
# with no dedicated `parameter_source`). Any canonical edit changes
# `record_revision` and expires the exception automatically so strict
# alignment takes over.
LEGACY_DAY_PROFILE_EXCEPTIONS = {
    (
        "records/anthropogenic/london--unreferenced",
        "sha256:c707c9fe9232d593b8bf6105fb0eb8746f8ef1fe17fc340a6d6d783405d8ebe0",
    ): {
        "compilation_id": "release-code-11",
        "compilation_revision": (
            "sha256:98db9303570904c5110bad6b5547910d9df326806e1465bff9aca06a0947b0ff"
        ),
        "profiles": {
            "parameters.heat.qf_a": {
                "source": "jarvi2011",
                "evidence_id": "jarvi-vancouver-heat",
                "evidence_revision": (
                    "sha256:5f41c9077282219f1f1d5f78c1abd3731118e501bad42c3d46a7869aca457204"
                ),
            },
            "parameters.heat.qf_b": {
                "source": "jarvi2011",
                "evidence_id": "jarvi-vancouver-heat",
                "evidence_revision": (
                    "sha256:5f41c9077282219f1f1d5f78c1abd3731118e501bad42c3d46a7869aca457204"
                ),
            },
            "parameters.heat.qf_c": {
                "source": "jarvi2011",
                "evidence_id": "jarvi-vancouver-heat",
                "evidence_revision": (
                    "sha256:5f41c9077282219f1f1d5f78c1abd3731118e501bad42c3d46a7869aca457204"
                ),
            },
            "parameters.co2.fcef_v_kgkm": None,
        },
    },
    (
        "records/anthropogenic/swindon--ward2013",
        "sha256:16c214ebf623e75831ee62e35a3a9822a2f10c752486b5600902ac7cf7d269e6",
    ): {
        "compilation_id": "release-code-551",
        "compilation_revision": (
            "sha256:ab089c113ba3529f21d6bc72b3f28c1e50ba1832609b8564f4f1df895cdefe05"
        ),
        "values_evidence": (
            {
                "evidence_id": "release-code-551-precision",
                "evidence_revision": (
                    "sha256:d488ce40dc5d0167786f72bcdb689df67296bd2e044550572b180d46984bc04d"
                ),
                "role": "compilation",
                "source": "umep-dev2016a",
            },
        ),
        "profiles": {
            "parameters.heat.qf_a": {
                "source": "ward2016",
                "evidence_id": "ward-qf-fit",
                "evidence_revision": (
                    "sha256:3f5ac989d7b23d936fbc593a1c3e1933582e9278c9a6345f6996de90d7fbecc3"
                ),
            },
            "parameters.heat.qf_b": {
                "source": "ward2016",
                "evidence_id": "ward-qf-fit",
                "evidence_revision": (
                    "sha256:3f5ac989d7b23d936fbc593a1c3e1933582e9278c9a6345f6996de90d7fbecc3"
                ),
            },
            "parameters.heat.qf_c": {
                "source": "ward2016",
                "evidence_id": "ward-qf-fit",
                "evidence_revision": (
                    "sha256:3f5ac989d7b23d936fbc593a1c3e1933582e9278c9a6345f6996de90d7fbecc3"
                ),
            },
            "parameters.co2.fcef_v_kgkm": {
                "source": "ward2013",
                "evidence_id": "ward-vehicles",
                "evidence_revision": (
                    "sha256:acad64c4d8a88f72fcf7336e46eb412559a52942e743b4ad2ef7eb68002eb816"
                ),
            },
        },
    },
}
_LEGACY_DAY_PROFILE_RECORD_PATHS = frozenset(
    record_path for record_path, _ in LEGACY_DAY_PROFILE_EXCEPTIONS
)


def _legacy_day_profile_exception(record):
    """Return pinned legacy DayProfile spec by canonical identity and revision."""
    record_path = record.get("record")
    if not isinstance(record_path, str) or record_path not in _LEGACY_DAY_PROFILE_RECORD_PATHS:
        return None
    try:
        revision = canonical_revision(record)
    except (TypeError, ValueError, rfc8785.FloatDomainError):
        return None
    return LEGACY_DAY_PROFILE_EXCEPTIONS.get((record_path, revision))


def _has_pinned_evidence_item(items, *, evidence_id, evidence_rev, role, source, unscoped=False):
    """Whether ``items`` contains the exact reviewed evidence object by id and digest."""
    for item in items:
        if (
            item.get("id") != evidence_id
            or item.get("role") != role
            or item.get("source") != source
        ):
            continue
        if unscoped and item.get("parameter_paths"):
            continue
        try:
            if canonical_revision(item) == evidence_rev:
                return True
        except (TypeError, ValueError, rfc8785.FloatDomainError):
            continue
    return False


def _has_pinned_legacy_compilation(items, record, legacy_spec):
    """Whether ``items`` includes the exact reviewed unscoped compilation item."""
    source = record.get("source")
    if source in (None, "unreferenced"):
        return False
    return _has_pinned_evidence_item(
        items,
        evidence_id=legacy_spec["compilation_id"],
        evidence_rev=legacy_spec["compilation_revision"],
        role="compilation",
        source=source,
        unscoped=True,
    )


def _has_pinned_legacy_values_evidence(items, legacy_spec):
    """Whether ``items`` includes every pinned legacy values-only evidence item."""
    return all(
        _has_pinned_evidence_item(
            items,
            evidence_id=spec["evidence_id"],
            evidence_rev=spec["evidence_revision"],
            role=spec["role"],
            source=spec["source"],
        )
        for spec in legacy_spec.get("values_evidence", ())
    )


def _day_profile_conflict_errors(label, record, assessment):
    """Detect contradictory DayProfile parameter_source claims and stray claims.

    Runs independently of ``assessment.method`` and finding conclusions so
    contradictory DayProfile evidence or stray claims on unreferenced profiles
    cannot pass offline validation on unresolved or source-inaccessible
    assessments, while legitimate assessments without ``parameter_source``
    evidence remain valid.
    """
    day_profiles = scalar_day_profile_paths(record)
    bare_containers = bare_parameter_paths(record)
    if not day_profiles and not bare_containers:
        return []
    record_source = record.get("source")
    overrides = _safe_overrides(record)
    all_evidence = assessment.get("evidence", [])
    all_ps = [
        item
        for item in all_evidence
        if item.get("role") == "parameter_source"
    ]
    source_conclusion = (
        assessment.get("findings", {}).get("source", {}).get("conclusion")
    )
    legacy_spec = _legacy_day_profile_exception(record)
    legacy_profiles = legacy_spec["profiles"] if legacy_spec is not None else None
    used_legacy_exception = False
    present_ids = {
        item.get("id") for item in all_evidence if item.get("id") is not None
    }
    if legacy_spec is not None:
        legacy_ps_ids = {
            expected["evidence_id"]
            for expected in legacy_profiles.values()
            if expected is not None
        }
        if present_ids & legacy_ps_ids:
            used_legacy_exception = True

    errors = []
    for path, day_keys in day_profiles.items():
        override = overrides.get(path, {})
        effective_source = override.get("source", record_source)
        effective_method = override.get(
            "method", record.get("method", assessment.get("method"))
        )
        if (
            effective_source in (None, "unreferenced")
            and isinstance(effective_method, str)
            and effective_method in EXTERNAL_METHODS
            and source_conclusion != "correction_required"
        ):
            errors.append(
                f"{label}: unreferenced DayProfile {path!r} cannot use external "
                f"method {effective_method!r} without source correction_required"
            )
        fully_covered, any_all, all_sources = _day_profile_coverage(
            all_ps, path, day_keys
        )
        if not any_all:
            if (
                all_ps
                and source_conclusion != "correction_required"
                and effective_source not in (None, "unreferenced")
                and not (
                    legacy_profiles is not None
                    and path in legacy_profiles
                    and legacy_profiles[path] is None
                )
            ):
                errors.append(
                    f"{label}: incomplete parameter_source coverage for "
                    f"DayProfile {path!r}"
                )
            continue
        if len(all_sources) > 1:
            errors.append(
                f"{label}: contradictory parameter_source evidence for "
                f"DayProfile {path!r}: {sorted(all_sources)}"
            )
            continue
        if legacy_profiles is not None and path in legacy_profiles:
            used_legacy_exception = True
            expected_legacy = legacy_profiles[path]
            if expected_legacy is None:
                errors.append(
                    f"{label}: stray parameter_source evidence for "
                    f"compilation-only DayProfile {path!r}: {sorted(all_sources)}"
                )
            elif all_sources != {expected_legacy["source"]} or not _has_pinned_evidence_item(
                all_ps,
                evidence_id=expected_legacy["evidence_id"],
                evidence_rev=expected_legacy["evidence_revision"],
                role="parameter_source",
                source=expected_legacy["source"],
            ):
                errors.append(
                    f"{label}: DayProfile {path!r} parameter_source "
                    f"{sorted(all_sources)} does not match pinned legacy "
                    f"evidence {expected_legacy['evidence_id']!r}"
                )
            continue
        if source_conclusion == "correction_required":
            continue
        if effective_source in (None, "unreferenced"):
            errors.append(
                f"{label}: stray parameter_source evidence for unreferenced "
                f"DayProfile {path!r}: {sorted(all_sources)}"
            )
            continue
        if not isinstance(effective_source, str):
            continue
        if all_sources != {effective_source}:
            errors.append(
                f"{label}: DayProfile {path!r} parameter_source "
                f"{sorted(all_sources)} conflicts with canonical source "
                f"{effective_source!r}"
            )
            continue
        if not fully_covered:
            errors.append(
                f"{label}: incomplete parameter_source coverage for "
                f"DayProfile {path!r}"
            )
    for bare_path, leaf_paths in sorted(bare_containers.items()):
        fully_covered, any_all, all_sources = _bare_container_coverage(
            all_ps, bare_path, leaf_paths
        )
        if not any_all:
            if (
                all_ps
                and source_conclusion != "correction_required"
                and record_source not in (None, "unreferenced")
            ):
                errors.append(
                    f"{label}: incomplete parameter_source coverage for "
                    f"{bare_path!r}"
                )
            continue
        if len(all_sources) > 1:
            errors.append(
                f"{label}: contradictory parameter_source evidence for "
                f"{bare_path!r}: {sorted(all_sources)}"
            )
            continue
        if source_conclusion == "correction_required":
            continue
        if record_source in (None, "unreferenced"):
            errors.append(
                f"{label}: stray parameter_source evidence for unreferenced "
                f"{bare_path!r}: {sorted(all_sources)}"
            )
            continue
        if isinstance(record_source, str) and all_sources != {record_source}:
            errors.append(
                f"{label}: {bare_path!r} parameter_source "
                f"{sorted(all_sources)} conflicts with canonical source "
                f"{record_source!r}"
            )
            continue
        if not fully_covered:
            errors.append(
                f"{label}: incomplete parameter_source coverage for "
                f"{bare_path!r}"
            )
    if legacy_spec is not None:
        if (
            used_legacy_exception
            or legacy_spec["compilation_id"] in present_ids
        ) and not _has_pinned_legacy_compilation(all_evidence, record, legacy_spec):
            errors.append(
                f"{label}: legacy DayProfile exception requires pinned "
                f"compilation evidence {legacy_spec['compilation_id']!r}"
            )
        values_ids = {
            spec["evidence_id"] for spec in legacy_spec.get("values_evidence", ())
        }
        if (used_legacy_exception or (present_ids & values_ids)) and (
            not _has_pinned_legacy_values_evidence(all_evidence, legacy_spec)
        ):
            errors.append(
                f"{label}: legacy DayProfile exception requires pinned "
                "values compilation evidence"
            )
        if used_legacy_exception:
            checked_legacy_ps = set()
            for expected_legacy in legacy_profiles.values():
                if expected_legacy is None:
                    continue
                key = (
                    expected_legacy["evidence_id"],
                    expected_legacy["evidence_revision"],
                    expected_legacy["source"],
                )
                if key in checked_legacy_ps:
                    continue
                checked_legacy_ps.add(key)
                if not _has_pinned_evidence_item(
                    all_ps,
                    evidence_id=expected_legacy["evidence_id"],
                    evidence_rev=expected_legacy["evidence_revision"],
                    role="parameter_source",
                    source=expected_legacy["source"],
                ):
                    errors.append(
                        f"{label}: legacy DayProfile exception requires pinned "
                        f"parameter_source evidence {expected_legacy['evidence_id']!r}"
                    )
    return errors


def _parameter_source_aligned(record, assessment):
    """Whether every exported citation unit has one honest parameter-source claim."""
    entry_label = record.get("record", "<record>")
    if parameter_provenance_shape_errors(entry_label, record):
        return False
    parameter_sources = [
        item
        for item in assessment.get("evidence", [])
        if item.get("role") == "parameter_source"
    ]
    day_profiles = scalar_day_profile_paths(record)
    bare_containers = bare_parameter_paths(record)
    overrides = _safe_overrides(record)
    if not overrides:
        source = record.get("source")
        method = record.get("method", assessment.get("method"))
        if source == "unreferenced":
            return method in INTERNAL_METHODS and not parameter_sources
        if method not in EXTERNAL_METHODS | INTERNAL_METHODS:
            return False
        if day_profiles:
            for path in export_ref_leaf_paths(record, include_list_leaves=True):
                if path in day_profiles:
                    fully_covered, _, covering_sources = _day_profile_coverage(
                        parameter_sources, path, day_profiles[path]
                    )
                    if not fully_covered or covering_sources != {source}:
                        return False
                else:
                    covering = [
                        item
                        for item in parameter_sources
                        if _evidence_covers_path(item, path)
                    ]
                    overlapping = [
                        item
                        for item in parameter_sources
                        if _evidence_overlaps_path(item, path)
                    ]
                    if (
                        not covering
                        or {item.get("source") for item in overlapping} != {source}
                    ):
                        return False
            for bare_path, leaf_paths in bare_containers.items():
                covered, _, covering_sources = _bare_container_coverage(
                    parameter_sources, bare_path, leaf_paths
                )
                if not covered or covering_sources != {source}:
                    return False
            return True
        return any(
            item.get("source") == source and not item.get("parameter_paths")
            for item in parameter_sources
        )

    legacy_spec = _legacy_day_profile_exception(record)
    if legacy_spec is not None and (
        not _has_pinned_legacy_compilation(
            assessment.get("evidence", []), record, legacy_spec
        )
        or not _has_pinned_legacy_values_evidence(
            assessment.get("evidence", []), legacy_spec
        )
    ):
        return False
    legacy_profiles = legacy_spec["profiles"] if legacy_spec is not None else None

    for path, source, method in _effective_leaf_metadata(record, assessment):
        if method not in EXTERNAL_METHODS | INTERNAL_METHODS:
            return False
        if path in day_profiles:
            fully_covered, any_covered, covering_sources = _day_profile_coverage(
                parameter_sources, path, day_profiles[path]
            )
            if source == "unreferenced":
                if method not in INTERNAL_METHODS or any_covered:
                    return False
                continue
            if legacy_profiles is not None and path in legacy_profiles:
                expected_legacy = legacy_profiles[path]
                if expected_legacy is None:
                    if any_covered:
                        return False
                else:
                    if (
                        not fully_covered
                        or covering_sources != {expected_legacy["source"]}
                        or not _has_pinned_evidence_item(
                            parameter_sources,
                            evidence_id=expected_legacy["evidence_id"],
                            evidence_rev=expected_legacy["evidence_revision"],
                            role="parameter_source",
                            source=expected_legacy["source"],
                        )
                    ):
                        return False
                continue
            if not fully_covered or covering_sources != {source}:
                return False
            continue
        covering = [
            item for item in parameter_sources if _evidence_covers_path(item, path)
        ]
        overlapping = [
            item for item in parameter_sources if _evidence_overlaps_path(item, path)
        ]
        if source == "unreferenced":
            if method not in INTERNAL_METHODS or overlapping:
                return False
        elif not covering or any(item.get("source") != source for item in overlapping):
            return False
    rec_source = record.get("source")
    rec_method = record.get("method", assessment.get("method"))
    for bare_path, leaf_paths in bare_containers.items():
        covered, any_covered, covering_sources = _bare_container_coverage(
            parameter_sources, bare_path, leaf_paths
        )
        if rec_source == "unreferenced":
            if rec_method not in INTERNAL_METHODS or any_covered:
                return False
        elif not covered or covering_sources != {rec_source}:
            return False
    return True


def _has_non_empty_note(value):
    return isinstance(value, str) and bool(value.strip())


def _internal_profile_override_documented(assessment, finding):
    """Whether the sidecar explicitly documents an internal DayProfile override."""
    return (
        isinstance(assessment, dict)
        and isinstance(finding, dict)
        and _has_non_empty_note(assessment.get("scientific_note"))
        and _has_non_empty_note(finding.get("note"))
    )


def _finding_covers_day_profiles(
    record, assessment, finding, scope=None, *, require_explicit_evidence=False
):
    """Whether a supported finding cites covering evidence and has no DayProfile conflicts."""
    day_profiles = scalar_day_profile_paths(record)
    bare_containers = bare_parameter_paths(record)
    if not day_profiles and not bare_containers:
        return True
    record_source = record.get("source")
    overrides = _safe_overrides(record)
    all_evidence = assessment.get("evidence", [])
    evidence_by_id = {
        item.get("id"): item
        for item in all_evidence
        if item.get("id") is not None
    }
    cited_items = [
        evidence_by_id[eid]
        for eid in finding.get("evidence_ids", [])
        if eid in evidence_by_id
    ]
    cited_ps = [
        item for item in cited_items if item.get("role") == "parameter_source"
    ]
    all_ps = [
        item for item in all_evidence if item.get("role") == "parameter_source"
    ]
    findings = assessment.get("findings", {})
    source_conclusion = findings.get("source", {}).get("conclusion")
    values_conclusion = findings.get("values", {}).get("conclusion")
    for path in day_profiles:
        if path not in overrides:
            continue
        override = overrides[path]
        ovr_source = override.get("source", record_source)
        ovr_method = override.get(
            "method", record.get("method", assessment.get("method"))
        )
        if (
            ovr_source in (None, "unreferenced")
            and isinstance(ovr_method, str)
            and ovr_method in INTERNAL_METHODS
            and not _internal_profile_override_documented(assessment, finding)
        ):
            return False
    legacy_spec = _legacy_day_profile_exception(record)
    if (
        scope == "method"
        and assessment.get("status") in {"unresolved", "source_inaccessible"}
        and source_conclusion in {"unresolved", "source_inaccessible"}
        and values_conclusion in {"unresolved", "source_inaccessible"}
        and not all_ps
    ):
        method_items = [
            item
            for item in cited_items
            if item.get("role") in UNRESOLVED_METHOD_EVIDENCE_ROLES
        ]
        if not method_items:
            return False
        if legacy_spec is not None and not _has_pinned_legacy_compilation(
            method_items, record, legacy_spec
        ):
            return False
        if not all(
            _day_profile_coverage(method_items, dp_path, day_keys)[0]
            for dp_path, day_keys in day_profiles.items()
        ):
            return False
        if not all(
            _bare_container_coverage(method_items, bare_path, leaf_paths)[0]
            for bare_path, leaf_paths in bare_containers.items()
        ):
            return False
        return all(
            any(_evidence_covers_path(item, p) for item in method_items)
            for p, ovr in overrides.items()
            if "method" in ovr and p not in day_profiles
        )
    source_correction_pending = (
        source_conclusion == "correction_required" and scope != "source"
    )
    if legacy_spec is not None:
        if not _has_pinned_legacy_compilation(cited_items, record, legacy_spec):
            return False
        if not _has_pinned_legacy_values_evidence(all_evidence, legacy_spec):
            return False
        if scope == "values" and not _has_pinned_legacy_values_evidence(
            cited_items, legacy_spec
        ):
            return False
    legacy_profiles = legacy_spec["profiles"] if legacy_spec is not None else None
    for path, day_keys in day_profiles.items():
        override = overrides.get(path, {})
        source = override.get("source", record_source)
        effective_method = override.get(
            "method", record.get("method", assessment.get("method"))
        )
        # Check assessment-wide DayProfile conflicts independently of
        # assessment.method, including internally sourced (unreferenced)
        # profiles which require an internal method and zero covering
        # parameter_source items unless source correction is pending.
        if (source is not None and not isinstance(source, str)) or (
            effective_method is not None and not isinstance(effective_method, str)
        ):
            return False
        _, any_all, all_sources = _day_profile_coverage(all_ps, path, day_keys)
        if len(all_sources) > 1:
            return False
        if legacy_profiles is not None and path in legacy_profiles:
            expected_legacy = legacy_profiles[path]
            if expected_legacy is None:
                if any_all:
                    return False
                continue
            expected_source = expected_legacy["source"]
            if any_all and all_sources != {expected_source}:
                return False
            fully_covered, _, covering_sources = _day_profile_coverage(
                cited_ps, path, day_keys
            )
            if (
                not fully_covered
                or covering_sources != {expected_source}
                or not _has_pinned_evidence_item(
                    cited_ps,
                    evidence_id=expected_legacy["evidence_id"],
                    evidence_rev=expected_legacy["evidence_revision"],
                    role="parameter_source",
                    source=expected_source,
                )
            ):
                return False
            continue
        if source_correction_pending:
            if any_all:
                fully_covered, _, covering_sources = _day_profile_coverage(
                    cited_ps, path, day_keys
                )
                if not fully_covered or covering_sources != all_sources:
                    return False
                continue
            if source in (None, "unreferenced"):
                if require_explicit_evidence or effective_method not in INTERNAL_METHODS:
                    return False
                continue
            return False
        if source in (None, "unreferenced"):
            if (
                require_explicit_evidence
                or any_all
                or effective_method not in INTERNAL_METHODS
            ):
                return False
            continue
        if any_all and all_sources != {source}:
            return False
        fully_covered, _, covering_sources = _day_profile_coverage(
            cited_ps, path, day_keys
        )
        if not fully_covered or covering_sources != {source}:
            return False
    rec_method = record.get("method", assessment.get("method"))
    if scope in ("source", "values") or scope is None:
        for bare_path, leaf_paths in bare_containers.items():
            if (record_source is not None and not isinstance(record_source, str)) or (
                rec_method is not None and not isinstance(rec_method, str)
            ):
                return False
            _, any_all, all_sources = _bare_container_coverage(
                all_ps, bare_path, leaf_paths
            )
            if len(all_sources) > 1:
                return False
            if source_correction_pending:
                if any_all:
                    covered, _, covering_sources = _bare_container_coverage(
                        cited_ps, bare_path, leaf_paths
                    )
                    if not covered or covering_sources != all_sources:
                        return False
                    continue
                if record_source in (None, "unreferenced"):
                    if require_explicit_evidence or rec_method not in INTERNAL_METHODS:
                        return False
                    continue
                return False
            if record_source in (None, "unreferenced"):
                if (
                    require_explicit_evidence
                    or any_all
                    or rec_method not in INTERNAL_METHODS
                ):
                    return False
                continue
            if any_all and all_sources != {record_source}:
                return False
            covered, _, covering_sources = _bare_container_coverage(
                cited_ps, bare_path, leaf_paths
            )
            if not covered or covering_sources != {record_source}:
                return False
    if day_profiles and (scope in ("source", "values") or scope is None):
        for leaf_path, leaf_source, leaf_method in _effective_leaf_metadata(
            record, assessment
        ):
            if leaf_path in day_profiles:
                continue
            if (leaf_source is not None and not isinstance(leaf_source, str)) or (
                leaf_method is not None and not isinstance(leaf_method, str)
            ):
                return False
            overlapping = [
                item for item in all_ps if _evidence_overlaps_path(item, leaf_path)
            ]
            all_sources = {item.get("source") for item in overlapping}
            if len(all_sources) > 1:
                return False
            cited_covering = [
                item for item in cited_ps if _evidence_covers_path(item, leaf_path)
            ]
            cited_sources = {item.get("source") for item in cited_covering}
            if source_correction_pending:
                if overlapping:
                    if not cited_covering or cited_sources != all_sources:
                        return False
                    continue
                if leaf_source in (None, "unreferenced"):
                    if require_explicit_evidence or leaf_method not in INTERNAL_METHODS:
                        return False
                    continue
                return False
            if leaf_source in (None, "unreferenced"):
                if (
                    require_explicit_evidence
                    or overlapping
                    or leaf_method not in INTERNAL_METHODS
                ):
                    return False
                continue
            if overlapping and all_sources != {leaf_source}:
                return False
            if not cited_covering or cited_sources != {leaf_source}:
                return False
    if scope == "method":
        for ovr_path, ovr in overrides.items():
            if "method" not in ovr or ovr_path in day_profiles:
                continue
            ovr_method = ovr["method"]
            ovr_source = ovr.get("source", record_source)
            if not isinstance(ovr_method, str) or (
                ovr_source is not None and not isinstance(ovr_source, str)
            ):
                return False
            if ovr_source in (None, "unreferenced") and ovr_method in INTERNAL_METHODS:
                continue
            if source_correction_pending:
                if not any(_evidence_covers_path(item, ovr_path) for item in cited_ps):
                    return False
                continue
            if not any(
                item.get("source") == ovr_source
                and _evidence_covers_path(item, ovr_path)
                for item in cited_ps
            ):
                return False
    return True


def _supported_findings_cover_day_profiles(record, assessment):
    findings = assessment.get("findings", {})
    for scope in ("source", "values", "method"):
        finding = findings.get(scope, {})
        if finding.get("conclusion") == "supported" and not _finding_covers_day_profiles(
            record, assessment, finding, scope=scope
        ):
            return False
    return True


def _record_has_published_parameter_source(record, assessment):
    if any(
        source not in (None, "unreferenced")
        for _, source, _ in _effective_leaf_metadata(record, assessment)
    ):
        return True
    return bool(bare_parameter_paths(record)) and record.get("source") not in (
        None,
        "unreferenced",
    )


def _review_type(sidecar):
    """Return the explicit review layer; old sidecars are evidence reviews."""
    return sidecar.get("review_type", "evidence")


def _has_active_parameters(record):
    """Whether ``record`` declares any parameter keys outside top-level ``context``."""
    params = record.get("parameters")
    if not isinstance(params, dict):
        return bool(params)
    return any(key != "context" for key in params)


def _record_declares_scope(record, scope):
    """Whether an entry declares an optional scope on its envelope or a parameter override."""
    if record.get(scope) is not None:
        return True
    return any(
        override.get(scope) is not None
        for override in _safe_overrides(record).values()
    )


def _scope_finding_covers_overrides(record, assessment, finding, scope):
    """Whether a supported scope finding cites covering evidence for every override declaring it."""
    overridden_paths = [
        path
        for path, ovr in _safe_overrides(record).items()
        if ovr.get(scope) is not None
    ]
    if not overridden_paths:
        return True
    if not isinstance(finding, dict):
        return False
    evidence_by_id = {
        item.get("id"): item
        for item in assessment.get("evidence", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    cited = [
        evidence_by_id[eid]
        for eid in (finding.get("evidence_ids") or ())
        if isinstance(eid, str) and eid in evidence_by_id
    ]
    day_profiles = scalar_day_profile_paths(record)
    for path in overridden_paths:
        if path in day_profiles:
            if not _day_profile_coverage(cited, path, day_profiles[path])[0]:
                return False
        elif not any(_evidence_covers_path(item, path) for item in cited):
            return False
    return True


def signoff_eligible(sidecar, record):
    """Whether human attestations are allowed to affect the record state."""
    if not isinstance(sidecar, dict) or not isinstance(record, dict):
        return False
    assessment = sidecar.get("assessment", {})
    if assessment.get("status") != "agent_assessed":
        return False
    findings = assessment.get("findings", {})
    if not findings or any(
        finding.get("conclusion") not in SIGNOFF_FINDINGS
        for finding in findings.values()
    ):
        return False
    for scope in ("urban_setting", "applicable_scale"):
        if _record_declares_scope(record, scope) and (
            findings.get(scope, {}).get("conclusion") != "supported"
            or not _scope_finding_covers_overrides(
                record, assessment, findings[scope], scope
            )
        ):
            return False
    review_type = _review_type(sidecar)
    entry_label = record.get("record") or record.get("archetype") or "<entry>"
    if parameter_structure_errors(entry_label, record) or parameter_provenance_shape_errors(
        entry_label, record
    ):
        return False
    if findings.get("method", {}).get("conclusion") != "supported":
        return False
    if review_type == "evidence":
        values_conclusion = findings.get("values", {}).get("conclusion")
        values_supported = values_conclusion == "supported" or (
            # A deliberate no-active-parameter adapter row is attestable
            # as an adapter: values cannot be supported because there are
            # no active values to support.
            values_conclusion == "not_applicable"
            and not record.get("parameters")
        )
        if not values_supported:
            return False
    if review_type == "evidence" and _record_has_published_parameter_source(
        record, assessment
    ) and findings.get("source", {}).get("conclusion") != "supported":
        return False
    try:
        revisions_are_current = (
            sidecar.get("record_revision") == canonical_revision(record)
            and assessment.get("evidence_revision") == evidence_revision(sidecar)
        )
    except (KeyError, TypeError, ValueError, rfc8785.FloatDomainError):
        return False
    if not revisions_are_current:
        return False
    if review_type == "composition":
        if _has_active_parameters(record) and (
            findings.get("values", {}).get("conclusion") != "supported"
        ):
            return False
        if scalar_day_profile_paths(record) or bare_parameter_paths(record):
            if _day_profile_conflict_errors(entry_label, record, assessment):
                return False
            if not _finding_covers_day_profiles(
                record,
                assessment,
                findings.get("values", {}),
                scope="values",
                require_explicit_evidence=True,
            ):
                return False
        return assessment.get("method") == "assembled"
    return _parameter_source_aligned(
        record, assessment
    ) and _supported_findings_cover_day_profiles(record, assessment)


def derive_verification_state(
    sidecar,
    record,
    *,
    policy=None,
    authenticated_events=None,
    records=None,
    sources=None,
    places=None,
    sidecars=None,
):
    """Derive the record state from trusted inputs.

    ``authenticated_events`` maps ``(kind, id)`` pairs to event facts verified
    through GitHub by infrastructure outside the offline checker.  Each fact
    supplies the event identity, signed decision payload, author, timestamp,
    URL and repository; every field must match the attestation. ``policy`` has
    a revision, a positive
    ``required_signoffs`` count, non-empty ``required_scopes``, and a
    ``verifiers`` mapping from GitHub handles to immutable numeric user IDs and
    allowed scopes. Missing trust inputs always yield ``awaiting_signoff`` for
    an otherwise eligible assessment. Current record, source and place
    registries plus the complete sidecar snapshot are also required. The
    snapshot must pass the same schema, reference, revision and graph checks
    used by ``make check``; stale or checker-invalid evidence can never produce
    ``verified``.
    """
    if sidecar is None:
        return "unaudited"
    if not isinstance(sidecar, dict):
        return "unresolved"
    assessment = sidecar.get("assessment", {})
    provenance_record = sidecar.get("provenance_record")
    if (
        not isinstance(sidecars, dict)
        or sidecars.get(provenance_record) != sidecar
        or not all(
            isinstance(value, dict) for value in (records, sources, places)
        )
        or check_provenance(records, sources, places, sidecars)
    ):
        return "unresolved"
    status = assessment.get("status")
    if status in {"unresolved", "source_inaccessible", "curation_required"}:
        return status
    if status != "agent_assessed":
        return "unresolved"
    if not signoff_eligible(sidecar, record):
        return "agent_assessed"
    if not _dependencies_are_current(
        sidecar, record, records, sources, places
    ):
        return "agent_assessed"
    if not policy:
        return "awaiting_signoff"
    policy_revision = policy.get("revision")
    required = policy.get("required_signoffs")
    required_scopes = policy.get("required_scopes")
    verifiers = policy.get("verifiers", {})
    if (
        not policy_revision
        or not isinstance(required, int)
        or isinstance(required, bool)
        or required < 1
        or not isinstance(required_scopes, (list, tuple, set, frozenset))
        or not required_scopes
        or not all(isinstance(scope, str) for scope in required_scopes)
        or not isinstance(verifiers, dict)
    ):
        return "awaiting_signoff"

    required_scopes = set(required_scopes)
    allowed_by_verifier = {}
    for handle, verifier in verifiers.items():
        if not isinstance(verifier, dict):
            continue
        scopes = verifier.get("scopes")
        user_id = verifier.get("github_user_id")
        if (
            isinstance(user_id, int)
            and not isinstance(user_id, bool)
            and isinstance(scopes, (list, tuple, set, frozenset))
            and all(isinstance(scope, str) for scope in scopes)
        ):
            allowed_by_verifier[_normalise_handle(handle)] = {
                "github_user_id": user_id,
                "scopes": set(scopes),
            }
    authenticated_events = authenticated_events or {}
    attestations = sidecar.get("verification", {}).get("attestations", [])
    event_keys = [_event_key(item) for item in attestations]
    if (
        any(key is None for key in event_keys)
        or len(set(event_keys)) != len(event_keys)
        or _attestation_supersession_errors(attestations)
    ):
        return "awaiting_signoff"
    event_key_set = set(event_keys)
    for attestation, key in zip(attestations, event_keys):
        target = attestation.get("supersedes_event")
        if target:
            target_key = (target.get("kind"), target.get("id"))
            if target_key == key or target_key not in event_key_set:
                return "awaiting_signoff"

    current = {}
    for attestation in attestations:
        key = _event_key(attestation)
        if key is None:
            continue
        if not _event_url_matches(attestation):
            continue
        fact = authenticated_events.get(key)
        if not _event_fact_matches(
            attestation, fact, sidecar.get("provenance_record")
        ):
            continue
        if attestation.get("evidence_revision") != assessment.get(
            "evidence_revision"
        ):
            continue
        if attestation.get("verifier_policy_revision") != policy_revision:
            continue
        verifier = _normalise_handle(attestation.get("verifier"))
        verifier_policy = allowed_by_verifier.get(verifier, {})
        scope = attestation.get("scope")
        if (
            scope not in required_scopes
            or attestation.get("verifier_id")
            != verifier_policy.get("github_user_id")
            or scope not in verifier_policy.get("scopes", set())
        ):
            continue
        current[key] = attestation

    superseded = {
        (target.get("kind"), target.get("id"))
        for attestation in current.values()
        if (target := attestation.get("supersedes_event"))
    }
    effective = {
        key: attestation
        for key, attestation in current.items()
        if key not in superseded and attestation.get("decision") != "withdrawn"
    }

    decisions = {item.get("decision") for item in effective.values()}
    if decisions & {"changes_requested", "unresolved", "curation_required"}:
        return "awaiting_signoff"
    signed = {
        item.get("verifier_id")
        for item in effective.values()
        if item.get("decision") == "verified"
    }
    covered_scopes = {
        item.get("scope")
        for item in effective.values()
        if item.get("decision") == "verified"
    }
    if len(signed) >= required and required_scopes <= covered_scopes:
        return "verified"
    return "awaiting_signoff"


def _iter_entry_refs(value):
    """Yield record/archetype references nested in a composition mapping."""
    if isinstance(value, dict):
        for child in value.values():
            yield from _iter_entry_refs(child)
    elif isinstance(value, str) and value.startswith(("records/", "archetypes/")):
        yield value


def _dependency_keys(record, assessment, review_type="evidence"):
    source_keys = set()
    if record.get("source") not in (None, "unreferenced"):
        source_keys.add(record["source"])
    place_keys = {record["place"]} if record.get("place") else set()
    for override in _safe_overrides(record).values():
        override_source = override.get("source")
        if isinstance(override_source, str) and override_source != "unreferenced":
            source_keys.add(override_source)
        override_place = override.get("place")
        if isinstance(override_place, str) and override_place:
            place_keys.add(override_place)
    record_paths = set()
    for item in assessment.get("evidence", []):
        if "source" in item:
            source_keys.add(item["source"])
        if "record" in item:
            record_paths.add(item["record"])
    for attempt in assessment.get("attempted_sources", []):
        if "source" in attempt:
            source_keys.add(attempt["source"])
    for finding in assessment.get("findings", {}).values():
        record_paths.update(finding.get("related_records", []))
    if review_type == "composition":
        record_paths.update(_iter_entry_refs(record.get("uses", {})))
    return source_keys, place_keys, record_paths


def _dependencies_are_current(sidecar, record, records, sources, places):
    """Whether every declared scientific dependency matches current content."""
    if not all(isinstance(value, dict) for value in (records, sources, places)):
        return False
    if records.get(sidecar.get("provenance_record")) != record:
        return False
    assessment = sidecar.get("assessment", {})
    source_keys, place_keys, record_paths = _dependency_keys(
        record, assessment, _review_type(sidecar)
    )
    dependencies = sidecar.get("dependency_revisions", {})
    sections = (
        (dependencies.get("sources", {}), source_keys, sources),
        (dependencies.get("places", {}), place_keys, places),
        (dependencies.get("records", {}), record_paths, records),
    )
    for actual, expected, registry in sections:
        if set(actual) != expected or not expected <= set(registry):
            return False
        try:
            if any(actual[key] != canonical_revision(registry[key]) for key in expected):
                return False
        except (TypeError, ValueError, rfc8785.FloatDomainError):
            return False
    return True


def _check_dependency_section(label, actual, expected, registry):
    errors = []
    actual_keys = set(actual)
    if actual_keys != expected:
        missing = sorted(expected - actual_keys)
        extra = sorted(actual_keys - expected)
        if missing:
            errors.append(f"{label}: missing dependency revisions {missing}")
        if extra:
            errors.append(f"{label}: unexplained dependency revisions {extra}")
    for key in sorted(actual_keys & set(registry)):
        try:
            wanted = canonical_revision(registry[key])
        except (TypeError, ValueError, rfc8785.FloatDomainError) as exc:
            errors.append(f"{label}.{key}: cannot fingerprint dependency: {exc}")
            continue
        if actual[key] != wanted:
            errors.append(f"{label}.{key}: dependency revision is stale")
    return errors


def _find_cycles(graph):
    errors = []
    state = {}
    stack = []

    def visit(node):
        state[node] = 1
        stack.append(node)
        for target in sorted(graph.get(node, ())):
            if target not in graph:
                continue
            if state.get(target) == 1:
                start = stack.index(target)
                cycle = stack[start:] + [target]
                errors.append("derivation cycle: " + " -> ".join(cycle))
            elif state.get(target) is None:
                visit(target)
        stack.pop()
        state[node] = 2

    for node in sorted(graph):
        if state.get(node) is None:
            visit(node)
    return errors


def _event_label(key):
    return f"{key[0]}:{key[1]}"


def _parse_rfc3339(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _attestation_supersession_errors(attestations):
    """Validate immutable attestation replacement links."""
    errors = []
    by_key = {
        key: item
        for item in attestations
        if (key := _event_key(item)) is not None
    }
    graph = {}
    for key, item in by_key.items():
        supersedes = item.get("supersedes_event")
        if not supersedes:
            continue
        target = (supersedes.get("kind"), supersedes.get("id"))
        graph[key] = target
        if target not in by_key:
            continue
        previous = by_key[target]
        if (
            _normalise_handle(previous.get("verifier"))
            != _normalise_handle(item.get("verifier"))
            or previous.get("verifier_id") != item.get("verifier_id")
        ):
            errors.append(
                f"attestation {_event_label(key)} cannot supersede another verifier"
            )
        if previous.get("scope") != item.get("scope"):
            errors.append(
                f"attestation {_event_label(key)} cannot change review scope"
            )
        try:
            is_later = _parse_rfc3339(item["signed_at"]) > _parse_rfc3339(
                previous["signed_at"]
            )
        except (KeyError, TypeError, ValueError):
            # Date-time shape is reported by the JSON Schema validator.
            is_later = True
        if not is_later:
            errors.append(
                f"attestation {_event_label(key)} must be later than the event "
                "it supersedes"
            )

    state = {}
    stack = []

    def visit(node):
        state[node] = 1
        stack.append(node)
        target = graph.get(node)
        if target in graph:
            if state.get(target) == 1:
                start = stack.index(target)
                cycle = stack[start:] + [target]
                errors.append(
                    "attestation supersession cycle: "
                    + " -> ".join(_event_label(key) for key in cycle)
                )
            elif state.get(target) is None:
                visit(target)
        stack.pop()
        state[node] = 2

    for node in graph:
        if state.get(node) is None:
            visit(node)
    return errors


def check_provenance(records, sources, places, sidecars, schema=None):
    """Return offline structural and semantic errors for provenance sidecars."""
    if schema is None:
        schema = yaml.safe_load(SCHEMA_PATH.read_text())
    Draft202012Validator.check_schema(schema)
    errors = []
    derivations = {}
    attestation_events = {}

    for sidecar_path, sidecar in sorted(sidecars.items()):
        label = f"provenance/{sidecar_path}"
        if not isinstance(sidecar, dict):
            errors.append(f"{label}: sidecar must be a mapping")
            continue
        schema_errors = list(_schema_errors(sidecar, schema))
        errors.extend(f"{label}: {message}" for message in schema_errors)
        if schema_errors:
            # Semantic checks assume the schema-established container types.
            # A malformed fixture must be reported, never crash the checker.
            continue

        declared = sidecar.get("provenance_record")
        if declared != sidecar_path:
            errors.append(
                f"{label}: provenance_record {declared!r} != file location"
            )
        record = records.get(declared)
        review_type = _review_type(sidecar)
        expected_prefix = "archetypes/" if review_type == "composition" else "records/"
        if not isinstance(record, dict) or not str(declared).startswith(expected_prefix):
            errors.append(
                f"{label}: unresolved {review_type} entry {declared!r}"
            )
            continue
        assessment = sidecar.get("assessment")
        if not isinstance(assessment, dict):
            continue

        try:
            wanted_record_revision = canonical_revision(record)
        except (TypeError, ValueError, rfc8785.FloatDomainError) as exc:
            errors.append(f"{label}: cannot fingerprint evidence record: {exc}")
            continue
        if sidecar.get("record_revision") != wanted_record_revision:
            errors.append(f"{label}: record_revision is stale")

        evidence_by_id = {}
        input_records = set()
        documented_components = set()
        for item in assessment.get("evidence", []):
            evidence_id = item.get("id")
            if evidence_id in evidence_by_id:
                errors.append(f"{label}: duplicate evidence id {evidence_id!r}")
            evidence_by_id[evidence_id] = item
            source_key = item.get("source")
            if source_key is not None and source_key not in sources:
                errors.append(f"{label}: evidence source {source_key!r} unresolved")
            record_ref = item.get("record")
            if record_ref is not None:
                if record_ref not in records:
                    errors.append(f"{label}: evidence record {record_ref!r} unresolved")
                if record_ref == declared:
                    errors.append(f"{label}: evidence record self-reference")
                if item.get("role") == "input":
                    input_records.add(record_ref)
                if item.get("role") == "component":
                    documented_components.add(record_ref)
            for parameter_path in item.get("parameter_paths", []):
                if not _parameter_path_exists(record, parameter_path):
                    errors.append(
                        f"{label}: evidence {evidence_id!r} parameter path "
                        f"{parameter_path!r} is not present in the reviewed entry"
                    )
        if review_type == "composition":
            component_refs = set(_iter_entry_refs(record.get("uses", {})))
            if documented_components != component_refs:
                missing = sorted(component_refs - documented_components)
                extra = sorted(documented_components - component_refs)
                if missing:
                    errors.append(
                        f"{label}: undocumented composition components {missing}"
                    )
                if extra:
                    errors.append(
                        f"{label}: component evidence not used by composite {extra}"
                    )
        derivations[declared] = input_records
        derivation = assessment.get("derivation", {})
        derivation_kind = derivation.get("kind")
        external_input_ids = set()
        for external_input in derivation.get("external_inputs", []):
            input_id = external_input.get("id")
            if input_id in external_input_ids:
                errors.append(
                    f"{label}: duplicate external derivation input {input_id!r}"
                )
            external_input_ids.add(input_id)
            evidence_id = external_input.get("evidence_id")
            evidence_item = evidence_by_id.get(evidence_id)
            if evidence_item is None:
                errors.append(
                    f"{label}: external input {input_id!r} references unknown "
                    f"evidence id {evidence_id!r}"
                )
            elif (
                evidence_item.get("source") is None
                or evidence_item.get("role") != "input_data"
            ):
                errors.append(
                    f"{label}: external input {input_id!r} must reference "
                    "source evidence with role 'input_data'"
                )
        if derivation_kind in {"arithmetic_mean", "weighted_mean"}:
            if len(input_records) + len(external_input_ids) < 2:
                errors.append(
                    f"{label}: {derivation_kind} requires two distinct inputs"
                )

        findings = assessment.get("findings", {})
        for optional_scope in ("urban_setting", "applicable_scale"):
            if (
                _record_declares_scope(record, optional_scope)
                and optional_scope not in findings
            ):
                errors.append(
                    f"{label}: entry declares {optional_scope} but assessment "
                    f"has no {optional_scope} finding"
                )
            elif (
                _record_declares_scope(record, optional_scope)
                and findings[optional_scope].get("conclusion") == "not_applicable"
            ):
                errors.append(
                    f"{label}: declared {optional_scope} cannot be not_applicable"
                )
            elif (
                _record_declares_scope(record, optional_scope)
                and findings[optional_scope].get("conclusion") == "supported"
                and not _scope_finding_covers_overrides(
                    record, assessment, findings[optional_scope], optional_scope
                )
            ):
                errors.append(
                    f"{label}: supported {optional_scope} finding does not cite "
                    "covering evidence for overridden parameters"
                )
        for scope, finding in findings.items():
            for evidence_id in finding.get("evidence_ids", []):
                if evidence_id not in evidence_by_id:
                    errors.append(
                        f"{label}: finding {scope!r} references unknown "
                        f"evidence id {evidence_id!r}"
                    )
            for record_ref in finding.get("related_records", []):
                if record_ref not in records:
                    errors.append(
                        f"{label}: finding {scope!r} related record "
                        f"{record_ref!r} unresolved"
                    )
                if record_ref == declared:
                    errors.append(
                        f"{label}: finding {scope!r} related record self-reference"
                    )

        # A publication that only used the stored value is not evidence of
        # where the value came from: it cannot settle a source finding, and
        # (not being a parameter_source) it never covers a leaf for sign-off.
        source_finding = findings.get("source", {})
        if source_finding.get("conclusion") == "supported":
            for evidence_id in source_finding.get("evidence_ids", []):
                if evidence_by_id.get(evidence_id, {}).get("role") == "application":
                    errors.append(
                        f"{label}: supported source finding cites application "
                        f"evidence {evidence_id!r}; a publication that used the "
                        "value does not support its source"
                    )

        method = assessment.get("method")
        if (
            derivation_kind
            in {"arithmetic_mean", "weighted_mean", "scaled", "other"}
            and method != "calculated"
        ):
            errors.append(
                f"{label}: internal derivation {derivation_kind!r} requires "
                "method 'calculated'"
            )
        if derivation_kind == "regression" and method != "fitted":
            errors.append(f"{label}: regression derivation requires method 'fitted'")
        errors.extend(
            f"{label}: {message}"
            for message in parameter_structure_errors(declared, record)
        )
        errors.extend(
            f"{label}: {message}"
            for message in parameter_provenance_shape_errors(
                declared, record, sources=sources, places=places
            )
        )
        if (
            review_type == "composition"
            and _has_active_parameters(record)
            and findings.get("values", {}).get("conclusion") == "not_applicable"
        ):
            errors.append(
                f"{label}: composition with own parameters cannot mark values "
                "'not_applicable'"
            )
        if review_type == "composition" and (
            scalar_day_profile_paths(record) or bare_parameter_paths(record)
        ):
            values_finding = findings.get("values", {})
            if values_finding.get("conclusion") == "supported" and (
                _day_profile_conflict_errors(label, record, assessment)
                or not _finding_covers_day_profiles(
                    record,
                    assessment,
                    values_finding,
                    scope="values",
                    require_explicit_evidence=True,
                )
            ):
                errors.append(
                    f"{label}: composition supported values finding does not cite "
                    "covering evidence for own scalar DayProfiles"
                )
        if review_type == "evidence":
            if (
                _record_has_published_parameter_source(record, assessment)
                and findings.get("source", {}).get("conclusion") == "not_applicable"
            ):
                errors.append(
                    f"{label}: entry has a published parameter source and cannot "
                    "mark source 'not_applicable'"
                )
            if scalar_day_profile_paths(record) or bare_parameter_paths(record):
                errors.extend(
                    _day_profile_conflict_errors(label, record, assessment)
                )
                for scope in ("source", "values", "method"):
                    finding = findings.get(scope, {})
                    if (
                        finding.get("conclusion") == "supported"
                        and not _finding_covers_day_profiles(
                            record, assessment, finding, scope=scope
                        )
                    ):
                        errors.append(
                            f"{label}: supported {scope} finding does not cite "
                            "covering evidence, omits internal override "
                            "justification, or conflicts with DayProfile "
                            "parameter_source evidence"
                        )
        if review_type == "evidence" and method in EXTERNAL_METHODS | INTERNAL_METHODS:
            if _record_has_published_parameter_source(record, assessment):
                for scope in ("source", "values", "method"):
                    finding = findings.get(scope, {})
                    if finding.get("conclusion") in {
                        "supported",
                        "contradicted",
                        "correction_required",
                    } and not finding.get("evidence_ids"):
                        errors.append(
                            f"{label}: definitive {scope} finding requires "
                            "evidence_ids"
                        )
            has_parameter_source = any(
                item.get("role") == "parameter_source"
                for item in assessment.get("evidence", [])
            )
            source_conclusion = findings.get("source", {}).get("conclusion")
            values_conclusion = findings.get("values", {}).get("conclusion")
            unresolved_without_ps = (
                bool(scalar_day_profile_paths(record))
                and assessment.get("status") in {"unresolved", "source_inaccessible"}
                and source_conclusion in {"unresolved", "source_inaccessible"}
                and values_conclusion in {"unresolved", "source_inaccessible"}
                and not has_parameter_source
            )
            if not unresolved_without_ps and not _parameter_source_aligned(
                record, assessment
            ):
                if source_conclusion != "correction_required":
                    errors.append(
                        f"{label}: parameter_source does not match effective "
                        "parameter sources; source finding must be "
                        "correction_required"
                    )
        record_method = record.get("method") if review_type == "evidence" else None
        if record_method and method and record_method != method:
            if findings.get("method", {}).get("conclusion") not in {
                "contradicted",
                "correction_required",
            }:
                errors.append(
                    f"{label}: assessment method {method!r} differs from record.method "
                    f"{record_method!r} without a blocking method finding"
                )

        dependencies = sidecar.get("dependency_revisions", {})
        source_keys, place_keys, record_paths = _dependency_keys(
            record, assessment, review_type
        )
        for key in sorted(source_keys - set(sources)):
            errors.append(f"{label}: dependency source {key!r} unresolved")
        for key in sorted(place_keys - set(places)):
            errors.append(f"{label}: dependency place {key!r} unresolved")
        for key in sorted(record_paths - set(records)):
            errors.append(f"{label}: dependency record {key!r} unresolved")
        errors.extend(
            f"{label}: {message}"
            for message in _check_dependency_section(
                "sources",
                dependencies.get("sources", {}),
                source_keys,
                sources,
            )
        )
        errors.extend(
            f"{label}: {message}"
            for message in _check_dependency_section(
                "places",
                dependencies.get("places", {}),
                place_keys,
                places,
            )
        )
        errors.extend(
            f"{label}: {message}"
            for message in _check_dependency_section(
                "records",
                dependencies.get("records", {}),
                record_paths,
                records,
            )
        )

        try:
            wanted_evidence_revision = evidence_revision(sidecar)
        except (KeyError, TypeError, ValueError, rfc8785.FloatDomainError) as exc:
            errors.append(f"{label}: cannot fingerprint assessment: {exc}")
        else:
            if assessment.get("evidence_revision") != wanted_evidence_revision:
                errors.append(f"{label}: evidence_revision is stale")

        attestations = sidecar.get("verification", {}).get("attestations", [])
        event_keys = {_event_key(item) for item in attestations}
        event_keys.discard(None)
        seen = set()
        for attestation in attestations:
            key = _event_key(attestation)
            if key in seen:
                errors.append(f"{label}: duplicate attestation event {key!r}")
            if key is not None:
                seen.add(key)
                previous_sidecar = attestation_events.get(key)
                if previous_sidecar is not None and previous_sidecar != declared:
                    errors.append(
                        f"{label}: attestation event {key!r} is already used by "
                        f"provenance/{previous_sidecar}"
                    )
                else:
                    attestation_events[key] = declared
            if not _event_url_matches(attestation):
                errors.append(f"{label}: attestation event ID does not match URL")
            supersedes = attestation.get("supersedes_event")
            if supersedes:
                target = (supersedes.get("kind"), supersedes.get("id"))
                if target == key:
                    errors.append(f"{label}: attestation cannot supersede itself")
                elif target not in event_keys:
                    errors.append(
                        f"{label}: superseded attestation event {target!r} not found"
                    )
        errors.extend(
            f"{label}: {message}"
            for message in _attestation_supersession_errors(attestations)
        )

    errors.extend(_find_cycles(derivations))
    return errors
