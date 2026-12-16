# Problem classes

One recipe per option in the report form's dropdown, with "Something else"
split into its two common cases: a wrong name or description, and a suspect
name. Each states what to read, what would settle the question, and what would
not. The last column is the one that matters: most wrong fixes come from
treating suggestive evidence as conclusive.

The queue as it stands (from `make check` and the record survey): 40 records
with `source: unreferenced`, 35 cross-record duplicate value sets, 2
shared-profile clusters covering 460 LUCY records, roughly 28 suspect names,
and 3 LAI linkage warnings.

## The citation is wrong or missing

**Read**: the record file; its `name` string; `db/sources.yml`; the source
pages of records with the same `target` and `place`.

**What settles it**: the name string carries an author and year, a matching key
already exists in `db/sources.yml` with a DOI, *and* the publication is
confirmed to contain that parameter for that surface. All three. A key that
exists is not evidence that the paper contains the value.

**What does not settle it**: an author-year in the name alone. A survey of the
40 unreferenced records found exactly one with a recoverable author-year, and
that one turned out to be a derived-parameter case rather than a missing
citation. Similarity to a neighbouring record does not settle it either —
adjacent records in the legacy tables often came from different studies.

**If the source is not in `db/sources.yml`**: verify the DOI through Crossref
before adding it, and add the entry in the same PR. Never construct a DOI from
an author and year.

**Escalate when** the name carries a citation but the paper cannot be obtained,
or when the paper is obtained and does not contain the value.

## The value is derived from other data, not measured in the cited source

**Always escalate.** The record format cannot express two provenances. See
"What the schema cannot express" in SKILL.md. Fixing this inside one record
means either crediting an author with numbers they did not publish, or hiding a
provenance link — both worse than the current honest `unreferenced`.

**What to do instead**: comment on the issue with the two publications you
identified, name which is the observation and which the fitting, and say that
resolution needs the schema change.

## This duplicates another record

**Read**: both records; `make check`'s duplicate-values warnings, which already
list exact cross-record repeats.

**What settles it**: nothing you can act on alone. Identical values can mean the
same measurement entered twice, or two studies independently reporting the same
rounded standard value, or one study quoting another. These are different
things and only the first is a duplicate.

**Escalate** with both paths, both sources, and which of the three readings the
evidence favours. A merge or deletion is a curation decision.

Note the shared-profile clusters separately: 230 LUCY records carrying 7
distinct value sets is a data-modelling artefact of the legacy tables, not 230
duplicate mistakes. Do not report those as duplicates.

## The place or representativeness is wrong

**Read**: the record's `place`; `db/places.yml`; the source publication's study
site.

**What settles it**: the publication names a different site, or names a site not
in the registry (in which case add it to `db/places.yml` with coordinates in
the same PR).

**What does not settle it**: the author's affiliation. Papers routinely report
measurements from somewhere other than where their authors work.

Representativeness (`site`, `city`, `regional`, `generic`) is evidence quality,
not location, and must never be changed to make a place fit.

## The value looks wrong

**Read**: the record; the cited source; the same parameter across other records
for the same surface, for a sense of range.

**What settles it**: the cited source states a different number, or states the
number in different units. Unit mismatches are the most common real defect
here and the most checkable.

**What does not settle it**: an outlying value. Real measurements are sometimes
extreme, and the database's job is to record what was published, not to make
the distribution tidy. An outlier with a checked citation stays.

**Escalate** when the source supports the value and the reporter disputes the
source. That is a scientific disagreement, not a data error.

## The name or description is wrong

Reported as "Something else". This covers an entry's `name`, or a
typology's `description`, that disagrees with what the entry holds, including
the suspicion that two entries were swapped. It does not cover renaming a file: record paths are
identity and stay put. An entry that reads as a test fixture or sample run — in
its `name`, `description`, path, historical name, sidecar or source — is not a
wrong name: it follows "Suspect names" below, never this recipe. A general
cleanup plan (such as an umbrella issue) may prioritise which labels to
investigate, but never replaces tracing each entry's own sources.

**Read, in this order, before proposing anything**:

- the entry, every component it selects, and the entries that select it or
  share its components;
- the entry's own history in this repository (`git log --follow` on its file)
  and its existing provenance sidecar, whose findings often hold the original
  reasoning and issue links;
