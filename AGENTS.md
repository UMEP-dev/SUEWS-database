# Working in this repository

Shared instructions for Claude Code, Codex, and other coding agents. `AGENTS.md` is canonical; `CLAUDE.md` imports it for compatibility. Edit AGENTS.md (and AGENT_GUIDE.md where present), never the CLAUDE.md compatibility loader. Tool-specific commands below apply only when that tool is available; other agents should read the referenced procedure and use their equivalent tools.

Instructions for any coding agent working on the SUEWS parameter database —
Claude Code, Codex, Cursor, or anything else. This file is the canonical one;
`CLAUDE.md` points here so the two cannot drift apart.

## What this repository is

A curated, citable parameter database for the SUEWS urban climate model. 840
evidence records under `db/records/`, 319 typologies under `db/archetypes/`,
66 sources in `db/sources.yml`, 260 places in `db/places.yml`. The YAML is the
canonical store. `scripts/build_site.py` generates the browse site from it, and
the site deploys to GitHub Pages on every push to `main`.

Every value is supposed to carry its provenance. Some do not, and that is the
work.

## Scope: data, not integrations

This repository holds the data, checks it, and publishes it. It does not hold
code that consumes the data on another tool's behalf.

Concretely: reading a released bundle into the dictionary the UMEP plugins work
from belongs in **supy**, in `UMEP-dev/SUEWS` — supy is already a UMEP
dependency, so a reader shipped there reaches UMEP without a new dependency and
without tying plugin releases to this repository's format. That work is tracked
as `UMEP-dev/SUEWS#1715`.

