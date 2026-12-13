# IATI Dashboard adjustments

A temporary workaround for the IATI Data Quality Dashboard.

Several changes to the Dashboard's tests were agreed during the consultation
but are not yet applied by the Dashboard's own statistics. This repository
recalculates four indicators and the count of files with Validator errors
under the agreed or proposed rules, works out each
publisher's ratings again, and publishes one small file per publisher that the
Dashboard frontend can lay over the Dashboard API's figures.

It is meant to be deleted once the Dashboard applies these rules itself.

## What is recalculated

| Indicator | Rules | Script |
|---|---|---|
| 1.5 Country strategy or MoU, 1.8 Country budgets | [IATI-Stats issue 207](https://github.com/IATI/IATI-Stats/issues/207) | `country_strategies_and_budgets_all_publishers.py` |
| 4.7 Organisation identifiers | [dashboard-tests issue 6](https://github.com/IATI/dashboard-tests/issues/6) | `organisation_identifiers_all_publishers.py` |
| 4.9 Traceability | [dashboard-tests issue 5](https://github.com/IATI/dashboard-tests/issues/5) | `traceability_all_publishers.py`, `upward_traceability_all_publishers.py` |
| Files with Validator errors (Availability) | Count only the rules in `validator_rules_kept_as_errors.txt`, and only errors on current activities | `availability_all_publishers.py` |
| 4.8 Documents, for publishers that put different documents at different hierarchy levels | [IATI-Stats issue 205](https://github.com/IATI/IATI-Stats/issues/205), with the exclusions listed in `hierarchy_exclusions_by_test.csv` | `hierarchy_exclusions_by_test.py` |

Each script's opening comment sets out the rules it applies. Everything else
in a publisher's assessment is taken from the Dashboard API unchanged.
`adjusted_assessments.py` also publishes `assessments.json`: each publisher's
overall rating and its rating on each dimension, with the same
`data_downloaded` and `calculated` as the publisher files, for pages that list
many publishers.
`validator_rules.py` also publishes `validator_rules.json` for the frontend to
show: the error rules the consultation reviewed, those kept as errors and
those in `validator_rules_no_longer_errors.txt`, each marked as counted or not.
`reproduce_assessment.py` works out the ratings the way the Dashboard does;
run on its own, it checks that it gives the Dashboard's ratings from the
Dashboard's inputs.

## Where the data comes from

- The [Dashboard API](https://dev2-dashboard.iatistandard.org/api/) and its
  statistics files, for each publisher's current figures.
- The [IATI Tables datasette](https://datasette-tables.iatistandard.org/), for
  activities, transactions and organisation files.
- The [IATI Country Development Finance Data](https://countrydata.iatistandard.org/)
  cube, for spending by country.
- The [IATI Validator](https://validator.iatistandard.org/)'s reports, for the
  rule and activity behind each error.
- The Validator's [rule tracker](https://github.com/IATI/validator-rule-tracker),
  for the number and wording of each rule.

## Running it

It needs Python 3.11 or later and nothing else.

```
./run.sh
```

The Validator step needs a key for the Validator's API in the environment
variable `VALIDATOR_API_KEY`. Without one that step is skipped, and the
Dashboard's own count of files with errors stands.

This fetches the records of the publishers listed in `publishers.txt`, runs
each calculation and writes `adjusted/<publisher>.json`. A full run takes
about 90 minutes; downloads are kept in `cache/`, so a second run is quick.
Delete `cache/` to download everything again.

## The output

Each `adjusted/<publisher>.json` has:

- `comprehensiveness_new_non_gherkin`: the four indicators' tests, in the
  shape of the Dashboard API's statistics. A test that is not assessed is null.
- `not_assessed`: the reason for each null, as a short code.
- `assessment_new`: the ratings, in the shape of the Dashboard API's
  statistics.
- `data_downloaded`: when the IATI data behind the recalculated figures was
  downloaded.
- `download_errors_by_type`: the Dashboard API's counts of files by download
  result, unchanged, as they stood when the ratings were calculated. A page
  that shows the Availability rating from this file can show the download
  failures that rating was based on.
- `gherkin_tests_hierarchy_exclusions` and `hierarchy_exclusions_by_test`: for
  a publisher with exclusions listed test by test, the results of the
  indicators concerned and the levels each test is left out at.
- `validation_summary_precalc`: the recalculated counts of files and of files
  with errors, among the files the Validator has a report for. It is left out
  where the Dashboard's own counts stand: when the Validator step did not run,
  or when the Validator has no report for any of the publisher's files.

The "Publish adjusted figures" workflow runs `run.sh` four times a day and
publishes the `adjusted` folder with GitHub Pages. Every run reads the
Dashboard API afresh. It queries IATI Tables in full only on the first run
after IATI Tables has downloaded the IATI data again, which happens about once
a day, and reuses those results until then. It takes the key from the
repository secret `VALIDATOR_API_KEY`, and keeps what it needs from the
Validator's reports between runs so that only changed files are fetched again.
