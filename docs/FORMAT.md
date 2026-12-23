# The record format

The database stores parameter values as records: one YAML file per
source-coherent set of values, named by supy's canonical parameter paths so
that a record exports mechanically into a modern SUEWS YAML configuration.

Three layers make up the database.

- **Evidence** (`db/records/`) — values as they were measured, fitted or
  published: normally one file per set that shares a source, a place and a
  surface. Values that were determined together stay together (a phenology
  record carries the degree-day totals *and* the base temperatures they were
  accumulated against), which is what makes a record safe to reuse whole. A
  stable model-coupled tuple that genuinely mixes sources keeps the tuple
  intact and declares the exceptional leaves under `parameter_provenance`.
- **Assembly** (`db/archetypes/`) — curated combinations: a complete surface
  description (`archetypes/surfaces/`), a snow parameter set
  (`archetypes/snow/`), a building typology (`archetypes/typologies/`), or a
  regional/country default set (`archetypes/regions/`,
  `archetypes/countries/`). Archetypes carry `uses:` references to evidence
  records rather than copies of their values, so provenance survives
  assembly.
- **Provenance review** (`db/provenance/`) — sidecars mirror stable evidence or
  composite paths. Evidence review checks values and sources; composition
  review checks component selection and mapping. Both keep agent assessment
  separate from GitHub-backed human verifier attestations.

Two registries resolve the short names records use.

- `db/sources.yml` — citation keys (`ward2016`, `jarvi2014`) with author,
  year, title, journal and DOI. An optional `url` preserves an authoritative
  publisher or repository landing page when a source has no DOI; a normal URL
  must never be stored in `doi`. `unreferenced` marks legacy values that carried
  no citation.
- `db/places.yml` — place slugs (`helsinki`, `se-england`) for every
  location a record claims. `schema/origins_map.yml` records how each raw
  legacy `Origin` string was resolved, with a confidence flag.

## An evidence record

```yaml
record: records/surfaces/grass/helsinki--jarvi2014--phenology
schema_version: '2026.5'          # supy schema the parameter names target
target: land_cover.grass          # where the fragment belongs in a config
name: Grass
place: helsinki                   # -> db/places.yml
origin: Helsinki                  # the raw legacy string, kept verbatim
representativeness: city          # site | city | regional | generic
applicable_scale: land_cover      # neighborhood | land_cover | facet | material
source: jarvi2014                 # -> db/sources.yml
legacy_id: 35240003               # the row this came from, pre-migration
parameters:                       # supy canonical names under `target`
  lai:
    base_temperature: 5
    base_temperature_senescence: 10
    gdd_full: 300
    sdd_full: -450
```

Envelope fields:

- `record` — the path, always equal to the file's location under `db/`
  without `.yml`. `make check` enforces this.
- `schema_version` — the supy schema the parameter names were verified
  against. When supy renames fields, records migrate with supy's own
  schema-migration tooling and this pin moves.
- `target` — the supy path the `parameters:` fragment validates against:
  `land_cover.<surface>` (one of paved, bldgs, evetr, dectr, grass, bsoil,
  water, or `common` for surface-agnostic sets such as soils), `snow`,
  `conductance`, `irrigation`, `anthropogenic_emissions`,
  `profile.<kind>`, or the repo-local types `ohm_coefficients`, `material`,
  `construction`, `mixed_thermal_layers`.
- `place` + `representativeness` — where the values are from and how far
  they travel. A rooftop measurement (`site`) and a value offered as typical
  of a region (`regional`) are no longer indistinguishable.
- `urban_setting` (optional) — the source-established intra-urban environment:
  `city_centre`, `central_business_district`, or `suburban`. City centre and
  CBD are not treated as synonyms. Omit the field when the source does not
  establish the setting; never infer it from a place, filename or record name.
  `schema/urban_settings.yml` is the controlled registry.
  This axis is independent of `representativeness`, which says how far the
  evidence travels, and of `applicable_scale`, which says what spatial unit
  the value describes.
- `applicable_scale` (optional) — the spatial unit described by the value,
  independent of where it was measured and how far it can be reused. The
  controlled vocabulary in `schema/applicable_scales.yml` is:
  `neighborhood` for a grid-cell or whole-neighbourhood aggregate, or for a
  single street canyon, which takes more than one facet together;
  `land_cover` for a sub-grid SUEWS land-cover class; `facet` for a roof,
  wall or other physical component, or for a complete building of a stated
  typology; and `material` for a material, specimen or explicitly defined
  specimen group. The fourth term is deliberate: a roof-facet fit and a
  laboratory material specimen are not interchangeable.
  `target` says where a fragment enters the model; it does not determine this
  scale, and records with the same target may legitimately describe different
  spatial units. The record page shows the scale; exported references do not
  repeat it.
  Omit the field when the source does not establish the scale; never infer it
  from `target`, the filename or the record name.
- `method` (optional) — measured | fitted | literature | calculated | assumed.
  Not recoverable for migrated records; fill it in for new ones.
