"""Adjusted test figures and ratings for each publisher, as files the Dashboard frontend can read.

A prototype for a temporary workaround. Several agreed changes to the tests
are not in IATI-Stats yet. This takes the Dashboard's own inputs, replaces
four indicators with figures recalculated elsewhere in this folder, and works
out the ratings again:

  1.5 country strategies    country_strategies_and_budgets_all_publishers.py
  1.8 country budgets       country_strategies_and_budgets_all_publishers.py
  4.7 organisation          organisation_identifiers_all_publishers.py
      identifiers
  4.9 traceability          traceability_all_publishers.py (the proposed rules)
                            and upward_traceability_all_publishers.py

Everything else is left as the Dashboard has it.

For each publisher it writes adjusted/<publisher>.json with four keys:

  comprehensiveness_new_non_gherkin   the four indicators, in the shape of the
                                      Dashboard's stats; a test that is not
                                      assessed is null
  not_assessed                        {indicator: {test: reason}} for each null
  assessment_new                      the ratings, in the shape of the
                                      Dashboard's stats
  data_downloaded                     when the IATI data behind the
                                      recalculated figures was downloaded

and adjusted_assessments.csv, which sets the Dashboard's ratings beside the
adjusted ones.

Run:  python adjusted_assessments.py SNAPSHOT_DIR

Run the four scripts above first.
"""
import csv, gzip, json, sys
from pathlib import Path

from reproduce_assessment import assess
from country_strategies_and_budgets_all_publishers import BUDGET_TESTS, BUDGETS, NGO_TYPES, STRATEGY, STRATEGY_TEST
from organisation_identifiers_all_publishers import IMPLEMENTING_TEST, RECEIVER_TEST
from organisation_identifiers_all_publishers import INDICATOR as ORGANISATION_IDENTIFIERS
from traceability_all_publishers import ASSESSED_TYPES as DOWNWARD_TYPES
from traceability_all_publishers import data_downloaded

HERE = Path(__file__).parent
OUT_DIR = HERE / "adjusted"
OUT = HERE / "adjusted_assessments.csv"
TRACEABILITY = "4.9_traceability"
DOWNWARD_TEST, UPWARD_TEST = "Downward traceability", "Upward traceability"
PROVIDER_REFERENCE_TEST = "Provider organisation reference"


def results(filename):
    with (HERE / filename).open() as f:
        return {row["publisher"]: row for row in csv.DictReader(f)}


def number(text):
    return float(text) if text else None


def country_tests(row):
    """The country strategy and budget tests, and why any of them is not assessed."""
    if row["organisation_type"] in NGO_TYPES:
        reason = "ngo"
    elif not int(row["countries"]):
        reason = "no_country_above_threshold"
    else:
        reason = None
    strategies = {STRATEGY_TEST: number(row[f"new {STRATEGY_TEST}"])}
    budgets = {test: number(row[f"new {test}"]) for test in BUDGET_TESTS.values()}
    reasons = {
        STRATEGY: {test: reason for test, value in strategies.items() if value is None},
        BUDGETS: {test: reason or "two_year_budget_cycle" for test, value in budgets.items() if value is None},
    }
    return {STRATEGY: strategies, BUDGETS: budgets}, reasons


def organisation_identifier_tests(row):
    tests = {IMPLEMENTING_TEST: number(row["agreed_implementing"]), RECEIVER_TEST: number(row["agreed_receiver"])}
    reasons = {}
    if tests[IMPLEMENTING_TEST] is None:
        reasons[IMPLEMENTING_TEST] = "no_other_implementing_organisations"
    if tests[RECEIVER_TEST] is None:
        reasons[RECEIVER_TEST] = ("no_disbursements_in_scope"
                                  if int(row["current_activities_with_several_other_implementers"])
                                  else "no_activity_with_several_other_implementers")
    return {ORGANISATION_IDENTIFIERS: tests}, {ORGANISATION_IDENTIFIERS: reasons}


def traceability_tests(downward, upward):
    tests = {
        DOWNWARD_TEST: number(downward["ours_proposed"]),
        UPWARD_TEST: number(upward["ours_agreed"]),
        PROVIDER_REFERENCE_TEST: number(upward["provider_reference_valid"]),
    }
    reasons = {}
    if tests[DOWNWARD_TEST] is None:
        if downward["organisation_type"] not in DOWNWARD_TYPES:
            reasons[DOWNWARD_TEST] = "organisation_type"
        elif not int(downward["activities_in_scope_proposed"]):
            reasons[DOWNWARD_TEST] = "no_activity_implemented_by_others"
        else:
            reasons[DOWNWARD_TEST] = "no_disbursements_or_expenditure"
    for test in (UPWARD_TEST, PROVIDER_REFERENCE_TEST):
        if tests[test] is None:
            reasons[test] = ("no_incoming_funds_from_others" if upward["assessed_type"] == "True"
                             else "organisation_type")
    return {TRACEABILITY: tests}, {TRACEABILITY: reasons}


def categories(assessment):
    """The category of each dimension, each comprehensiveness component, and overall."""
    found = {"overall": assessment["overall"]["category"]}
    for name, dimension in assessment["dimensions"].items():
        found[name] = dimension["category"] if dimension else None
    for name, component in assessment["dimensions"]["comprehensiveness"]["components"].items():
        found[name] = component["category"]
    return found


def main():
    snapshots = sorted(Path(sys.argv[1]).glob("*.json.gz"))
    countries = results("country_strategies_and_budgets_all_publishers.csv")
    identifiers = results("organisation_identifiers_all_publishers.csv")
    downward = results("traceability_all_publishers.csv")
    upward = results("upward_traceability_all_publishers.csv")

    downloaded = data_downloaded(refresh=False)
    OUT_DIR.mkdir(exist_ok=True)
    rows = []
    for snapshot in snapshots:
        publisher = snapshot.name[:-len(".json.gz")]
        stats = json.load(gzip.open(snapshot))["stats"]
        non_gherkin, not_assessed = {}, {}
        for tests, reasons in (country_tests(countries[publisher]),
                               organisation_identifier_tests(identifiers[publisher]),
                               traceability_tests(downward[publisher], upward[publisher])):
            non_gherkin.update(tests)
            not_assessed.update({indicator: found for indicator, found in reasons.items() if found})
        adjusted = assess(stats, non_gherkin)
        (OUT_DIR / f"{publisher}.json").write_text(json.dumps({
            "comprehensiveness_new_non_gherkin": non_gherkin,
            "not_assessed": not_assessed,
            "assessment_new": adjusted,
            "data_downloaded": downloaded,
        }, indent=1))

        before, after = categories(assess(stats)), categories(adjusted)
        row = {"publisher": publisher}
        for name in before:
            row[f"{name}_dashboard"], row[f"{name}_adjusted"] = before[name], after[name]
        rows.append(row)
        changed = [name for name in before if before[name] != after[name]]
        if changed:
            print(f"{publisher:28}" + ", ".join(f"{name}: {before[name]} to {after[name]}" for name in changed))

    with OUT.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n{len(rows)} publishers. Wrote {OUT_DIR.name}/ and {OUT.name}")


if __name__ == "__main__":
    main()
