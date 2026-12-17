from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_site import (  # noqa: E402
    LEGACY_FALLBACK_VERIFIED_LABEL,
    LEGACY_FALLBACK_VERIFIED_NOTE,
    PROVENANCE_STATE_LABEL,
    build_graph,
    build_index_page,
    build_provenance_index,
    build_search_index,
    load_site_policy,
    load_site_provenance,
    provenance_state,
    record_page,
)
from check_db import load_all  # noqa: E402
from provenance import canonical_revision, evidence_revision  # noqa: E402
from release_bundle import build_bundle, verify_bundle  # noqa: E402


COUNTRY_KEY = "archetypes/countries/united-kingdom"
REGION_KEY = "archetypes/regions/northern-europe"
RECORD_KEY = "records/surfaces/paved/london--ward2016--emissivity"


def _expected_region_display(sidecar, record, policy):
    state = provenance_state(sidecar, policy, record)
    role = (
        sidecar.get("assessment", {}).get("composition_role")
        if sidecar and sidecar.get("review_type") == "composition"
        else None
    )
    is_verified_fallback = state == "verified" and role == "legacy_fallback"
    label = (
        LEGACY_FALLBACK_VERIFIED_LABEL
        if is_verified_fallback
        else PROVENANCE_STATE_LABEL[state]
    )
    classes = f'pstate-{state.replace("_", "-")}'
    if is_verified_fallback:
        classes += " pstate-legacy-fallback"
    return state, role, is_verified_fallback, label, classes


def _verified_region_sidecar(base_sidecar, region_record, policy):
    sc = deepcopy(base_sidecar)
    sc["provenance_format_version"] = "1.1"
    sc["record_revision"] = canonical_revision(region_record)
    assessment = sc["assessment"]
    assessment["status"] = "agent_assessed"
    assessment["composition_role"] = "legacy_fallback"
    assessment["method"] = "assembled"
    evidence_ids = [
        item["id"] for item in assessment.get("evidence", []) if item.get("id")
    ][:1]
    findings = assessment["findings"]
    for key in list(findings):
        if key in ("values", "place", "representativeness", "source"):
            findings[key] = {"conclusion": "not_applicable"}
        else:
            findings[key] = {
                "conclusion": "supported",
                "evidence_ids": evidence_ids,
            }
    assessment["evidence_revision"] = evidence_revision(sc)

    attestations = []
    required_scopes = sorted(policy["required_scopes"])
    for idx, (handle, verifier) in enumerate(sorted(policy["verifiers"].items())):
        scopes = [s for s in required_scopes if s in verifier.get("scopes", [])]
        if not scopes:
            continue
        attestations.append({
            "verifier": handle,
            "verifier_id": verifier["github_user_id"],
            "decision": "verified",
            "scope": scopes[0],
            "signed_at": "2026-12-17T08:00:00Z",
            "evidence_revision": assessment["evidence_revision"],
            "verifier_policy_revision": policy["revision"],
            "event": {
                "kind": "issue",
                "id": 9000 + idx,
                "url": f"https://github.com/UMEP-dev/SUEWS-database/issues/{9000 + idx}",
            },
        })
        if len(attestations) >= policy["required_signoffs"]:
            break
    sc["verification"] = {"attestations": attestations}
    return sc


class CountryInheritedStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records, cls.sources, cls.places = load_all()
        cls.sidecars = load_site_provenance()
        cls.policy = load_site_policy()
        cls.used_by, cls.cluster = build_graph(cls.records)
        cls.countries = sorted(
            path
            for path in cls.records
            if path.startswith("archetypes/countries/")
        )

    def test_all_countries_emit_inherited_region_state_in_indices(self):
        self.assertEqual(len(self.countries), 229)
        search_by_path = {
            item["path"]: item
            for item in build_search_index(
                self.records,
                self.sources,
                self.places,
                self.sidecars,
                self.policy,
            )
        }
        prov_index = build_provenance_index(
            self.sidecars, self.policy, self.records
        )

        for country_path in self.countries:
            region_ref = self.records[country_path]["region_ref"]
            (
                expected_state,
                _,
                is_verified_fallback,
                expected_label,
                _,
            ) = _expected_region_display(
                self.sidecars.get(region_ref),
                self.records[region_ref],
                self.policy,
            )
            search_entry = search_by_path[country_path]
            self.assertEqual(search_entry["inherited_region_ref"], region_ref)
            self.assertEqual(
                search_entry["inherited_region_state"], expected_state
            )
            self.assertEqual(
                search_entry["inherited_region_state_label"], expected_label
            )
            if is_verified_fallback:
                self.assertEqual(
                    search_entry["inherited_region_state_note"],
                    LEGACY_FALLBACK_VERIFIED_NOTE,
                )
            else:
                self.assertNotIn("inherited_region_state_note", search_entry)

            prov_entry = prov_index[country_path]
            self.assertEqual(prov_entry["inherited_region_ref"], region_ref)
            self.assertEqual(
                prov_entry["inherited_region_state"], expected_state
            )
            if is_verified_fallback:
                self.assertEqual(
                    prov_entry["inherited_region_state_label"], expected_label
                )
                self.assertEqual(
                    prov_entry["inherited_region_state_note"],
                    LEGACY_FALLBACK_VERIFIED_NOTE,
                )
            else:
                self.assertNotIn("inherited_region_state_label", prov_entry)
                self.assertNotIn("inherited_region_state_note", prov_entry)

        # Non-country entries omit inherited_region_* fields.
        for other_path in (REGION_KEY, RECORD_KEY):
            self.assertNotIn("inherited_region_ref", search_by_path[other_path])
            self.assertNotIn("inherited_region_state", search_by_path[other_path])
            if other_path in prov_index:
                self.assertNotIn("inherited_region_ref", prov_index[other_path])
                self.assertNotIn("inherited_region_state", prov_index[other_path])

    def test_build_provenance_index_without_records_omits_inherited_fields(self):
        prov_index = build_provenance_index(self.sidecars, self.policy)
        self.assertNotIn("inherited_region_ref", prov_index[COUNTRY_KEY])
        self.assertNotIn("inherited_region_state", prov_index[COUNTRY_KEY])

    def test_country_page_renders_inherited_region_link_badge_and_scope(self):
        page = record_page(
            COUNTRY_KEY,
            self.records[COUNTRY_KEY],
            self.records,
            self.sources,
            self.used_by,
            self.cluster,
            sidecars=self.sidecars,
            policy=self.policy,
        )
        region_name = self.records[REGION_KEY]["name"]
        _, _, _, region_label, region_classes = _expected_region_display(
            self.sidecars.get(REGION_KEY), self.records[REGION_KEY], self.policy
        )
        expected_href = f"../../{REGION_KEY}.html"

        self.assertIn(f'<a href="{expected_href}">{region_name}</a>', page)
        self.assertIn(
            f'Inherited region: <a href="{expected_href}">{region_name}</a>',
            page,
        )
        self.assertIn(f'{region_classes}">{region_label}</span>', page)
        self.assertIn(
            "verification is independent; review here covers only this entry's "
            "own selections and overrides.",
            page,
        )
        # Non-country pages do not render the inherited-region line.
        region_page = record_page(
            REGION_KEY,
            self.records[REGION_KEY],
            self.records,
            self.sources,
            self.used_by,
            self.cluster,
            sidecars=self.sidecars,
            policy=self.policy,
        )
        self.assertNotIn("Inherited region:", region_page)

    def test_verified_legacy_fallback_region_renders_and_preserves_country_state(self):
        records = {
            COUNTRY_KEY: deepcopy(self.records[COUNTRY_KEY]),
            REGION_KEY: deepcopy(self.records[REGION_KEY]),
        }
        records[REGION_KEY]["parameters"] = {}
        sidecars = {
            COUNTRY_KEY: deepcopy(self.sidecars[COUNTRY_KEY]),
            REGION_KEY: _verified_region_sidecar(
                self.sidecars[REGION_KEY], records[REGION_KEY], self.policy
            ),
        }
        self.assertEqual(
            provenance_state(sidecars[REGION_KEY], self.policy, records[REGION_KEY]),
            "verified",
        )
        own_state_before = provenance_state(
            self.sidecars[COUNTRY_KEY], self.policy, self.records[COUNTRY_KEY]
        )
        own_rev_before = self.sidecars[COUNTRY_KEY]["assessment"]["evidence_revision"]

        used_by, cluster = build_graph(records)
        page = record_page(
            COUNTRY_KEY,
            records[COUNTRY_KEY],
            records,
            self.sources,
            used_by,
            cluster,
            sidecars=sidecars,
            policy=self.policy,
        )
        self.assertIn("pstate-verified pstate-legacy-fallback", page)
        self.assertIn(LEGACY_FALLBACK_VERIFIED_LABEL, page)

        search_entry = next(
            item
            for item in build_search_index(
                records, self.sources, self.places, sidecars, self.policy
            )
            if item["path"] == COUNTRY_KEY
        )
        self.assertEqual(search_entry["verification"], own_state_before)
        self.assertEqual(search_entry["inherited_region_ref"], REGION_KEY)
        self.assertEqual(search_entry["inherited_region_state"], "verified")
        self.assertEqual(
            search_entry["inherited_region_role"], "legacy_fallback"
        )
        self.assertEqual(
            search_entry["inherited_region_state_label"],
            LEGACY_FALLBACK_VERIFIED_LABEL,
        )
        self.assertEqual(
            search_entry["inherited_region_state_note"],
            LEGACY_FALLBACK_VERIFIED_NOTE,
        )
        self.assertNotIn("legacy fallback", search_entry["text"])

        prov_entry = build_provenance_index(sidecars, self.policy, records)[
            COUNTRY_KEY
        ]
        self.assertEqual(prov_entry["state"], own_state_before)
        self.assertEqual(prov_entry["inherited_region_ref"], REGION_KEY)
        self.assertEqual(prov_entry["inherited_region_state"], "verified")
        self.assertEqual(prov_entry["inherited_region_role"], "legacy_fallback")
        self.assertEqual(
            prov_entry["inherited_region_state_label"],
            LEGACY_FALLBACK_VERIFIED_LABEL,
        )
        self.assertEqual(
            prov_entry["inherited_region_state_note"],
            LEGACY_FALLBACK_VERIFIED_NOTE,
        )
        self.assertEqual(
            evidence_revision(sidecars[COUNTRY_KEY]), own_rev_before
        )
        browser_html = build_index_page(records, self.sources, self.places, {})
        self.assertIn("e.inherited_region_state", browser_html)
        self.assertIn("e.inherited_region_state_label", browser_html)

    def test_unaudited_country_and_region_and_html_escaping(self):
        records = {
            COUNTRY_KEY: deepcopy(self.records[COUNTRY_KEY]),
            REGION_KEY: deepcopy(self.records[REGION_KEY]),
        }
        records[REGION_KEY]["name"] = "North <East> & Isles"
        used_by, cluster = build_graph(records)
        page = record_page(
            COUNTRY_KEY,
            records[COUNTRY_KEY],
            records,
            self.sources,
            used_by,
            cluster,
            sidecars={},
            policy=self.policy,
        )
        self.assertIn("North &lt;East&gt; &amp; Isles", page)
        self.assertNotIn("North <East>", page)
        self.assertIn("pstate-unaudited\">Unaudited</span>", page)
        self.assertIn(
            "verification is independent; review here covers only this entry's "
            "own selections and overrides.",
            page,
        )

    def test_release_bundle_preserves_region_ref_and_region_sidecar_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_dir = tmp_path / "db"
            for rel_path in (
                f"{COUNTRY_KEY}.yml",
                f"{REGION_KEY}.yml",
                f"provenance/{REGION_KEY}.yml",
            ):
                src = ROOT / "db" / rel_path
                dst = db_dir / rel_path
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src.read_bytes())
            licence = tmp_path / "LICENSE"
            licence.write_text("CC BY 4.0\n")
            bundle = tmp_path / "bundle.zip"

            build_bundle(bundle, db_dir=db_dir, licence_path=licence)
            verify_bundle(bundle)
            with zipfile.ZipFile(bundle) as archive:
                country_payload = json.loads(
                    archive.read(f"db/{COUNTRY_KEY}.json")
                )
                region_sidecar_payload = json.loads(
                    archive.read(f"db/provenance/{REGION_KEY}.json")
                )
            self.assertEqual(country_payload["region_ref"], REGION_KEY)
            self.assertEqual(
                region_sidecar_payload["provenance_record"], REGION_KEY
            )
            self.assertEqual(
                region_sidecar_payload,
                yaml.safe_load((ROOT / "db" / f"provenance/{REGION_KEY}.yml").read_text()),
            )


if __name__ == "__main__":
    unittest.main()
