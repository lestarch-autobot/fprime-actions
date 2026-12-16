"""Badge-tier computation shared by the catalog and CodeQL scripts.

Tiers (best to worst): platinum, gold, silver, bronze.

Coverage tiers are driven by line-coverage percent -- the same metric the
delta detector (``compare.py``) uses for its regression gate -- against
configurable thresholds.  Modules with no coverage data are bronze.

CodeQL tiers are driven by the worst finding severity:
    * no findings          -> platinum (gold is also "no findings"; the
                              distinction is reserved for future criteria,
                              so today a clean module earns platinum)
    * worst is low/note    -> silver
    * worst is medium or
      error/high/critical  -> bronze
"""

from __future__ import annotations

from dataclasses import dataclass

TIERS = ("platinum", "gold", "silver", "bronze")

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
    """Map the worst normalized severity in a module to a tier."""
    if worst_severity is None:
        return "platinum"
    if worst_severity == "low":
        return "silver"
    return "bronze"


def checks_tier(passed: int, failed: int) -> str:
    """Map checklist-check pass/fail counts to a tier.

    All passing is platinum; otherwise the pass ratio maps through the
    default coverage-style cut-offs (>= 90% gold, >= 80% silver, else
    bronze).  No graded checks at all is bronze.
    """
    graded = passed + failed
    if graded <= 0:
        return "bronze"
    if failed == 0:
        return "platinum"
    ratio = 100.0 * passed / graded
    if ratio >= 90.0:
        return "gold"
    if ratio >= 80.0:
        return "silver"
    return "bronze"


#: Checklist sections a tier's gate owns, by item-id prefix; 5.2 (builds into
#: a deployment) and 5.5 (CI passes) belong to silver.
_SILVER_ROWS = ("1.", "2.", "3.")
_SILVER_ITEMS = ("5.2", "5.5")
_GOLD_ROWS = ("4.",)
_HARDWARE_ITEM = "5.3"


def checklist_tier(items: list) -> str:
    """Grade a filled component checklist by gates; each tier needs the one below.

    ``items`` are rows of fprime-auto-checklist's checklist.json reduced to
    ``{"id", "status", "stale"}``.

        * bronze:   a checklist is published
        * silver:   no NO in requirements, design, implementation (1-3),
                    in "builds into a deployment" (5.2) or in "CI passes" (5.5)
        * gold:     no NO in unit testing (4), and no row UNCHECKED
        * platinum: runs on hardware (5.3 YES, or N/A), no NO anywhere, and no row
                    awaiting review (REVIEW) or STALE

    N/A never counts against a tier.  An open row (UNCHECKED, REVIEW) is not a
    failure: it caps the tier instead (UNCHECKED at silver, REVIEW at gold).
    A status that is not one of the tool's words reads as UNCHECKED.
    """
    rows = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        status = item.get("status")
        if status not in ("YES", "NO", "N/A", "REVIEW", "UNCHECKED"):
            status = "UNCHECKED"
        rows[item["id"]] = (status, bool(item.get("stale")))
    if not rows:
        return "bronze"

    def refused(prefixes: tuple, ids: tuple = ()) -> bool:
        return any(
            status == "NO" and (item_id.startswith(prefixes) or item_id in ids)
            for item_id, (status, _stale) in rows.items()
        )

    statuses = [status for status, _stale in rows.values()]
    if refused(_SILVER_ROWS, _SILVER_ITEMS):
        return "bronze"
    if refused(_GOLD_ROWS) or "UNCHECKED" in statuses:
        return "silver"
    if (
        rows.get(_HARDWARE_ITEM, ("UNCHECKED", False))[0] not in ("YES", "N/A")
        or "NO" in statuses
        or "REVIEW" in statuses
        or any(stale for _status, stale in rows.values())
    ):
        return "gold"
    return "platinum"


def checks_summary_tier(summary: dict) -> str:
    """Tier of a module's published checks summary.

    A summary that carries the rows of a filled checklist is graded by
    :func:`checklist_tier`; one with check results only (no checklist tool
    run) keeps the pass ratio of :func:`checks_tier`.
    """
    checklist = summary.get("checklist")
    items = checklist.get("items") if isinstance(checklist, dict) else None
    if isinstance(items, list) and items:
        return checklist_tier(items)
    return checks_tier(int(summary.get("passed", 0) or 0), int(summary.get("failed", 0) or 0))
