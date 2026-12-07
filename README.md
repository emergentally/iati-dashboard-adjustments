# IATI Dashboard adjustments

A temporary workaround for the IATI Data Quality Dashboard.

Several changes to the Dashboard's tests were agreed during the consultation
but are not yet applied by the Dashboard's own statistics. This repository
recalculates four indicators under the agreed rules, works out each
publisher's ratings again, and publishes one small file per publisher that the
Dashboard frontend can lay over the Dashboard API's figures.

It is meant to be deleted once the Dashboard applies these rules itself.

## What is recalculated

| Indicator | Rules | Script |
|---|---|---|
| 1.5 Country strategy or MoU, 1.8 Country budgets | [IATI-Stats issue 207](https://github.com/IATI/IATI-Stats/issues/207) | `country_strategies_and_budgets_all_publishers.py` |
| 4.7 Organisation identifiers | [dashboard-tests issue 6](https://github.com/IATI/dashboard-tests/issues/6) | `organisation_identifiers_all_publishers.py` |
| 4.9 Traceability | [dashboard-tests issue 5](https://github.com/IATI/dashboard-tests/issues/5) | `traceability_all_publishers.py`, `upward_traceability_all_publishers.py` |

Each script's opening comment sets out the rules it applies. Everything else
in a publisher's assessment is taken from the Dashboard API unchanged.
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

## Running it

It needs Python 3.11 or later and nothing else.

```
./run.sh
```

This fetches the records of the publishers listed in `publishers.txt`, runs
each calculation and writes `adjusted/<publisher>.json`. A full run takes
about 45 minutes; downloads are kept in `cache/`, so a second run is quick.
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

The "Publish adjusted figures" workflow runs `run.sh` every day and publishes
the `adjusted` folder with GitHub Pages.
