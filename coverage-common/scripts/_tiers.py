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


def checks_tier(passed: int, failed: int, open_rows: int = 0) -> str:
    """Map checklist row counts to a tier.

    ``passed`` are the YES rows, ``failed`` the NO rows and ``open_rows`` the
    rows nobody has decided (REVIEW / UNCHECKED); N/A rows are not graded.
    Platinum needs a complete checklist: no NO row and no open row.
    Otherwise the share of YES rows among the graded rows maps through the
    default coverage-style cut-offs (>= 90% gold, >= 80% silver, else
    bronze).  No graded rows at all is bronze.
    """
    graded = passed + failed + open_rows
    if graded <= 0:
        return "bronze"
    if failed == 0 and open_rows == 0:
        return "platinum"
    ratio = 100.0 * passed / graded
    if ratio >= 90.0:
        return "gold"
    if ratio >= 80.0:
        return "silver"
    return "bronze"


def checks_counts(summary: dict) -> tuple:
    """(passed, failed, open, not_applicable) of a checks ``summary.json``.

    Checklist summaries (schema 2) count their REVIEW and UNCHECKED rows as
    open and grade them; the ``skipped`` checks of the older summaries were
    not graded.
    """

    def count(key: str) -> int:
        return int(summary.get(key, 0) or 0)

    if "checklist" in summary:
        return count("passed"), count("failed"), count("review") + count("unchecked"), count("not_applicable")
    return count("passed"), count("failed"), 0, count("skipped")


def checks_summary_tier(summary: dict) -> str:
    passed, failed, open_rows, _ = checks_counts(summary)
    return checks_tier(passed, failed, open_rows)


def checks_label(summary: dict) -> str:
    """Short count shown beside the Checks badge."""
    passed, failed, open_rows, other = checks_counts(summary)
    if "checklist" in summary:
        return f"{passed}/{passed + failed + open_rows} yes - {failed} no, {open_rows} open"
    return f"{passed}/{passed + failed + other} - {other} skipped"
