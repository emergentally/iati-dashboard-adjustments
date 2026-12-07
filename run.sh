#!/bin/sh
# Every step, in order. Writes the adjusted figures to adjusted/.
set -e
python fetch_dashboard_records.py snapshots
python traceability_all_publishers.py snapshots
python upward_traceability_all_publishers.py snapshots
python country_strategies_and_budgets_all_publishers.py snapshots
python organisation_identifiers_all_publishers.py snapshots
python adjusted_assessments.py snapshots
