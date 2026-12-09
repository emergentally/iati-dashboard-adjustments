"""Lists the Validator's error rules, saying which are counted as errors here.

The Validator publishes every rule it applies, with its number, category,
severity and message, in the CSV files of IATI/validator-rule-tracker. This
takes the rules at error severity from those files and marks each as counted
or not, according to validator_rules_kept_as_errors.txt, so that the Dashboard
frontend can show both lists.

A rule is listed once. Where the Validator words a rule differently for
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


def error_rules(rows, kept):
    """One entry for each rule at error severity, in the order of the rule numbers."""
    latest = {}
    for row in rows:
        if row["severity"] != "error":
            continue
        current = latest.get(row["id"])
        if current is None or row["version"] >= current["version"]:
            latest[row["id"]] = row
    return [{"id": rule_id, "category": latest[rule_id]["category"], "message": latest[rule_id]["message"].strip(),
             "counted": rule_id in kept}
            for rule_id in sorted(latest, key=number_order)]


def main():
    kept = set(KEPT_RULES.read_text().split())
    rules = error_rules(published_rules(), kept)
    missing = kept - {rule["id"] for rule in rules}
    if missing:
        raise SystemExit(f"Rules kept as errors that the Validator does not list as errors: {sorted(missing)}")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"rules": rules}, indent=1))
    counted = sum(rule["counted"] for rule in rules)
    print(f"{len(rules)} error rules, {counted} counted and {len(rules) - counted} not. Wrote {OUT.name}")


if __name__ == "__main__":
    main()