- `parameter_provenance` (optional, evidence records only) — controlled
  provenance metadata for exact numeric parameter leaves when a stable model
  tuple is not source-coherent or when a scalar model input represents one
  member of a source-published range. Keys are
  dotted paths rooted at `parameters`, and values may override `source`,
  `method`, `place`, `representativeness`, `urban_setting`, or
  `applicable_scale`, or declare `source_bounds`. The record envelope remains
  the fallback for every unlisted leaf. For example:

  ```yaml
  source: ward2016
  method: fitted
  parameter_provenance:
    parameters.s1:
      source: umep-dev2016a
      method: assumed
    parameters.s2:
      source: umep-dev2016a
      method: assumed
    parameters.alb:
      source_bounds:
        minimum: 0.12
        maximum: 0.14
        active_role: minimum
  ```

  `source_bounds` preserves a minimum–maximum pair explicitly published by the
  cited source when SUEWS accepts only one scalar. `active_role` is controlled:
  `minimum`, `maximum`, or `within`, and the checker requires the active value
  to match that role and lie inside finite, ordered bounds. Bounds are
  provenance, not extra SUEWS parameters: the scalar remains the model input,
  while the website shows the pair beside it and the exported `RefValue`
  carries a human-readable bounds statement in `ref.desc`. This records the
  source without silently inventing a midpoint or changing model behaviour.

  Overrides are canonical data: they change record and evidence revisions and
  travel into the model-ready fragment. `make check` accepts only exact leaves
  that can carry a SUEWS `RefValue`, scalar `DayProfile` mappings
  (`working_day` and `holiday` with numeric or `null` values, excluding hourly
  and weekly profiles), registered sources and places, and the controlled
  method and scope vocabularies. A scalar `DayProfile` keeps its `working_day`
  and `holiday` values bare and exports a sibling profile-level `ref`;
  `source_bounds` still require a numeric scalar leaf. Do not use an override
  to make an uncertain citation look precise. Source roles, evidence locators,
  and the review conclusion still belong in the provenance sidecar, whose
  `parameter_paths` explain why each canonical override is justified. The
  assessment's `method` remains the record-level default; its method finding
  must explicitly review any per-leaf method overrides and cite the evidence
  that supports them.
- `legacy:` (optional) — verbatim columns from the migrated row that are not
  active supy model inputs (documented per column in
  `schema/table_mapping.yml`), plus `-999` placeholder cells. A value may also
  have a canonical metadata home, such as a source-published bound, while its
  original-column copy remains here for migration fidelity. Nothing under
  `legacy` enters a SUEWS configuration.
- `context:` inside `parameters:` — values that condition the set without
  being model inputs themselves (e.g. which QF formulation an emission set
  was fitted for, which conductance model a g-set belongs to).

### "Archived" in a record name

A record name beginning "Archived …" marks a configuration kept exactly as it
stood in a SUEWS release input table, a published model-input dataset, or the
legacy database, so that configurations built from it can still be traced. It
is a model configuration, not a value that a publication measured, fitted or
derived. Where the table or dataset it came from is itself citable, that is the
record's `source`; otherwise the record carries `source: unreferenced`. Either
way, its provenance sidecar cites the table row the values came from. The place
in the name says where the configuration was used, not where a value was
measured. Archived records are not recommended defaults: prefer a sourced
record for the same parameter where one exists.

### Record families

Every evidence record belongs to a family, derived from its path: the
directory under `records/` (`ohm`, `materials`, `anthropogenic`, ...), the
`--<family>` part of a surface record's file name (`albedo`, `lai`,
`drainage`, ...), or `profile: <kind>` for a profile. `schema/families.yml`
is the registry of those families. For each it gives the `label` the site
shows and, for a family whose name invites confusion with another, an
optional one-line `note`. `scheme_reference` may name the `db/sources.yml` key
of the publication that defines a family's equation; it is left absent until
that publication has been checked, because a key that exists in
`db/sources.yml` is not evidence that the paper defines the scheme.

