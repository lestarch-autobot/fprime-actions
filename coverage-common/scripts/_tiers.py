"""Badge-tier computation shared by the catalog, CodeQL and checks scripts.

Tiers (best to worst): platinum, gold, silver, bronze, and ungraded for a
component that fails CI.  A module's overall tier is the lowest tier of its
graded categories; :func:`grade_table` describes every bar and is rendered
as the appendix page each badge links to.

    * coverage:        line-coverage percent against configurable thresholds
                       (the metric ``compare.py`` gates regressions on);
                       no coverage data is bronze
    * static analysis: worst finding severity (:func:`codeql_tier`)
    * checklist:       rows of the filled checklist (:func:`checklist_tier`)
    * SDD:             structure of docs/sdd.md (component-checks check_sdd.py)

Integration tests and integration test coverage are described but not graded.
"""

from __future__ import annotations

from dataclasses import dataclass

TIERS = ("platinum", "gold", "silver", "bronze", "ungraded")

#: Normalized severity buckets, ordered worst-first.
SEVERITY_ORDER = ("error", "medium", "low")


@dataclass(frozen=True)
class CoverageThresholds:
    """Line-coverage percentage cut-offs for each tier."""

    platinum: float = 95.0
    gold: float = 90.0
    silver: float = 80.0


def coverage_tier(line_pct: float, has_coverage: bool, thresholds: CoverageThresholds) -> str:
    if not has_coverage:
        return "bronze"
    if line_pct >= thresholds.platinum:
        return "platinum"
    if line_pct >= thresholds.gold:
        return "gold"
    if line_pct >= thresholds.silver:
        return "silver"
    return "bronze"


def normalize_severity(level: str, security_severity: float | None = None) -> str:
    """Collapse SARIF levels / security severities into error, medium, or low.

    ``security_severity`` (CodeQL's ``security-severity`` rule property,
    0.0-10.0) takes precedence when provided: >= 7.0 is error (high/critical),
    >= 4.0 is medium, below is low.  Otherwise the SARIF ``level`` maps
    error -> error, warning -> medium, note/none -> low.
    """
    if security_severity is not None:
        if security_severity >= 7.0:
            return "error"
        if security_severity >= 4.0:
            return "medium"
        return "low"
    level = (level or "").lower()
    if level == "error":
        return "error"
    if level == "warning":
        return "medium"
    return "low"


def codeql_tier(worst_severity: str | None) -> str:
    """Map the worst normalized severity in a module to a tier.

    No finding is platinum; findings below high severity (``low``,
    ``medium``) are gold; a high-severity finding (``error``) is silver.
    Static analysis is not required below gold, so it never grades lower.
    """
    if worst_severity is None:
        return "platinum"
    if worst_severity in ("low", "medium"):
        return "gold"
    return "silver"


#: Rows whose NO or UNCHECKED keeps a component from gold: requirements (1),
#: design (2), unit testing (4), "builds into a deployment" and "CI passes".
#: The rest (implementation rules of section 3, 5.1, 5.3, 5.4) may be NO at gold.
_CRITICAL_SECTIONS = ("1.", "2.", "4.")
_DEPLOYMENT_ITEM = "5.2"
_HARDWARE_ITEM = "5.3"
_CI_ITEM = "5.5"
_HUMAN_KINDS = ("review", "override")