What stays here is publication: the records, `make check`, the browse site, the
model-ready fragment export, and the release bundle downstream tools read
(#48). An integration layer for a particular consumer belongs in that
consumer's package, not in this one.

## The rule that matters most

**Never invent a citation, DOI, author, year, or source key.**

A plausible-looking citation attached to a value nobody checked is the worst
outcome anyone can produce here. It is invisible once merged, it survives
review, and it corrupts the one thing this database exists to provide. A source
key already existing in `db/sources.yml` is *not* evidence that the paper
contains a given value.

Three corollaries:

- **Never change a parameter value because someone reported it looks wrong.** A
  value changes only when the cited source has been read and shown to say
  something different. "This seems high" justifies investigation, never an edit.
- **Never attribute a derived parameter to the source of its underlying
  observations.** Where a coefficient was *fitted* to someone's measurements,
  crediting the measurer with the coefficient is a fabrication. The record
  format currently cannot express this case at all; see the escalation rule
  below.
- **Never rename or relabel an entry from its contents alone.** A `name` or
  `description` that disagrees with what the entry holds shows that something
  needs checking, not which side is wrong. Before proposing a new label, or
  concluding that two entries were swapped, trace where the entry came from:
  its history in the UMEP workbook it was migrated from, the typology
  photograph and its description page, the publications it or its components
  cite, and the study site itself. The recipe is in
  `.agents/skills/mend-record/reference/problem-classes.md`, "The name or
  description is wrong".

Escalating a problem you cannot settle is a **successful** outcome, not a
failure. Say what you found, what would settle it, and who could settle it.

## Procedures

Repository procedures live in `.agents/skills/<name>/SKILL.md` (with
`.claude/skills` symlinked to `../.agents/skills` for Claude Code discovery).
They are plain Markdown with YAML frontmatter following the Agent Skills
convention and are readable by any agent.

- **`.agents/skills/mend-record/SKILL.md`** — take a reported problem with a
  record from noticing to merged fix: record it as a structured issue,
  investigate it against the sources, then either fix it in a pull request that
  closes the issue, or escalate. Its `.agents/skills/mend-record/reference/problem-classes.md` gives one
  recipe per problem class, each stating what would settle the question and what
  would not.

**If you are handling a data problem, read that file before touching anything.**
If your agent has no mechanism for loading skills, read it as an ordinary
Markdown file — it is written to work that way.

## Record format

A record carries `record`, `schema_version`, `target` (a dotted SUEWS parameter
path), `name`, `source` (a key into `db/sources.yml`, or the literal
`unreferenced`), often `place` (a key into `db/places.yml`), sometimes
`legacy_id`, and a `parameters` mapping. `docs/FORMAT.md` is the full
specification.

Record paths are identity: they appear in issue reports and in every site URL.
Do not rename or move a record file as a side effect of another change.

## Checks

```bash
make check          # structure, references, places/sources, coupling rules
make check-strict   # as check, but coupling warnings fail
make validate       # check + validate every fragment against the supy data model
make export REC=<record path>    # the model-ready fragment for one record
python3 scripts/build_site.py --out site    # rebuild the browse site
python3 scripts/build_site.py --offline     # ...without fetching photographs
python3 scripts/fetch_images.py  # restage the typology photographs from their
                                 # origins, for upload to their release
```

The site build fetches the typology photographs from the release named in
`db/images.yml` and fails if one is missing or does not match its recorded
`sha256` — a wrong image is worse than a missing one. `--offline` skips that
and omits any photograph not already cached, which is what you want when
iterating on the site without network. `docs/FORMAT.md` explains the
manifest; the rule it enforces is that no photograph reaches a reader
without its credit and licence.

`make check` must exit 0 before anything is committed. It reports two kinds of
finding beyond structural errors:

- **linkage warnings** — coupling rules across records;
- **quality warnings** — duplicate value sets, shared-profile clusters, suspect
  names (test fixtures, sample runs).

Both are **for human adjudication and are never auto-fixed**. Do not "clean them
up". Do not let their count rise; state the before and after count in any pull
request that touches data.

## Licence

Data (`db/`, `schema/`, `docs/`) is CC BY 4.0; code (`scripts/`, `tests/`)
is MPL-2.0, matching SUEWS. Attribution-only rather than share-alike is
deliberate: values travel from here into SUEWS configurations and into supy,
and a copyleft data licence would follow them.

Two consequences worth holding on to. A contribution has to be offered under
those terms, so never import data whose own licence is more restrictive
without saying so in the pull request. And the typology photographs are
deliberately release assets rather than repository content, each under its
own licence — that is what keeps a share-alike image licence out of a
CC BY 4.0 repository.

## Contributing changes

- `main` is protected: a pull request is the only route in, and CI (`check`)
  runs on every one.
- One problem, one pull request. Do not sweep several records into one change,
  however similar they look — each carries its own evidence.
- **One exception, deliberately narrow: source-registry metadata.** A
  correction confined to bibliographic fields in `db/sources.yml` (a title
  typo, a DOI stored as a resolver URL, a misspelled author, a wrong item
  type) may be batched with others of its kind into a single pull request,
  because it changes no parameter value, place, method or representativeness.
  A batch is admissible only when all of these hold:
  - every correction was verified independently against its own authoritative
    locator, and that locator appears in the pull request body;
  - the body carries one `Fixes #N` line per issue, so each closes on its own
    evidence;
  - the diff touches `db/sources.yml` and nothing else;
  - no correction in it required choosing between two defensible readings.
    Anything that did leaves the batch and gets its own pull request.

  Correct metadata is still never evidence that a publication supports a
  record's value. The cost of batching is real: a reviewer checking fifteen
  locators in one diff is likelier to wave it through than one checking a
  single locator, and a bad correction can no longer be reverted alone. Batch
  only where the corrections are genuinely mechanical.
- Never merge your own work unless the person you are working with says so in
  that session.
- Never close a record-specific problem issue by hand; let its correction pull
  request close it with `Closes #N`.
- An umbrella or tracking issue may be closed manually as completed after all
  delivery pull requests have merged and its acceptance criteria are satisfied.
  Add a final comment linking the merged pull requests and identifying any
  intentionally unresolved follow-up work. Manual closure requires Ting's
  explicit approval in that session.
- Commit messages and pull request bodies say **what changed and why it is
  correct**. They never record how the problem reached you, which conversation
  it came from, or who said what in private.

## Reporting problems

The site carries a **Report an issue** button on every record page, backed by
two issue forms in `.github/ISSUE_TEMPLATE/`:
`.github/ISSUE_TEMPLATE/record-issue.yml` (label `data problem`) and
`.github/ISSUE_TEMPLATE/site-issue.yml` (label `site problem`). A hand-written issue
should use the same headed sections the form produces, so triage looks the same
either way. The `mend-record` skill gives the exact shape.

While the structure is still being shaped, a floating **Report an issue**
control also rides on every page — record-scoped on a record page, page-scoped
everywhere else, with the page address filled in for you. It is deliberately
temporary: `FLOATING_REPORT` in `scripts/build_site.py` turns it off, and with
it off the site builds byte for byte as it did before. Remove it once the
structure has settled. Nothing depends on it — the record button and the footer
link stand on their own, and it leaves behind no template, label or stored
state.

## Agent workflow

- Work in a git worktree when making changes; `main` is protected and a pull request is the only route in.
- Skills live in `.agents/skills/` (discovered automatically by Codex, Antigravity, Gemini CLI, Cursor, and GitHub Copilot) and are exposed at `.claude/skills/` via a compatibility symlink for Claude Code; other agents can read the same `SKILL.md` files as ordinary Markdown.
