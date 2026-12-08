"""Test results with hierarchy levels left out test by test, not only indicator by indicator.

A prototype for a temporary workaround. A publisher with more than one
hierarchy level can have an indicator left out at a level where it does not
publish that information. The Dashboard applies this to a whole indicator.
Some publishers put different tests of one indicator at different levels: the
European Commission publishes most documents on its level 1 activities but
tenders and contracts at level 2. IATI-Stats issue 205 proposes leaving levels
out for single tests.

hierarchy_exclusions_by_test.csv lists the exclusions, in the format proposed
there:

  reporting_org_short_name   the publisher
  feature_key                the indicator, such as 4.8_documents
  test_key                   tests of that indicator, separated by ";", such
                             as 4.8.3_tender;4.8.4_contract. Blank means every
                             test of the indicator.
  hierarchy_excluded         the levels left out, separated by ";"

A row that names tests replaces the indicator's own exclusion for those tests.
A row with no test replaces the exclusion the Dashboard applies to the
indicator.

The Dashboard API gives each test's results at each level, so no test is run
again here: the results of the levels that stay in are added up.

Run:  python hierarchy_exclusions_by_test.py SNAPSHOT_DIR

Run on its own, this checks that adding up the levels gives the Dashboard's
own figures under the Dashboard's own exclusions, then prints what the listed
exclusions change.
"""
import csv, gzip, json, re, sys, urllib.request
from collections import defaultdict
from pathlib import Path

from traceability_all_publishers import cached

HERE = Path(__file__).parent
EXCLUSIONS = HERE / "hierarchy_exclusions_by_test.csv"
TEST_DEFINITIONS = "https://raw.githubusercontent.com/IATI/dashboard-tests/main/test_definitions/"
DIRECTORY_BY_SECTION = {"1": "1_organisation", "2": "2_basic", "3": "3_financials", "4": "4_advanced"}
RESULTS = ("True", "False", "None")


def levels(text):
    return {level.strip() for level in (text or "").split(";") if level.strip()}


def test_names(indicator, refresh=False):
    """{test key: test name} for one indicator, from its definition in dashboard-tests."""
    def fetch():
        url = f"{TEST_DEFINITIONS}{DIRECTORY_BY_SECTION[indicator[0]]}/{indicator}.feature"
        feature = urllib.request.urlopen(url, timeout=60).read().decode()
        return dict(re.findall(r"@(\S+)\s*\n\s*Scenario(?: Outline)?:\s*(.+?)\s*\n", feature))
    return cached(f"test_names_{indicator}.json", fetch, refresh)


def listed_exclusions():
    """{publisher: {indicator: [(test names or None for every test, levels left out)]}}"""
    listed = defaultdict(lambda: defaultdict(list))
    with EXCLUSIONS.open() as f:
        for row in csv.DictReader(f):
            indicator = row["feature_key"]
            keys = levels(row["test_key"])
            names = {test_names(indicator)[key] for key in keys} if keys else None
            listed[row["reporting_org_short_name"]][indicator].append((names, levels(row["hierarchy_excluded"])))
    return listed


def excluded_by_test(stats, indicator, rows):
    """{test name: levels left out} for one indicator."""
    whole_indicator = levels((stats.get("hierarchy_exclusions") or {}).get(indicator))
    for names, left_out in rows:
        if names is None:
            whole_indicator = left_out
    excluded = {test: whole_indicator for test in stats["gherkin_tests_hierarchy_exclusions"][indicator]}
    for names, left_out in rows:
        for test in names or ():
            excluded[test] = left_out
    return excluded


def results(stats, indicator, excluded):
    """Each test's results, counted over the levels it is not left out at.

    An activity at a level that is left out counts under "None", as in the
    Dashboard's own figures.
    """
    by_level = {level: (found.get("gherkin_tests") or {}).get(indicator) or {}
                for level, found in stats["by_hierarchy"].items()}
    counted = {}
    for test, left_out in excluded.items():
        every = {level: tests.get(test) or dict.fromkeys(RESULTS, 0) for level, tests in by_level.items()}
        kept = [counts for level, counts in every.items() if level not in left_out]
        passed, failed = (sum(counts[result] for counts in kept) for result in ("True", "False"))
        activities = sum(counts[result] for counts in every.values() for result in RESULTS)
        counted[test] = {"None": activities - passed - failed, "True": passed, "False": failed}
    return counted


def adjusted(stats, listed):
    """For one publisher: ({indicator: results}, {indicator: {test: levels left out, as text}})."""
    tests, exclusions = {}, {}
    for indicator, rows in listed.items():
        excluded = excluded_by_test(stats, indicator, rows)
        tests[indicator] = results(stats, indicator, excluded)
        exclusions[indicator] = {test: ";".join(sorted(left_out)) for test, left_out in excluded.items()}
    return tests, exclusions


def share(counts):
    assessed = counts["True"] + counts["False"]
    return f"{100 * counts['True'] / assessed:.0f}%" if assessed else "no result"


def main():
    snapshots = sorted(Path(sys.argv[1]).glob("*.json.gz"))
    listed = listed_exclusions()
    checked = differing = 0
    for snapshot in snapshots:
        publisher = snapshot.name[:-len(".json.gz")]
        stats = json.load(gzip.open(snapshot))["stats"]
        if len(stats.get("by_hierarchy") or {}) < 2:
            continue
        for indicator, theirs in stats["gherkin_tests_hierarchy_exclusions"].items():
            # Organisation files have no hierarchy.
            if indicator == "current_data" or indicator.startswith("1."):
                continue
            ours = results(stats, indicator, excluded_by_test(stats, indicator, []))
            checked += 1
            if ours != theirs:
                differing += 1
                print(f"{publisher:24}{indicator}: Dashboard {theirs}, ours {ours}")
    print(f"{checked - differing} of {checked} indicators match the Dashboard under its own exclusions\n")

    for snapshot in snapshots:
        publisher = snapshot.name[:-len(".json.gz")]
        if publisher not in listed:
            continue
        stats = json.load(gzip.open(snapshot))["stats"]
        tests, exclusions = adjusted(stats, listed[publisher])
        for indicator, found in tests.items():
            for test, counts in found.items():
                before = stats["gherkin_tests_hierarchy_exclusions"][indicator][test]
                print(f"{publisher:24}{test:48}{share(before):>10} to {share(counts):<10}"
                      f"not assessed at level {exclusions[indicator][test] or 'none'}")


if __name__ == "__main__":
    main()
