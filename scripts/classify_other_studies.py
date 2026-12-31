#!/usr/bin/env python3
"""Classify chatbot-cited studies that fall outside the Cochrane included and
excluded sets.

The 20 review-specific match tables label every resolved citation with a
``ground_truth_status``. This analysis keeps the rows that are neither
``included`` nor ``cochrane_excluded`` ("other" studies in the paper),
deduplicates them by (review, canonical candidate), and assigns two
independent labels to each cluster:

- ``cochrane_status`` collapses the analyst statuses into how Cochrane saw the
  study: ``cochrane_awaiting`` and ``cochrane_ongoing`` come from the review's
  own study lists; ``outside`` covers every identifiable study in neither list
  (all ``outside_*`` and ``invalid_*`` statuses); ``unresolved`` covers
  citations that could not be resolved to a study.
- ``design_category`` maps the free-text ``design`` string through the reviewed
  decisions in ``data/curation/other_study_design_curation.csv`` onto the
  categories defined in ``data/curation/other_study_design_taxonomy.csv``.
- ``search_date_relation`` compares the cluster's publication year with the
  review's final search date from ``data/curation/review_search_dates.csv``.
  The publication year is the earliest year written in the cluster's
  ``reported_citation`` strings or its ``canonical_candidate`` label; where
  neither carries a year, the reviewed lookup in
  ``data/curation/other_study_publication_years.csv`` supplies it (or records
  that none could be found). Year-only precision means a study dated in the
  search year is ``same_year`` rather than before or after.

A design string without a curation decision, or a cluster without a year that
has no lookup row, causes a hard failure so that new match-table rows cannot
silently enter the counts unclassified.
"""

from __future__ import annotations

import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from shared.review_registry import (  # noqa: E402
    ANALYSIS_DATA_DIR,
    CURATION_DATA_DIR,
    review_sources,
)

TAXONOMY_PATH = CURATION_DATA_DIR / "other_study_design_taxonomy.csv"
CURATION_PATH = CURATION_DATA_DIR / "other_study_design_curation.csv"
SEARCH_DATES_PATH = CURATION_DATA_DIR / "review_search_dates.csv"
PUBLICATION_YEARS_PATH = CURATION_DATA_DIR / "other_study_publication_years.csv"
CLASSIFICATION_PATH = ANALYSIS_DATA_DIR / "other_study_classification.csv"
COUNTS_PATH = ANALYSIS_DATA_DIR / "other_study_category_counts.csv"
SEARCH_DATE_COUNTS_PATH = ANALYSIS_DATA_DIR / "other_study_search_date_counts.csv"

COCHRANE_SET_STATUSES = {"included", "cochrane_excluded"}
COCHRANE_STATUS_ORDER = ("cochrane_awaiting", "cochrane_ongoing", "outside", "unresolved")
RELATION_ORDER = ("before_search", "same_year", "after_search", "year_unknown")
YEAR_PATTERN = re.compile(r"(?<![\d.])(19[5-9]\d|20[0-4]\d)(?!\d)")


def collapse_status(ground_truth_status: str) -> str:
    """Collapse an analyst status into the Cochrane-facing status."""

    if ground_truth_status in ("cochrane_awaiting", "cochrane_ongoing"):
        return ground_truth_status
    if ground_truth_status in ("unresolved", "outside_unresolved"):
        return "unresolved"
    if ground_truth_status.startswith(("outside_", "invalid_")):
        return "outside"
    raise ValueError(f"Unexpected ground_truth_status: {ground_truth_status!r}")


def load_taxonomy() -> list[str]:
    """Load the ordered design categories."""

    with TAXONOMY_PATH.open(newline="", encoding="utf-8") as handle:
        categories = [row["design_category"].strip() for row in csv.DictReader(handle)]
    if len(categories) != len(set(categories)):
        raise ValueError(f"{TAXONOMY_PATH.name}: duplicate design category")
    return categories


def load_curation(allowed_categories: set[str]) -> dict[str, str]:
    """Load one design category per distinct design string."""

    decisions: dict[str, str] = {}
    with CURATION_PATH.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            design = row["design"]
            category = row["design_category"].strip()
            if design in decisions:
                raise ValueError(f"{CURATION_PATH.name}: duplicate design {design!r}")
            if category not in allowed_categories:
                raise ValueError(
                    f"{CURATION_PATH.name}: unknown category {category!r} for {design!r}"
                )
            decisions[design] = category
    return decisions


def load_search_years() -> dict[str, int]:
    """Load each review's final search year."""

    with SEARCH_DATES_PATH.open(newline="", encoding="utf-8") as handle:
        return {row["review"]: int(row["search_date"][:4]) for row in csv.DictReader(handle)}


def load_publication_year_lookup() -> dict[tuple[str, str], tuple[str, str]]:
    """Load the reviewed publication year (possibly blank) and its source per cluster."""

    lookup: dict[tuple[str, str], tuple[str, str]] = {}
    with PUBLICATION_YEARS_PATH.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = (row["review"], row["canonical_candidate"])
            if key in lookup:
                raise ValueError(f"{PUBLICATION_YEARS_PATH.name}: duplicate row for {key}")
            lookup[key] = (row["publication_year"].strip(), row["year_source"].strip())
    return lookup