- its history in the UMEP workbook it was migrated from
  (`suews_database_manager/data/database.xlsx` in `UMEP-dev/UMEP`). Its
  history is not on the default branch, where the file was re-added in one
  2026 commit: use `git log --all -- <path>` (the `QGIS4` branch carries it).
  The version the database was migrated from is UMEP commit `699d90b`, whose
  sha256 matches `schema/provenance.yml`; the same file is kept in this
  repository's history at `746dcd5:database.xlsx`. `legacy_id` holds the
  value, or values, in the sheet's ID column. Most sheets were renumbered in
  November 2024, and names are not unique within a sheet, so match earlier
  versions on name, surface and origin together. Note when the label and the selection
  each took their present form, and what was added in the same change. If the
  history starts with the label already in place, it settles nothing either
  way. An absent `legacy_id` does not by itself prove there is no workbook
  lineage: check migration history first; for a genuinely new entry added
  directly to this repository, trace the introducing pull request and
  author-supplied evidence instead and say so in the pull request;
- the photograph of the entry if it is a typology, and of every typology that
  uses it, directly or through other entries (follow `uses:` upward). Not
  every typology has one; where none exists, say so. `db/images.yml` holds the
  `caption` and `description_page`, or the reason an image is unresolved; the
  typology file keeps the legacy `url` and `image_source`. Look at the
  photograph itself as well as its caption: it often shows the building type
  outright;
- the publications needed to establish the entry's intended identity and
  selection. Obtain and read the full text, theses and books included, rather
  than an abstract or a citing paper. Publications governing unchanged
  component values that do not bear on the label need not block a well-backed
  label fix, but if an unavailable publication could settle a competing reading
  of the label or selection, say so and escalate, as for a missing citation;
- the study site: coordinates in the publications or `db/places.yml`, and what
  stood there at the time of the study.

**What settles it**: the traced sources say what the entry was meant to
describe, and the selection matches that while the label does not. The fix is
then a new label, worded from what the traced sources say, never composed from
the components. Where one traced identity governs both an entry's `name` and
its paired typology's `description`, both edits may travel in the same pull
request with the shared evidence. It changes no parameter value. The release
bundle carries the corrected label, and the browse site displays corrected
names. It does change the entry's
record revision, so every sidecar that fingerprints the entry, or quotes its
old label, goes stale and is re-collected in the same pull request. `make check`
after the edit reports sidecars with stale fingerprints (note that
`scripts/check_db.py` caps displayed provenance errors at 30, so inspect the
full count or re-run until zero); sidecars that only quote the old label are
caught by no check, so search `db/provenance/` for it. Follow
`docs/PROVENANCE_RUNNER.md`: `prepare --mode composition` (or `--mode evidence`
for evidence records, or `--mode all` whenever a relabel invalidates both kinds
of sidecar at once, since collection validates the combined database)
`--reassess-existing --out <dir>` (without `--reassess-existing`, entries that
already have a sidecar are not queued as pending), a fresh response for each
affected entry, `collect --run <dir>`, then copying the candidates into
`db/provenance/` by hand, because the runner never edits the database. A passing fingerprint does not validate stale prose: check
every component claim in each reassessed sidecar (`place`, `representativeness`,
`source`, `name`) against its current canonical YAML. Re-collection changes an
entry's `evidence_revision` whenever reviewed fields change (`assessed_at` is
excluded), which makes any verifier attestation on it stale; say so in the pull
request. Phase 3 in SKILL.md counts this re-collection as part of the relabel.

**What does not settle it**: the mismatch itself. A label that disagrees with
its components can be an incomplete label, a wrong selection, a deliberate
stand-in, or two entries added together and linked as intended. A resemblance
between two entries is not evidence that they were exchanged.

**Escalate when** the traced sources point both ways, or when the label is
right and the selection is wrong. Choosing another component changes exported
values and is usually a choice among several candidates, so it goes to a
human under Phase 3 in SKILL.md, never into a relabelling pull request.

**State in the pull request** which sources were traced, what each showed
(with locators), and what remains inferred.

## Suspect names

Also reported as "Something else". Entries that read as test fixtures or sample
runs — `OBTESTCASE`, `[sample run]`, `(sample data)` — belong here whether the
marker appears in `name` (which `make check` flags automatically) or in
`description`, the record path, the pre-migration name, the sidecar, or the
traced source. Whether they are deleted, renamed or kept as fixtures is a
curation decision about what the database is for.

**Always escalate.** Never delete a record on this basis: the values may be in
use in a typology, and `make check`'s linkage pass will not necessarily catch
every reference.