def checklist_tier(items: list | None) -> str:
    """Grade a component by the rows of its filled development checklist.

    ``items`` are rows of fprime-auto-checklist's checklist.json reduced to
    ``{"id", "status", "stale", "kind"}``; ``None`` or no rows means no
    checklist is published.

        * ungraded: "CI passes" (5.5) is NO
        * silver:   no checklist is needed up to silver, so this is the grade
                    without one, and with one that misses gold
        * gold:     a checklist is published; no critical row (1, 2, 4, 5.2,
                    5.5) is NO or UNCHECKED
        * platinum: no row is NO, UNCHECKED, awaiting review (REVIEW) or
                    STALE, and the hardware run (5.3) is YES, or N/A by a
                    recorded human decision

    N/A otherwise never counts against a tier.  A status that is not one of
    the tool's words reads as UNCHECKED.  The checklist never grades bronze:
    bronze only asks that the component compiles and CI passes.
    """
    rows = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        status = str(item.get("status", "")).strip().upper()
        if status not in ("YES", "NO", "N/A", "REVIEW", "UNCHECKED"):
            status = "UNCHECKED"
        rows[item["id"]] = (status, bool(item.get("stale")), item.get("kind"))
    if not rows:
        return "silver"

    def status_of(item_id: str) -> str:
        return rows.get(item_id, ("UNCHECKED", False, None))[0]

    if status_of(_CI_ITEM) == "NO":
        return "ungraded"
    critical = [
        status_of(item_id)
        for item_id in {*rows, _DEPLOYMENT_ITEM, _CI_ITEM}
        if item_id.startswith(_CRITICAL_SECTIONS) or item_id in (_DEPLOYMENT_ITEM, _CI_ITEM)
    ]
    if "NO" in critical or "UNCHECKED" in critical:
        return "silver"
    hardware, _stale, hardware_kind = rows.get(_HARDWARE_ITEM, ("UNCHECKED", False, None))
    on_hardware = hardware == "YES" or (hardware == "N/A" and hardware_kind in _HUMAN_KINDS)
    if (
        not on_hardware
        or any(status in ("NO", "UNCHECKED", "REVIEW") for status, _stale, _kind in rows.values())
        or any(stale for _status, stale, _kind in rows.values())
    ):
        return "gold"
    return "platinum"


def checks_summary_tier(summary: dict | None) -> str:
    """Checklist tier of a module's published checks summary.

    Only the rows of a filled checklist grade; check results without one
    (no checklist tool run), or no summary at all, read as "no checklist".
    """
    checklist = summary.get("checklist") if isinstance(summary, dict) else None
    return checklist_tier(checklist.get("items") if isinstance(checklist, dict) else None)


#: Grade descriptions: category -> (title, enabled, {tier: bar}).  The single
#: source for the appendix page (grades.html) every badge links to.
GRADE_ORDER = ("bronze", "silver", "gold", "platinum")
GRADE_SUMMARIES = {
    "bronze": "It does not break anything: it compiles and CI passes.",
    "silver": "Reasonable software without process: unit tests pass with decent coverage, and it has some SDD.",
    "gold": (
        "A platinum component that is not quite there: it has a checklist, "
        "which may hold less critical NOs, and may have some static analysis defects."
    ),
    "platinum": (
        "No NO and no UNCHECKED in the checklist, runs on hardware, " "and unit test coverage is near complete."
    ),
    "ungraded": "Below bronze: the component fails CI.",
}


#: Checklist rows a gold component may not leave NO or UNCHECKED.
CRITICAL_ROWS = (
    ("1.x", "Requirements"),
    ("2.x", "Design"),
    ("4.x", "Unit testing"),
    ("5.2", "Built into a deployment"),
    ("5.5", "CI passes"),
)
CHECKLIST_NOTE = "Platinum also needs no row in review or stale."


def grade_table(thresholds: CoverageThresholds) -> list:
    """Rows of the grade description table: (key, title, enabled, bars by tier).

    A bar of "-" means the category requires nothing at that grade.
    """
    build = "Builds, passes CI"
    return [
        ("build", "Build and CI", True, {"bronze": build, "silver": build, "gold": build, "platinum": build}),
        (
            "ut",
            "Unit test coverage",
            True,
            {
                "bronze": "-",
                "silver": f"UT coverage \u2265 {thresholds.silver:g}%",
                "gold": f"UT coverage \u2265 {thresholds.gold:g}%",
                "platinum": f"UT coverage \u2265 {thresholds.platinum:g}%",
            },
        ),
        (
            "sdd",
            "Software Description Document",
            True,
            {
                "bronze": "-",
                "silver": "Has an introduction",
                "gold": "Introduction, design section, port table",
                "platinum": "All sections, all tables",
            },
        ),
        (
            "static",
            "Static analysis",
            True,
            {
                "bronze": "-",
                "silver": "-",
                "gold": "No high severity findings",
                "platinum": "No findings",
            },
        ),
        (
            "checklist",
            "Component development checklist",
            True,
            {
                "bronze": "-",
                "silver": "-",
                "gold": "No NO nor UNCHECKED in critical rows",
                "platinum": "No NO nor UNCHECKED rows; runs on hardware",
            },
        ),
        (
            "int-tests",
            "Integration tests",
            False,
            {"bronze": "-", "silver": "-", "gold": "Has integration tests", "platinum": "All pass"},
        ),
        (
            "int",
            "Integration test coverage",
            False,
            {"bronze": "-", "silver": "-", "gold": "-", "platinum": "High coverage"},
        ),
    ]
