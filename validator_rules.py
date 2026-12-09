"""Lists the Validator error rules the consultation reviewed, saying which still count.

The consultation proposes keeping some of the Validator's error rules as
errors (validator_rules_kept_as_errors.txt) and moving the rest to warnings or
removing them (validator_rules_no_longer_errors.txt). This writes both lists
with each rule's category and message, so that the Dashboard frontend can show
them. An error rule in neither file was not part of the proposal and is left
out.

The category and message are the Validator's own, from the CSV files of
IATI/validator-rule-tracker. Where the Validator words a rule differently for
different versions of the Standard, the wording for the latest version is used.

Run:  python validator_rules.py

Writes adjusted/validator_rules.json:

  {"rules": [{"id": "1.1.3", "category": "identifiers",
              "message": "The activity identifier must be ...", "counted": true}, ...]}
"""
import csv
import io
import json
import pathlib
import urllib.request

HERE = pathlib.Path(__file__).parent
KEPT_RULES = HERE / "validator_rules_kept_as_errors.txt"
NO_LONGER_ERRORS = HERE / "validator_rules_no_longer_errors.txt"
OUT = HERE / "adjusted" / "validator_rules.json"
RULE_TRACKER = "https://raw.githubusercontent.com/IATI/validator-rule-tracker/main/"
RULE_FILES = ("rulesets.csv", "codelists.csv", "application.csv")


def published_rules():
    """Every row of the Validator's rule files: one for each rule and version of the Standard."""
    rows = []
    for name in RULE_FILES:
        with urllib.request.urlopen(RULE_TRACKER + name, timeout=60) as response:
            rows.extend(csv.DictReader(io.StringIO(response.read().decode("utf-8"))))
    return rows


def number_order(rule_id):
    """Sorts 1.10.2 after 1.9.1."""
    return [int(part) for part in rule_id.split(".")]


def messages(rows):
    """{rule id: its row for the latest version of the Standard} for rules at error severity."""
    latest = {}
    for row in rows:
        if row["severity"] != "error":
            continue
        current = latest.get(row["id"])
        if current is None or row["version"] >= current["version"]:
            latest[row["id"]] = row
    return latest


def main():
    kept = set(KEPT_RULES.read_text().split())
    no_longer_errors = set(NO_LONGER_ERRORS.read_text().split())
    published = messages(published_rules())
    missing = (kept | no_longer_errors) - set(published)
    if missing:
        raise SystemExit(f"Rules the Validator does not list as errors: {sorted(missing)}")
    rules = [{"id": rule_id, "category": published[rule_id]["category"],
              "message": published[rule_id]["message"].strip(), "counted": rule_id in kept}
             for rule_id in sorted(kept | no_longer_errors, key=number_order)]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"rules": rules}, indent=1))
    print(f"{len(rules)} rules, {len(kept)} counted as errors and {len(no_longer_errors)} not. Wrote {OUT.name}")


if __name__ == "__main__":
    main()
