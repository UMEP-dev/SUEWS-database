"""Short citations for exported values: who, when, and where in the source.

An exported ``ref.desc`` names the effective source and, where the record's
provenance sidecar has verified it, the table, section or dataset row that
states the value: ``Ward et al. (2016), Appendix A, Table A1 (p. 29)``. Text is
plain ASCII, so a fragment pastes cleanly into a SUEWS YAML configuration.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import yaml

PROVENANCE = Path(__file__).resolve().parent.parent / "db" / "provenance"
UNREFERENCED = "SUEWS-database record (currently unreferenced in database)"

# One name part made only of initials: "C. S. B.", "H.C.", "X.-Q.", "K", "Lb".
_INITIALS = re.compile(r"(?:[A-Z][.\s-]*){1,4}")
# SUEWS's own option codes. A paper's table does not print them, so they get a
# location only from evidence that names them.
_OPTION_CODES = {"drain_eq", "lai_type"}
_PUNCTUATION = str.maketrans(
    {
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u00d7": "x",
        "\u00b7": ".",
        "\u00df": "ss",
        "\u00e6": "ae",
        "\u00f8": "o",
        "\u00d8": "O",
        "\u0142": "l",
        "\u0141": "L",
    }
)


def ascii_text(text):
    """Return text in ASCII: accents dropped, dashes and quotes made plain."""
    decomposed = unicodedata.normalize("NFKD", str(text).translate(_PUNCTUATION))
    return decomposed.encode("ascii", "ignore").decode()


def _surname(name):
    """Drop the initials around a surname: ``C. S. B. Grimmond``, ``Havu M.``."""
    words = [word for word in name.split() if not _INITIALS.fullmatch(word)]
    return " ".join(words)


def author_surnames(author):
    """Return the surnames in a source's ``author`` text, in order.

    The registry holds several styles: ``Ward, H. C.; Järvi, L.``,
    ``Ao, X., C. S. B. Grimmond``, ``Havu M., Kulmala L. and Järvi L``, and
    organisations. An organisation is returned whole.
    """
    author = author.strip().rstrip(";").strip()
    if ";" in author:
        people = [person.strip() for person in author.split(";")]
        return [_surname(p.split(",")[0]) for p in people if p]

    listed = re.sub(r"\s*(?:,\s*)?(?:&|\band\b)\s*", ", ", author)
    parts = [part.strip() for part in listed.split(",") if part.strip()]
    if listed == author and len(parts) <= 2:
        # "Högström, Ulf" is one person; "Urban Meteorology Group, University
        # of Reading" and a name without a comma are organisations.
        is_person = len(parts) == 2 and " " not in parts[0]
        return parts[:1] if is_person else [author]
    return [surname for part in parts if (surname := _surname(part))]


def author_year(source):
    """Return ``Ward et al. (2016)`` for one ``db/sources.yml`` entry."""
    names = author_surnames(source["author"]) if source.get("author") else []
    if not names:
        label = source.get("title") or ""
    elif len(names) <= 2:
        label = " and ".join(names)
    else:
        label = f"{names[0]} et al."
    if source.get("year"):
        label = f"{label} ({source['year']})"
    if source.get("type") == "dataRepository":
        label = f"{label} dataset"
    return ascii_text(label).strip()


@lru_cache(maxsize=None)
def _assessment(entry_key):
    """Return the provenance assessment of an entry, or an empty mapping."""
    path = PROVENANCE / f"{entry_key}.yml"
    if not path.is_file():
        return {}
    return yaml.safe_load(path.read_text()).get("assessment") or {}


def _covers(evidence, parameter_path):
    """Whether evidence applies to the parameter: unscoped, itself or a parent."""
    scopes = evidence.get("parameter_paths")
    return not scopes or any(
        parameter_path == scope or parameter_path.startswith(f"{scope}.")
        for scope in scopes
    )


def verified_locator(assessment, source_key, parameter_path):
    """Return where the source states the value, or None if that is not settled.

    Only a ``parameter_source`` item of the effective source counts, under a
    supported ``values`` finding that cites it or for a parameter it names. A
    source that merely supplied inputs, or could not be opened, gets no
    locator: its citation must not suggest that the value is printed there.

    An item often lists the site or the method beside the table. Its order
    says nothing about which place states the value, so with several places the
    one marked ``states_values`` is cited, or none. A place marked false is
    never cited, not even when it is the only one.
    """
    finding = (assessment.get("findings") or {}).get("values") or {}
    if finding.get("conclusion") != "supported":
        return None
    cited = set(finding.get("evidence_ids") or [])
    locators = []
    for evidence in assessment.get("evidence") or []:
        if (
            evidence.get("role") != "parameter_source"
            or evidence.get("source") != source_key
            or not _covers(evidence, parameter_path)
        ):
            continue
        named = parameter_path in (evidence.get("parameter_paths") or [])
        if named or (
            evidence.get("id") in cited
            and parameter_path.rsplit(".", 1)[-1] not in _OPTION_CODES
        ):
            locators += [
                locator
                for locator in evidence.get("locators") or []
                if locator.get("states_values") is not False
            ]
    marked = [locator for locator in locators if locator.get("states_values")]
    if marked:
        return marked[0]
    return locators[0] if len(locators) == 1 else None


def describe_locator(locator, source):
    """Return ``Appendix A, Table A1 (p. 29)`` for one evidence locator."""
    text = ascii_text(locator["label"]).strip()
    page = locator.get("page")
    if page is None:
        return text
    pages = ascii_text(page).strip()
    # Guidelines number pages within chapters: "3-45" is one page of CIBSE.
    is_range = "-" in pages and source.get("type") != "Guideline"
    prefix = "pp." if is_range or "," in pages else "p."
    return f"{text} ({prefix} {pages})"


def citation(entry_key, source_key, source, parameter_path):
    """Return the ``ref.desc`` text for one exported parameter."""
    if source_key in (None, "unreferenced"):
        return UNREFERENCED
    label = author_year(source)
    locator = verified_locator(
        _assessment(entry_key) if entry_key else {}, source_key, parameter_path
    )
    if not source.get("doi") and source.get("title"):
        # Several releases share "UMEP-dev (2020)"; without a DOI only the title
        # tells them apart.
        label = f"{label}, {ascii_text(source['title'])}"
    return f"{label}, {describe_locator(locator, source)}" if locator else label
