"""Recalculate the Dashboard's assessment from its own published inputs.

A prototype for a temporary workaround. Before any input is replaced with a
recomputed figure, this has to give exactly the ratings the Dashboard gives
from the same inputs. It follows IATI-Stats, stats/analytics.py on the
`assessment` branch (assessment_new and the functions it calls).

Run:  python reproduce_assessment.py SNAPSHOT_DIR

SNAPSHOT_DIR holds one <publisher>.json.gz per publisher, as saved from the
Dashboard API with ?show_stats=1. Prints every difference between the
Dashboard's assessment and this one, and a count of publishers that match.

`assess(stats, non_gherkin=..., validation_summary=..., gherkin=...)` is the
entry point for swapping inputs: pass replacement ratios for the four
indicators that are not Gherkin tests, replacement counts of files with
Validator errors, or replacement results for Gherkin tests.

The comprehensiveness and availability thresholds are read from the API
(assessment_new_thresholds). The coverage and timeliness thresholds are not
published there, so they are copied from IATI-Stats below.
"""
import gzip, json, sys
from pathlib import Path
from statistics import mean

CATEGORIES = ["needs_improvement", "good", "very_good", "excellent"]
# The first part of an indicator id gives its component, as in the
# dashboard-tests test_definitions directories.
COMPONENT_BY_SECTION = {"1": "organisation", "2": "basic", "3": "financials", "4": "advanced"}
COVERAGE_THRESHOLDS = {"coverage": [0.4, 0.6, 0.8], "disaggregation": [2.0, 3.0, 3.0]}
FREQUENCIES = ["Less than Annual", "Annual", "Six-Monthly", "Quarterly", "Monthly"]
TIMELAGS = ["More than one year", "One year", "Six months", "A quarter", "One month"]
# Publishers of USD 50 million a year or more need more for "good".
TIMELINESS_THRESHOLDS_LARGE = [2, 3, 4]
TIMELINESS_THRESHOLDS_SMALL = [1, 3, 4]
LARGE_PUBLISHER_USD = 50_000_000


def band(thresholds, score):
    """How many of the thresholds, in order, the score reaches."""
    number = 0
    for threshold in thresholds:
        # A missing, false or zero score reaches no threshold, even one of zero.
        if not score or score < threshold:
            break
        number += 1
    return {"category_number": number, "category": CATEGORIES[number], "value": score}


def rated(number, components):
    return {"components": components, "category_number": number, "category": CATEGORIES[number]}


def weakest(thresholds_by_component, scores):
    """A dimension that takes the category of its weakest component."""
    components = {name: band(thresholds, scores.get(name)) for name, thresholds in thresholds_by_component.items()}
    return rated(min(c["category_number"] for c in components.values()), components)


def test_ratios(stats, non_gherkin, gherkin):
    ratios = {}
    for indicator, tests in {**(stats.get("gherkin_tests_hierarchy_exclusions") or {}), **gherkin}.items():
        if indicator == "current_data":
            continue
        ratios[indicator] = {}
        for name, counts in tests.items():
            assessed = counts["True"] + counts["False"]
            ratios[indicator][name] = counts["True"] / assessed if assessed else None
    ratios.update(non_gherkin)
    return ratios


def comprehensiveness_scores(stats, non_gherkin, gherkin):
    """Each component's score: the mean of its indicators, each the mean of its tests."""
    by_section = {}
    for indicator, tests in test_ratios(stats, non_gherkin, gherkin).items():
        measured = [ratio for ratio in tests.values() if ratio is not None]
        if measured:
            by_section.setdefault(indicator.split(".")[0], []).append(mean(measured))
    # A component with nothing measured scores zero.
    return {component: mean(by_section[section]) if section in by_section else 0
            for section, component in COMPONENT_BY_SECTION.items()}


def coverage(stats):
    external = stats.get("coverage_dict_from_external_repo") or {}
    scores = {
        "coverage": (external.get("coverage") or {}).get("coverage"),
        "disaggregation": (external.get("disaggregation") or {}).get("quarters_per_year"),
    }
    if scores["coverage"] is None or scores["disaggregation"] is None:
        return None
    return weakest(COVERAGE_THRESHOLDS, scores)