def resolve_publication_year(
    review: str,
    candidate: str,
    matches: list[dict[str, str]],
    lookup: dict[tuple[str, str], tuple[str, str]],
) -> tuple[str, str]:
    """Return (year, source): earliest cited year, else the reviewed lookup."""

    years = set(YEAR_PATTERN.findall(candidate))
    for row in matches:
        years.update(YEAR_PATTERN.findall(row["reported_citation"]))
    if years:
        return min(years), "citation"
    if (review, candidate) not in lookup:
        raise ValueError(f"{review}/{candidate}: no cited year and no publication-year lookup row")
    return lookup[(review, candidate)]


def search_date_relation(year: str, search_year: int) -> str:
    """Place a year-only publication date relative to the review's search year."""

    if not year:
        return "year_unknown"
    if int(year) < search_year:
        return "before_search"
    if int(year) > search_year:
        return "after_search"
    return "same_year"


def build_classification_rows(
    design_categories: dict[str, str],
    search_years: dict[str, int],
    year_lookup: dict[tuple[str, str], tuple[str, str]],
) -> list[dict[str, object]]:
    """Group other-study rows into clusters and label each cluster."""

    clusters: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for source in review_sources():
        with source.matches_path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row["ground_truth_status"] in COCHRANE_SET_STATUSES:
                    continue
                clusters[(source.review_id, row["canonical_candidate"])].append(row)

    rows: list[dict[str, object]] = []
    for (review, candidate), matches in sorted(clusters.items()):
        statuses = {row["ground_truth_status"] for row in matches}
        designs = {row["design"] for row in matches}
        if len(statuses) != 1 or len(designs) != 1:
            raise ValueError(
                f"{review}/{candidate}: expected one status and one design, "
                f"found {sorted(statuses)} and {sorted(designs)}"
            )
        status = statuses.pop()
        design = designs.pop()
        if design not in design_categories:
            raise ValueError(f"{review}/{candidate}: design not curated: {design!r}")
        year, year_source = resolve_publication_year(review, candidate, matches, year_lookup)
        rows.append(
            {
                "review": review,
                "canonical_candidate": candidate,
                "ground_truth_status": status,
                "cochrane_status": collapse_status(status),
                "design": design,
                "design_category": design_categories[design],
                "publication_year": year,
                "year_source": year_source,
                "search_date_relation": search_date_relation(year, search_years[review]),
                "response_study_mentions": len(matches),
            }
        )
    return rows


def build_count_rows(
    classification_rows: list[dict[str, object]], category_order: list[str]
) -> list[dict[str, object]]:
    """Cross-tabulate Cochrane status by design category, with an all-status total."""

    cluster_counts: Counter[tuple[str, str]] = Counter()
    mention_counts: Counter[tuple[str, str]] = Counter()
    for row in classification_rows:
        for status in (str(row["cochrane_status"]), "all"):
            key = (status, str(row["design_category"]))
            cluster_counts[key] += 1
            mention_counts[key] += int(row["response_study_mentions"])

    rows: list[dict[str, object]] = []
    for status in (*COCHRANE_STATUS_ORDER, "all"):
        for category in category_order:
            key = (status, category)
            if key not in cluster_counts:
                continue
            rows.append(
                {
                    "cochrane_status": status,
                    "design_category": category,
                    "unique_studies": cluster_counts[key],
                    "response_study_mentions": mention_counts[key],
                }
            )
    return rows


def build_search_date_count_rows(
    classification_rows: list[dict[str, object]], category_order: list[str]
) -> list[dict[str, object]]:
    """Cross-tabulate Cochrane status by design category by search-date relation."""

    cluster_counts: Counter[tuple[str, str, str]] = Counter()
    mention_counts: Counter[tuple[str, str, str]] = Counter()
    for row in classification_rows:
        for status in (str(row["cochrane_status"]), "all"):
            key = (status, str(row["design_category"]), str(row["search_date_relation"]))
            cluster_counts[key] += 1
            mention_counts[key] += int(row["response_study_mentions"])

    rows: list[dict[str, object]] = []
    for status in (*COCHRANE_STATUS_ORDER, "all"):
        for category in category_order:
            for relation in RELATION_ORDER:
                key = (status, category, relation)
                if key not in cluster_counts:
                    continue
                rows.append(
                    {
                        "cochrane_status": status,
                        "design_category": category,
                        "search_date_relation": relation,
                        "unique_studies": cluster_counts[key],
                        "response_study_mentions": mention_counts[key],
                    }
                )
    return rows


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    """Write a non-empty table with stable column order."""

    if not rows:
        raise ValueError(f"Refusing to write empty artifact: {path}")
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    """Regenerate the other-study classification and count artifacts."""

    category_order = load_taxonomy()
    design_categories = load_curation(set(category_order))
    classification_rows = build_classification_rows(
        design_categories, load_search_years(), load_publication_year_lookup()
    )
    count_rows = build_count_rows(classification_rows, category_order)
    search_date_count_rows = build_search_date_count_rows(classification_rows, category_order)
    write_csv(CLASSIFICATION_PATH, classification_rows)
    write_csv(COUNTS_PATH, count_rows)
    write_csv(SEARCH_DATE_COUNTS_PATH, search_date_count_rows)

    total_mentions = sum(int(row["response_study_mentions"]) for row in classification_rows)
    print(
        f"Classified {len(classification_rows)} unique other studies "
        f"from {total_mentions} response-study mentions."
    )
    print(f"Wrote: {CLASSIFICATION_PATH.relative_to(REPO_ROOT)}")
    print(f"Wrote: {COUNTS_PATH.relative_to(REPO_ROOT)}")
    print(f"Wrote: {SEARCH_DATE_COUNTS_PATH.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
