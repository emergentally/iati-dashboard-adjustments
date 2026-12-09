#!/bin/sh
# Every step, in order. Writes the adjusted figures to adjusted/.
set -e
python fetch_dashboard_records.py snapshots
python traceability_all_publishers.py snapshots
python upward_traceability_all_publishers.py snapshots
python country_strategies_and_budgets_all_publishers.py snapshots
python organisation_identifiers_all_publishers.py snapshots
# Without the Validator's reports the Dashboard's own counts of files with
# errors stand, and everything else is still published.
rm -f availability_all_publishers.csv
python availability_all_publishers.py snapshots || echo "Files with Validator errors were not recalculated."
python adjusted_assessments.py snapshots
# The list of Validator rules, for the frontend to show beside the counts.
python validator_rules.py || echo "The list of Validator rules was not written."