def timeliness(stats):
    spend = (stats.get("coverage_dict_from_external_repo") or {}).get("coverage") or {}
    large = (spend.get("reference_value_usd") or spend.get("iati_spending_usd") or 0) >= LARGE_PUBLISHER_USD
    thresholds = TIMELINESS_THRESHOLDS_LARGE if large else TIMELINESS_THRESHOLDS_SMALL
    frequency = FREQUENCIES.index((stats.get("frequency") or {}).get("frequency") or "Less than Annual")
    timelag = TIMELAGS.index(stats.get("timelag") or "More than one year")
    components = {"frequency": band(thresholds, frequency), "timelag": band(thresholds, timelag)}
    numbers = [c["category_number"] for c in components.values()]
    # Either measure is enough for good and very good; excellent needs both.
    if min(numbers) >= 3:
        number = 3
    elif max(numbers) >= 2:
        number = 2
    elif max(numbers) >= 1:
        number = 1
    else:
        number = 0
    return rated(number, components)


def availability(stats, thresholds, summary):
    if "documents_with_error" in summary and "documents" in summary:
        no_error = 1 - summary["documents_with_error"] / summary["documents"]
    else:
        no_error = 1
    scores = {
        "downloadable": not (set(stats.get("download_errors_by_type") or {}) - {"null"}),
        "no_critical": not summary.get("critical"),
        "no_error": no_error,
    }
    return weakest(thresholds, scores)


def overall(dimensions):
    numbers = [d["category_number"] for d in dimensions.values() if d is not None]
    if all(n == 3 for n in numbers):
        number = 3
    elif sum(n >= 2 for n in numbers) >= 3:
        number = 2
    elif sum(n >= 1 for n in numbers) >= 3:
        number = 1
    else:
        number = 0
    return {"category_number": number, "category": CATEGORIES[number]}


def assess(stats, non_gherkin=None, validation_summary=None, gherkin=None):
    """The assessment for one publisher's stats.

    `non_gherkin` replaces stats["comprehensiveness_new_non_gherkin"]: the
    ratios for country strategies, country budgets, traceability and
    organisation identifiers. `validation_summary` replaces
    stats["validation_summary_precalc"]: the Validator's counts of files.
    `gherkin` replaces the results of the indicators it names in
    stats["gherkin_tests_hierarchy_exclusions"].
    """
    thresholds = stats["assessment_new_thresholds"]
    if non_gherkin is None:
        non_gherkin = stats.get("comprehensiveness_new_non_gherkin") or {}
    if validation_summary is None:
        validation_summary = stats.get("validation_summary_precalc") or {}
    dimensions = {
        "comprehensiveness": weakest(thresholds["comprehensiveness"], comprehensiveness_scores(stats, non_gherkin, gherkin or {})),
        "coverage": coverage(stats),
        "timeliness": timeliness(stats),
        "availability": availability(stats, thresholds["availability"], validation_summary),
    }
    return {"dimensions": dimensions, "overall": overall(dimensions)}


def differences(theirs, ours, path=""):
    """Every place two assessments differ, as (path, theirs, ours)."""
    if isinstance(theirs, dict) and isinstance(ours, dict):
        found = []
        for key in sorted(set(theirs) | set(ours)):
            found += differences(theirs.get(key), ours.get(key), f"{path}.{key}" if path else key)
        return found
    if isinstance(theirs, float) and isinstance(ours, (int, float)) and abs(theirs - ours) < 1e-9:
        return []
    return [] if theirs == ours else [(path, theirs, ours)]


def main():
    snapshots = sorted(Path(sys.argv[1]).glob("*.json.gz"))
    matched = 0
    for snapshot in snapshots:
        stats = json.load(gzip.open(snapshot))["stats"]
        found = differences(stats["assessment_new"], assess(stats))
        matched += not found
        for path, theirs, ours in found:
            print(f"{snapshot.name[:-8]:28}{path}: Dashboard {theirs!r}, ours {ours!r}")
    print(f"\n{matched} of {len(snapshots)} publishers match exactly")


if __name__ == "__main__":
    main()