`make check` fails if a family the site can derive for a record is missing
from the registry, if the registry lists a family the site cannot derive, if
an entry lacks a label or carries a field other than these three, or if a
`scheme_reference` does not resolve. The family registry names families for
display only: it does not change how any value is checked or exported, and it
does not classify them. How each parameter is classified is recorded
separately (see [Parameter classification](#parameter-classification)).

## Provenance assessment and human verification

The record's `source` remains the backwards-compatible citation that travels
with its values into a SUEWS configuration. Under this workflow it means **the
publication that states or derives the stored parameter values**. An assessment
that finds a different meaning in an existing record raises a record-specific
data problem; it does not silently redefine the citation. `source` must not be
changed to the publication that supplied underlying observations when that
publication did not publish the parameter itself.

An internally calculated or explicitly assumed value may have no external
parameter publication and keep `source: unreferenced`. Its sidecar makes that
absence precise by recording the method, input records or assumption, and the
human decision that accepted it; it does not manufacture a publication. When
a publication or pinned configuration artifact itself states the calculated or
assumed value, that source may travel with the affected leaf, but the sidecar
must identify it as the exact-value `parameter_source` rather than presenting
the underlying observations as the parameter publication.

Full provenance and its review state live in a sidecar under `db/provenance/`
that mirrors the reviewed entry path. For example, the assessment for
`db/records/ohm/example.yml` is `db/provenance/records/ohm/example.yml`, while
an archetype review mirrors `db/provenance/archetypes/...`. Keeping candidate
assessments outside the entry lets an agent prepare a repository-wide review
queue without presenting its findings as accepted data or changing exports.

`schema/provenance-assessment.schema.yml` is the machine-readable sidecar
schema. A sidecar contains:

- `provenance_record` — the stable evidence-record or archetype path it assesses;
- `review_type` — `evidence` or `composition` (omitted legacy sidecars mean
  `evidence`);
- `provenance_format_version` — the sidecar format version (`'1.0'`, or `'1.1'`
  for composition sidecars carrying `assessment.composition_role`), independent
  of the record's supy `schema_version`;
- `record_revision` — a SHA-256 fingerprint of the complete parsed record;
- `dependency_revisions` — fingerprints of every source, place and record
  entry on which the assessment relies;
- `assessment` — structured findings, evidence locators, derivation and the
  agent or human assessor;
- `verification` — immutable GitHub-backed attestation events only.

Verifier eligibility, required review scopes and sign-off thresholds are not
stored in this agent-writable sidecar. They come from the centrally maintained
verifier policy described below. This prevents an assessment producer from
lowering its own verification threshold.

The method vocabulary extends the optional record field to:

| Method | Meaning |
|---|---|
| `measured` | The stored value is a direct reported measurement. |
| `fitted` | The stored value was fitted to observations or another dataset. |
| `literature` | The stored value was adopted from a publication without a new fit. |
| `calculated` | The stored value was calculated from database records or explicitly located source-table inputs. |
| `assumed` | The stored value is an explicit assumption or default. |
| `assembled` | A composite selects and maps independently reviewed records. |

The evidence list separates publication roles from relationships to other
database records:

| Role | Points to | Meaning |
|---|---|---|
| `parameter_source` | source | States or derives the exact stored values. |
| `input_data` | source | Supplies observations or data used in the derivation. |
| `compilation` | source | Later republishes or collects the parameter values. |
| `validation` | source | Later evaluates the parameter or method. |
| `composition_source` | source | Explains or publishes the composite selection. |
| `application` | source | Used the stored value in a model run or analysis, without stating or deriving it. |
| `input` | record | Supplies a database value used in an internal calculation. |
| `component` | record or archetype | Is selected into a reviewed composite slot. |
| `possible_duplicate` | record | May represent the same scientific assertion. |
| `related` | record | Helps adjudicate the finding without being a calculation input. |

`application` records where a value has been used, which helps a reader judge
how it has fared in practice. It is never evidence of where the value came
from: it does not count as a `parameter_source` for sign-off, and the checker
rejects a `supported` source finding that cites application evidence. The site
lists application evidence under its own heading, "Used in", apart from the
evidence for the value itself.

Every source claim carries one or more structured locators: a table, figure,
equation, section, page, supplementary file, dataset or exact text location.
A source key existing in `db/sources.yml` is not enough; the locator records
where the claimed relationship was checked.
When an item lists several places, `states_values: true` marks the one that
states the stored values; exported references cite it. `states_values: false`
keeps a place out of them, because the source as cited does not state the stored
value there.

Every evidence item has an ID. Each finding cites the evidence IDs supporting
it, or records a scientific note when no supporting evidence can exist, as for
an unresolved question or explicit assumption. This allows the website to
explain what settled each claim and what remains open. For a definitive
`source`, `values`, or `method` finding on a measured, fitted or literature
record, the checker requires evidence IDs. The checker also verifies that IDs
are unique within an assessment, all cited IDs exist, and source and record
keys resolve.

An evidence item may carry `parameter_paths`, such as
`parameters.thermal_conductivity`, when its role applies to only part of a
record's parameter set. Paths are rooted at `parameters` and may identify a
single leaf or a complete nested container. Omitting `parameter_paths` means
that the evidence item applies to the complete parameter set or to a
non-value finding. The checker rejects paths that do not exist in the reviewed
entry, and the site shows the scope beside the evidence locator.

Field scope records what a source actually supports; it never changes the
canonical record or authorises a value edit by itself. A mixed tuple can
therefore document partial evidence before a separate record PR adds matching
`parameter_provenance`. For sign-off, every exported leaf must be covered by a
`parameter_source` whose source matches that leaf's effective canonical source.
An unscoped evidence item covers the complete tuple; once any leaf has a
different source, the evidence items must be scoped so they do not overclaim
other leaves. Once a record declares `parameter_provenance` on any scalar
`DayProfile`, every scalar `DayProfile` on that record must have matching
`parameter_source` coverage on each present day side (`working_day` and
`holiday`), via either a profile-level path, an ancestor path, or matching
day-level paths; records whose `parameter_provenance` covers only non-profile
scalar leaves keep their existing non-profile coverage rule until they adopt a
profile-level override.

For a value with an external source, the matching `parameter_source` may be a
publication or pinned configuration artifact that states or derives the exact
stored value. If the effective source is different or `unreferenced`, the
source finding remains `correction_required` until a separate record-fix PR
aligns the canonical metadata. A genuinely internal `calculated` or `assumed`
leaf may instead use `source: unreferenced` and have no covering
`parameter_source`; its sidecar documents the calculation or assumption rather
than inventing a publication.

An assessment reports a conclusion for each of eight core review scopes:
`name`, `target`, `values`, `source`, `place`, `representativeness`, `method`,
and `identity`. When an entry declares `urban_setting` or `applicable_scale`,
its assessment also reports that scope. The allowed conclusions are
`supported`, `contradicted`,
`correction_required`, `unresolved`, `source_inaccessible`,
`curation_required`, and `not_applicable`. Findings may link related records
and tracking issues. This structure keeps duplicate-record and placement
problems reviewable instead of burying them in free text.

Calculated records also carry a `derivation`. `arithmetic_mean`,
`weighted_mean`, `scaled`, and `other` are internal calculations and require
`method: calculated`. Inputs normally point to atomic database records. When a
source table contains the individual rows but creating model records for them
would be artificial, `derivation.external_inputs` instead records each row's
stable ID, numeric value and the `input_data` evidence locator that contains
it. Means require at least two distinct inputs across both forms; weighted
means and scaling must record an expression. External inputs are evidence for
a calculation, not hidden parameter records and not permission to attribute
the derived result to the publication.
`regression` is a fitted method and therefore requires
`method: fitted` plus a publication that states or derives the fitted values.
The checker detects missing records, self-reference and cycles.

### Assessment and verification states

An assessor stores only one of these assessment outcomes:

- `agent_assessed` — an automated assessment completed; its findings decide
  whether remediation or sign-off comes next;
- `unresolved` — available evidence does not settle the provenance;
- `source_inaccessible` — a necessary source could not be read;
- `curation_required` — the evidence leaves a choice for a maintainer.

`method` is required only for `agent_assessed`. An unresolved, inaccessible or
curation-required assessment may omit it when the available evidence does not
establish how the value was produced. The schema requires each non-agent
outcome to have at least one finding with the matching conclusion, and prevents
an `agent_assessed` result from hiding unresolved, inaccessible or curation
findings under that status.

`unaudited`, `awaiting_signoff`, and `verified` are derived record states, not
editable claims. The state is computed in this order:

1. no sidecar is `unaudited`;
2. `unresolved`, `source_inaccessible`, or `curation_required` is reported
   directly from the assessment outcome;
3. an `agent_assessed` sidecar with contradicted or correction-required
   findings remains `agent_assessed` until the record or assessment is fixed;
4. an assessment with only supported or not-applicable findings, supported
   `method`, and (for evidence reviews) supported `values` — or a
   `not_applicable` `values` finding when the record's active `parameters`
   mapping is empty, so a no-active-parameter adapter row is attestable as an
   adapter — but without enough current eligible attestations is
   `awaiting_signoff`;
5. only the configured number of distinct eligible verifiers signing the
   current evidence and policy revisions produces `verified`.

`stale` describes an individual attestation whose evidence or policy revision
is no longer current. A record with only stale attestations is
`awaiting_signoff`, not a third editable record state.

An agent may create an assessment but may never create a verifier attestation
or set a verified state.

There are two distinct review layers. Atomic entries under `db/records/` use
an **evidence review**: values, parameter source, production method and source
locators are the central claims. Archetypes and typologies under
`db/archetypes/` use a **composition review**: component selection, composition
rationale, place applicability, completeness, compatible targets, and slot or
season mapping are reviewed. The composite page also shows each component's
independent evidence-review state. A composition sign-off does not re-verify
the underlying values. If a composite introduces a new scientific value, that
value must first be represented and evidence-reviewed as a record.

The two layers retain the same eight core machine-stable finding keys so
tooling can derive one state model. A ninth `urban_setting` finding is required
when the reviewed entry declares that optional field. Composition pages label
the keys differently:

| Finding key | Evidence review | Composition review |
|---|---|---|
| `name` | record name | composite identity |
| `target` | parameter target | composite target |
| `values` | stored values | own parameter values (normally not applicable) |
| `source` | parameter source | composition rationale/source |
| `place` | observation place | place applicability |
| `representativeness` | value representativeness | composite representativeness |
| `urban_setting` (when declared) | intra-urban setting | setting applicability |
| `method` | measurement/fit/calculation method | slot and season mapping |
| `identity` | duplicate/record identity | completeness and uniqueness |

A composition sidecar uses `method: assembled`, records each direct `uses:`
reference as `role: component`, and fingerprints those components as
dependencies. Changing a selected component, its content, or the mapping makes
the composition review stale without changing any record-level decision.
Because a composite normally declares no parameter values of its own, its
`values` finding is normally `not_applicable`; selection of component values is
reviewed through the component evidence and dependency revisions instead. When a
composite declares active `parameters:` overrides, `values` cannot be
`not_applicable`.

Composition sidecars at format version `'1.1'` record an explicit
`assessment.composition_role`:

- `legacy_fallback` — a routing fallback whose assembly and mapping are reviewed
  without asserting regional representativeness; `place` and
  `representativeness` findings may be `not_applicable`. When signed off, the
  site retains the internal `verified` state and renders it as
  `Verified · legacy fallback` (*Assembly and routing reviewed; regional
  representativeness not established*), with the `identity` finding relabelled
  *Route identity and completeness*.
- `geographic_composition` — a composite with declared or implied geographic
  applicability; `place` and `representativeness` cannot be `not_applicable`
  (the same rule applies to `'1.0'` sidecars that declare or imply a geographic
  claim).

A country archetype (`archetypes/countries/`) inherits defaults from the region
named by its `region_ref` field during export assembly, but its composition
sidecar covers only its own direct country-level selections and overrides
(`uses:` and `parameters:`, plus its own `record_revision`). Changes to the
referenced region or to components selected only by that region are not
transitively fingerprinted into the 229 country sidecars. Instead, the
inherited region retains its own independent composition review and
verification state; the browse site displays that inherited regional state and
link alongside the country's own provenance badge (and records it in
`data/index.json` and `data/provenance.json`), while the JSON release bundle
preserves each country's raw `region_ref` and each region's sidecar verbatim.

### GitHub-backed verifier attestations

Verifier eligibility, review scopes and thresholds are maintained in the
reviewed `.github/provenance-verifiers.yml` policy. Its revision is derived
from its complete canonical content rather than declared by an assessment.
An attestation records the verifier's GitHub handle and immutable numeric user
ID, decision, timestamp, a specific GitHub issue event, evidence
revision, verifier-policy revision and record scope. A handle written in YAML
or an issue body is not proof of identity: CI reloads the GitHub event and
verifies its actor ID, repository and URL against the reviewed verifier policy.
Events on older evidence or policy revisions are stale and do not contribute
to `verified`.

The authenticated event carries the decision payload: provenance-entry path,
review type, decision, scope, evidence revision, verifier-policy revision and any
superseded event. Every field must match the record assessment being reviewed.
An unrelated issue cannot therefore be reinterpreted as a sign-off.

The site sign-off button raises a prefilled GitHub issue. CI parses the issue
form, requires its author handle and immutable user ID to match the reviewed
verifier registry, and rejects stale record, evidence or policy revisions.
After successful validation, CI closes the issue as a completed review; a
rejected issue stays open and receives a comment stating the failure reason so
its author can correct or supersede it. When the author is not in the verifier
registry, that comment also links to the verifier-qualification request form.
Closed issues remain durable attestations and continue to be included in the
sweep.
Site builds sweep accepted sign-off issues and convert them to the same
attestation shape used for state derivation. The durable event remains the
linked GitHub issue. The audit agent must not receive or be able to invoke the
verifier's credential or sign-off action.

The offline checker validates sidecar shape, fingerprints, event anchors and
supersession graphs, but never authenticates GitHub identity itself. Without
authenticated event facts and the current central verifier policy, its state
derivation cannot return `verified`.

Stored attestations are immutable events; an edited issue-form decision is
revalidated and re-swept by CI. A later issue can supersede or withdraw an
earlier decision. Changing a parameter value, the source, place,
representativeness, method, evidence relationship, derivation or locator
changes the evidence revision, so earlier attestations no longer contribute to
the derived verified state.

The effective decision is computed, never copied into the sidecar as a status:

1. unless the assessment status is `agent_assessed`, all findings are
   `supported` or `not_applicable`, and the parameter-source alignment rule is
   satisfied, no attestation can produce `verified`;
2. attestations for a different evidence or verifier-policy revision are stale
   and ignored;
3. a withdrawal or superseding event removes the earlier event identified by
   both its event kind and numeric ID;
4. only attestations whose GitHub actor was eligible for the record's required
   scopes under the attestation's verifier-policy revision are considered;
5. any current `changes_requested`, `unresolved` or `curation_required`
   decision blocks verification until it is superseded;
6. otherwise, `verified` requires the configured number of distinct verifiers
   and coverage of every required scope.

Batch review is a user-interface convenience only. Each sidecar still receives
a record-scoped attestation, so the site can always answer who signed off each
database record and which evidence revision they reviewed.

### Revision fingerprints

Fingerprints use the prefix `sha256:` followed by the lowercase hexadecimal
SHA-256 digest of JSON canonicalized according to RFC 8785. The checker rejects
non-JSON types and non-finite numbers before hashing. Integer YAML mapping keys
used by hour-indexed profiles are projected to their exact decimal strings,
as required for JSON object keys; a string/integer key collision is rejected.

`record_revision` covers the complete parsed evidence record, including
display, attachment, seasonal and legacy fields. This deliberately favours a
safe false-positive re-review over allowing a scientific or identity change to
retain an old sign-off.

`dependency_revisions` contains the canonical fingerprints of every referenced
source-registry entry, place-registry entry and input or related evidence
record. A corrected DOI, a changed place definition or an updated input record
therefore invalidates the dependent review even when its short key is
unchanged.

`evidence_revision` covers `provenance_format_version`, `record_revision`,
`dependency_revisions`, and the assessment's `status`, `composition_role`,
`method`, `findings`, `evidence`, `derivation`, `attempted_sources`, and
`scientific_note` when present. It excludes assessor identity, assessment time, `operational_note`,
its own digest field and all verification attestations. Re-running an unchanged
assessment therefore keeps the revision, while any reviewed scientific claim,
locator or dependency change invalidates earlier sign-offs.

### Illustrative shapes

The following fragments omit the common sidecar fields, assessment metadata,
and eight required findings. Angle-bracketed values are placeholders, not
database claims or proposed citations.

For a direct measurement:

```yaml
assessment:
  status: agent_assessed
  method: measured
  evidence:
    - id: parameter-publication
      source: <measurement-source-key>
      role: parameter_source
      locators:
        - {kind: table, label: <table-label>, page: <page>}
```

For a fitted parameter whose observations came from an earlier study:

```yaml
assessment:
  status: agent_assessed
  method: fitted
  evidence:
    - id: fitted-parameter-publication
      source: <parameter-source-key>
      role: parameter_source
      locators:
        - {kind: table, label: <table-label>, page: <page>}
    - id: observation-input
      source: <observation-source-key>
      role: input_data
      locators:
        - {kind: dataset, label: <dataset-or-study-site>}
```

For a literature value that a later paper compiled without becoming its
parameter source:

```yaml
assessment:
  status: agent_assessed
  method: literature
  evidence:
    - id: original-parameter-publication
      source: <parameter-source-key>
      role: parameter_source
      locators:
        - {kind: equation, label: <equation-label>, page: <page>}
    - id: later-compilation
      source: <later-source-key>
      role: compilation
      locators:
        - {kind: table, label: <table-label>, page: <page>}
```

For an internal arithmetic mean:

```yaml
assessment:
  status: agent_assessed
  method: calculated
  evidence:
    - {id: first-input, record: records/<first-input>, role: input}
    - {id: second-input, record: records/<second-input>, role: input}
  derivation:
    kind: arithmetic_mean
    expression: (<first-input> + <second-input>) / 2
```

For a mean of rows printed in a source table but not represented as records:

```yaml
assessment:
  status: agent_assessed
  method: calculated
  evidence:
    - id: source-table
      source: <source-key>
      role: input_data
      locators:
        - {kind: table, label: <table-and-rows>, page: <page>}
  derivation:
    kind: arithmetic_mean
    expression: (sample-a + sample-b) / 2
    external_inputs:
      - {id: sample-a, evidence_id: source-table, value: 0.9}
      - {id: sample-b, evidence_id: source-table, value: 1.0}
```

For an explicit assumption with no invented publication:

```yaml
assessment:
  status: agent_assessed
  method: assumed
  evidence: []
  scientific_note: <why the assumption exists and its intended scope>
```

For an unresolved assessment there is no invented source:

```yaml
assessment:
  status: unresolved
  evidence: []
  scientific_note: <what was checked and what would settle the question>
```

For an inaccessible source, the failed retrieval is recorded without inventing
a citation:

```yaml
assessment:
  status: source_inaccessible
  evidence: []
  attempted_sources:
    - description: <legacy-reference-or-source-description>
      url: <attempted-url>
      attempted_at: <timestamp>
      outcome: inaccessible
      note: <what was attempted and what access would settle it>
  scientific_note: <which findings remain unverified>
```

Human verification is an authenticated event bound to the evidence revision:

```yaml
verification:
  attestations:
    - verifier: <verified-github-handle>
      verifier_id: <immutable-github-user-id>
      decision: verified
      signed_at: <github-event-timestamp>
      event:
        kind: issue
        id: <github-issue-number>
        url: "https://github.com/UMEP-dev/SUEWS-database/issues/<number>"
      evidence_revision: sha256:<64-lowercase-hex-digits>
      verifier_policy_revision: sha256:<64-lowercase-hex-digits>
      scope: record
```

Profile records (`records/profiles/<kind>/`) hold 24-hour profiles keyed
1..24 with `working_day` and `holiday` sides, matching supy's
`HourlyProfile`; `attaches_to` names the exact config path the profile
plugs into (e.g. `anthropogenic_emissions.co2.traffprof_24hr`). The LUCY
per-country profiles live one level deeper (`traffic/lucy/<country>.yml`).

Materials and constructions describe building fabric: a material record
carries the five thermal/radiative properties of one material; a
construction record layers materials with thicknesses for a roof and wall,
for downstream preparation of supy's `vertical_layers`.

### Construction insulation-layer selectors

| Field | Definition |
| --- | --- |
| `roof_insulation_layer` | 1-based position of the designated roof insulation layer in the construction, ordered from exterior to interior (1–5). Value 6 means no insulation layer is designated; it is not a sixth layer. |
| `wall_insulation_layer` | 1-based position of the designated wall insulation layer in the construction, ordered from exterior to interior (1–5). Value 6 means no insulation layer is designated; it is not a sixth layer. |

These dimensionless selectors preserve `rInsulation` and `wInsulation` from
the legacy **Spartacus Surface** table. Position 1 is the outermost material
slot (`r1Material`/`w1Material`); positions increase inward, to at most 5.
A designation identifies a role in the stored assembly, not a material
classification or a measured thermal property. In particular, 6 does not
establish that a real building has no insulating material or thermal
resistance, and a missing field is not automatically equivalent to 6.
Individual historical assignments still require their own source evidence.
For example, the UK 1945–1964 pitched-roof record (legacy ID `37240897`)
designates wall position 2, whose material is air.

**Migration and indexing.** `migrate_constructions()` copies each selector
unchanged and appends material slots 1 through 5 in order, omitting wholly
empty slots. All 22 migrated constructions retain the original workbook's
44 selector values; their populated slots have no internal gaps. Thus,
for these records, designation `n` in 1–5 refers to `roof[n-1]` or
`wall[n-1]` in a zero-based list. This is not a promise that an aggregated
model layer has the same index. Never subtract 1 from the sentinel 6 or
use it to index a list; if a future import has gaps, check its original
slot mapping before interpreting a designation.

**Export and calculation.** These fields are repository-local construction
metadata, not direct SUEWS configuration parameters. The current
`export_record.py` skips `uses.construction` when assembling an archetype;
it does not compile constructions into roof/wall thermal arrays. Exporting
a construction directly retains its local fields with reference wrappers,
and the JSON release bundle preserves the stored record. Neither output
therefore makes these selectors valid SUEWS input fields.

The legacy UMEP Database Prepare path does use the selectors during
preprocessing: `horizontal_aggregation()` groups materials outside the
designated layer, the designated layer itself, and materials inside it.
With 6, it aggregates all populated materials into one group. Consequently,
changing a selector can change derived thermal inputs and model results.
Current SUEWS consumes prepared properties such as `thermal_layers.dz`,
`k` and `rho_cp`, with zero-based material indices 0–4 from the exposed
surface inward; their use depends on the selected storage-heat method.
These material indices are separate from SPARTACUS vertical height layers.

Implementation evidence:

- [Original Spartacus Surface table](https://github.com/UMEP-dev/SUEWS-database/blob/053c004ef46c14194fdc39bbb8932908db294abd/db/spartacus_surface.yml),
  transcribed from the workbook identified by `schema/provenance.yml`.
- [UMEP selector entry and the no-designation warning for both facets](https://github.com/UMEP-dev/UMEP/blob/0a4b7f97391ac1b9188ee49aa76f078bb3d389de/suews_database_manager/utilities/suews_SS.py#L117-L183).
- [UMEP horizontal aggregation](https://github.com/UMEP-dev/UMEP/blob/0a4b7f97391ac1b9188ee49aa76f078bb3d389de/suews_prepare_database/Utilities/db_functions.py#L401-L612)
  and its [roof/wall thermal-input caller](https://github.com/UMEP-dev/UMEP/blob/0a4b7f97391ac1b9188ee49aa76f078bb3d389de/suews_prepare_database/Utilities/ssParms.py#L568-L589).
- [SUEWS material-layer conventions and method-specific use](https://github.com/UMEP-dev/SUEWS/blob/ac1e4964b450de738ff38f894d61b7e146ab1ce1/docs/source/inputs/yaml/layer-conventions.rst).

### Mixed thermal layers

The repo-local target `mixed_thermal_layers` holds a layered thermal profile
(`thermal_layers.dz`, `k`, `rho_cp`) whose published source averages or
combines more than one SUEWS land-cover class (for example, a combined road and
vegetated-soil ground element). Because SUEWS has no `mixed` or `common` key
under `land_cover`, these records stay outside direct `land_cover.<surface>`
export and are skipped during `make validate` (`--supy`), analogous to
`construction`. When a migrated record is retargeted to `mixed_thermal_layers`
to preserve its stable file path under `records/surfaces/<surface>/`, the site
derives the land-cover facet from `target` before the directory name so it does
not appear under that single surface. Exporting a record directly retains its
local fields with citation wrappers as reference evidence rather than a
paste-ready SUEWS configuration fragment, and archetype assembly skips any
`uses:` entry pointing to `mixed_thermal_layers`.

## Parameter classification

How each parameter is classified (its type, and the spatial scale a record's
values describe) follows the baseline in
[#1158](https://github.com/UMEP-dev/SUEWS-database/issues/1158). The results
live in two registries under `schema/`, beside the records. Classification is
never written into a record file: editing a record stales its provenance
sign-offs, and the type of a quantity is a judgement about the parameter
rather than a property of one stored value.

**`schema/parameter_classification.yml`** has one entry per *generalised
parameter path*: `<target>.<dotted leaf path under parameters>`, with every
integer key (a layer index, an hour) written as `*` and a list of mappings
summarised as `.*`. Construction layers therefore give
`construction.roof.*.material`, an hourly profile gives
`profile.traffic.working_day.*`, and a list of scalars such as
`land_cover.bldgs.thermal_layers.dz` stays one path. `generalised_paths()` in
`scripts/check_db.py` is the only implementation; the site build and the tests
reuse it. Each entry carries:

| Field | Values |
| --- | --- |
| `admission` | `held`, `not_exported`, `sources_only`, `site_input`, or `not_a_parameter` for record metadata, links and selectors (`context` fields, construction `*.material` links and `*_insulation_layer` selectors), which are not classified |
| `type` | `model_setting`, `physical_attribute`, `model_coefficient`, or null; under `pending_review` a non-null type is the candidate the review is weighing, not a result |
| `status` | `unclassified` (not yet assessed; the default and not a claim, so `type`, `activity` and `reason` stay null), `clear`, or `pending_review` |
| `reason` | `insufficient_evidence` or `conflicting_evidence`; required with `pending_review`, otherwise null |
| `activity` | true or false for whether the parameter describes human activity; null until assessed |
| `note` | free text, for a pending case what would settle it |
| `record_exceptions` | optional: `<record path>: {admission, type, status, reason, note}`, the record path without `.yml`, for a record whose own evidence places the path differently. It replaces `type`, `status`, `reason` and `note`, and any of those it omits are null. It may also set `admission`, for instance `sources_only` for a record derived exactly from other stored records; without one the path's admission stays. `activity` is always the path's |

**`schema/record_scale.yml`** holds per-record scale results, keyed by record
path without `.yml`, because the same parameter can describe different
objects in different records. Each entry has a `scale` (`material`,
`facet_typology`, `neighbourhood`, or null; under `pending_review` a non-null
scale is the candidate, and under `not_applicable` it is null), a `status`
(`clear`, `not_applicable`, `pending_review`), a `reason`, a `basis`
(`declared` from the record's `applicable_scale`, `record_states`,
`source_states`, `target_only`), optional `flags`, a `note`, and optional
`path_exceptions` keyed by generalised path, each replacing those fields for
that path, flags included (omitted ones are null). The flags are
`footprint_fitted` (fitted to observations over a flux footprint and
assigned to a class), `grid_wide` (the model applies the value across the
whole grid) and `declaration_conflict` (the record's own `applicable_scale`
disagrees with the reviewed scale). The file is separate from a record's own
`applicable_scale` field, which is a claim the record states and counts as
evidence for the result here.

Both files document their vocabularies at the top, and `make check` enforces
them: every generalised path an evidence record carries has exactly one entry
and every entry matches at least one evidence record; an `unclassified` entry
has a null type, activity and reason; a `clear`, `held` parameter has a type;
`pending_review` has a reason; any admission other than `held`, after a
record exception is applied, has a null type; flags come from the
vocabulary; every key in `record_scale.yml` and in `record_exceptions` is an
existing evidence record. Archetypes are not classified in their own right.
A malformed registry (a list where a mapping belongs, a list-valued field, a
duplicate or non-string key) is reported as a check error, never a crash.
The check prints a one-line count by status.

A new path enters the registry `unclassified`, and a record has no
`record_scale.yml` entry until it is reviewed; results come from a reviewed pass. On the site, an evidence record's
parameter row shows a type chip only for a `clear` entry and "under review"
for a `pending_review` one, with any candidate type in the chip's tooltip;
a reviewed scale appears beside the applicable-scale row with its basis and
any flags. `SHOW_CLASSIFICATION` in `scripts/build_site.py` switches the
display off.

## An archetype

```yaml
archetype: archetypes/surfaces/bldgs/helsinki--kumpula
schema_version: '2026.5'
target: land_cover.bldgs
name: Kumpula
place: helsinki
uses:
  albedo: records/surfaces/bldgs/generic--jarvi2011--albedo
  emissivity: records/surfaces/bldgs/helsinki--jarvi2014--emissivity
  drainage: records/surfaces/bldgs/helsinki--jarvi2011--drainage
  ohm:
    summer_wet: records/ohm/helsinki--jarvi2014--buildings
    summer_dry: records/ohm/helsinki--jarvi2014--buildings
    winter_wet: records/ohm/helsinki--jarvi2014--buildings
    winter_dry: records/ohm/helsinki--jarvi2014--buildings
```

`uses:` slots name the role each referenced record plays. OHM is the one
structured slot: the four season/wetness positions of supy's `ohm_coef` are
an assembly decision, so they live here rather than on the coefficient
records. An archetype may also carry its own `parameters:` (scalars asserted
by the legacy composite row itself, e.g. the snow entries) — same rules as a
record.

Because an archetype references records, both provenance layers are
inspectable. The Kumpula page shows that its albedo is a generic building value
and the evidence-review state of that record. A separate composition sidecar
can document and sign off why that generic value was selected for Kumpula and
how every component was mapped; it does not replace the record-level review.

Region archetypes preserve the 22 routing choices in the legacy database.
Northern and Western Europe depart from them in one slot: their buildings now
come from a Swedish entry that holds the values the legacy choice had.
All 22 are **fallbacks**, not claims that every selected component was measured
in, or shown to represent, the named region. Several region routes carry the
same assembly because that is how the legacy table recorded them; the migration
preserves that fact without treating the copies as independent regional
evidence. Their stable paths remain distinct because country archetypes point
to them. The website exposes shared assemblies and the composition review
rather than collapsing those routing identities into fewer entries.

Country archetypes point to their fallback region with `region_ref` and carry
only country-level selections or overrides (such as `uses:` profiles). During
export, `region_ref` is merged recursively; for provenance review, the country
sidecar assesses only the country's own selections and overrides while the
inherited region's review is independent (see
[Assessment and verification states](#assessment-and-verification-states)).

### Typology photographs

A typology is a visual idea, so the site shows a photograph of one where it
can. `db/images.yml` decides which: a typology gets a photograph only if it
is listed there, with the credit and licence the photograph may not be shown
without.

```yaml
release: typology-images-20260821

images:
  archetypes/typologies/sweden--modernism:
    file: sweden--modernism.jpg
    origin_url: https://upload.wikimedia.org/.../1280px-Rinkeby_mot_nordost_1988.jpg
    description_page: https://commons.wikimedia.org/wiki/File:Rinkeby_mot_nordost_1988.jpg
    credit: Holger Ellgaard
    licence: CC BY-SA 3.0
    licence_url: https://creativecommons.org/licenses/by-sa/3.0/
    caption: Rinkeby, Stockholm, seen from the north-east in May 1988
    sha256: 12a43617...
    bytes: 279960
    width: 1280
    height: 849
```

The image files are not repository content. They are individual assets on
the release named at the top of the manifest, and `scripts/build_site.py`
fetches each one from there, checks it against its `sha256`, and publishes
it under the site's own origin. A reader's browser therefore contacts nobody
but the site, and an upstream link that rots cannot blank a page.
`scripts/fetch_images.py` rebuilds that asset set from the recorded origins;
it is the only thing here that contacts them.

The typology records themselves are untouched: their legacy `url` and
`image_source` strings stay verbatim as migrated, and the site reads
neither. Where a licence could not be established from the source, the
record goes under `unresolved:` with a `reason` and a
`what_would_settle_it`, and no image is shown. `make check` requires every
typology carrying a `url` to appear in one section or the other, so an
omission is deliberate rather than silent, and requires a credit and a
licence on everything in `images:`, because that is what publishing under
these licences demands. An `unresolved:` entry may also carry `tracked_by`,
the number of the issue where the question is being settled; the site links
a reader to it rather than leaving the absence unexplained.

A typology with no published photograph carries an invitation to offer one,
backed by the `typology-photo.yml` issue form. The form makes the
photographer and the licence required fields, and the page says so before
anyone starts looking: a photograph offered without terms cannot be
published, and finding that out afterwards wastes the contributor's effort
rather than ours.

#### Offering a photograph

Two things are needed and nothing else: somewhere the photograph can be
fetched from, and terms under which it may be republished with credit.
Public domain, CC0 and the Creative Commons licences all qualify. For
someone else's photograph, the link to the page stating those terms is the
whole of it — a Wikimedia Commons file page or a Flickr photo page usually
says so plainly. For your own, the issue form's declaration is the grant,
made from your own account and timestamped, which is why it asks you to
choose the licence deliberately: a licence cannot be withdrawn from copies
already published.

The credit you give is published as you write it, so it may be a name, a
pseudonym or a username — Creative Commons licences allow attribution by
pseudonym, and the site does not care which you use. It persists: a credit
travels into this repository, its history and its release assets, and stays
there after the record itself changes.

Do not post an email address or any other private contact detail in the
issue. None is needed — a GitHub account is contact enough, and questions
are asked in the thread — and a public issue keeps what is posted to it,
including in its edit history.

Photographs should show a street or a group of buildings rather than any
individual. Anyone visible should be incidental to the view.

## Using the database with SUEWS

```sh
python scripts/export_record.py archetypes/surfaces/bldgs/helsinki--kumpula
```

renders a model-ready fragment: every value becomes supy's RefValue form

```yaml
alb:
  value: 0.15
  ref:
    ID: records/surfaces/bldgs/generic--jarvi2011--albedo
    DOI: 10.1016/j.jhydrol.2011.10.001
    desc: Jarvi et al. (2011), Table 2(a), Building column, albedo row (p. 223)
```

which pastes directly into a SUEWS YAML configuration under the path named
by `target` (`sites[].properties.land_cover.bldgs` here). The citation
travels with the value into the user's config.

- `ref.ID` is the path of the record that holds the value, so
  `https://database.suews.io/<ID>.html` opens its page. It is never a source key.
- `ref.DOI` is the DOI of the effective source, and is left out when the source
  has none.
- `ref.desc` names the effective source by author and year, and by title as well
  when it has no DOI. It adds the table, section or dataset row that states the
  value, with its page, only from a `parameter_source` item of the provenance
  sidecar that covers the parameter, under a supported `values` finding. When an
  item lists several places, the one marked `states_values: true` is cited;
  without a mark none is, because their order does not say which one states the
  value. A place marked `states_values: false` is never cited. The option codes
  `lai_type` and `drain_eq` get a place only from an item that names them in
  `parameter_paths`. A record with `source: unreferenced` says
  `SUEWS-database record (currently unreferenced in database)`.
- The text is plain ASCII: accents are dropped and dashes become hyphens.

Place, urban setting, representativeness and applicable scale stay on the
record page and are not repeated in `ref.desc`.
Where a record declares `parameter_provenance`, the affected value (or scalar
`DayProfile`, via its sibling `ref`) instead carries its effective field-level
source, followed by any `source_bounds`; all other values retain the
record-level citation. The record page labels those fields explicitly and the
source page lists records that cite a publication through either route.
This is verified end to end:
`make validate` checks every fragment against the supy data model
(`PavedProperties`, `SnowParams`, `HourlyProfile`, ...), and fragments
merged into supy's sample configuration load through
`SUEWSConfig.from_yaml`.

## Adding a value

1. Copy the nearest record in `db/records/` as a template. Name the file
   `<place>--<sourcekey>--<what>.yml` and set `record:` to match its path.
2. Use supy's canonical parameter names (the existing records and
   `schema/table_mapping.yml` show the vocabulary; supy's own docs are the
   reference).
3. Add the citation to `db/sources.yml` (key: `<firstauthor><year>`) and,
   if the place is new, add it to `db/places.yml`.
4. Set `place`, `representativeness`, `applicable_scale` and `method` honestly. Add
   `urban_setting` only when the source establishes one of its controlled
   values. `generic` is a valid representativeness answer; a fabricated site
   or inferred urban setting is not.
5. Run `make check` (structure, references, coupling rules) and, with supy
   installed, `make validate`. Open a PR; CI runs the same checks.

One value per PR is fine. A full surface description is better assembled as
an archetype referencing your new records.

## Versioning and migration

The whole database sits in git: a value's history is `git log` on its
record file, and a contribution is a reviewable diff of one or two small
YAML files. `schema_version` pins each record to the supy schema its names
were verified against; when supy's data model changes shape, records are
migrated mechanically (supy ships schema-migration tooling) and the pin
advances in the same commit — the same discipline the migration itself
followed, where `schema/migration_census.yml` proves every legacy cell
landed exactly once.
