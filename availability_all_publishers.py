"""Files with Validator errors for many publishers, as counted today and as proposed.

A prototype for a temporary workaround. The Dashboard's Availability
dimension uses the share of a publisher's files in which the IATI Validator
finds an error. Two changes are proposed:

  A  count only the rules that stay errors under the proposed rule list
     (validator_rules_kept_as_errors.txt)
  B  count only findings on current activities

The Dashboard takes a ready-made summary from the Validator, which names no
rules and no activities, so neither change can be made from it. This fetches
each publisher's full validation reports instead, in which findings are
grouped by activity.

Under B a finding counts when it is on a current activity, or is not on any
activity of the file that IATI Tables knows: findings on organisation files
and on a file as a whole are of that kind. Every file still counts, so a file
with no finding on a current activity counts as a file without errors.
Critical findings count wherever they are.

The Validator has no report for a file it could not download, or has not
validated yet. Those files are counted in files_without_report and have no
part in the other counts.

Run:  VALIDATOR_API_KEY=... python availability_all_publishers.py SNAPSHOT_DIR [--refresh]

Run traceability_all_publishers.py first: this reuses the activities and
transactions it downloads. Writes availability_all_publishers.csv.

The key must be one for the Validator's "vs" API, which returns all of a
publisher's reports in one request. The API is rate limited: requests are made
one at a time with a pause between them. What is needed from the reports is
kept in cache/validator, and a later run fetches only the reports of files
validated again since. --refresh fetches every report again.
"""
import argparse, csv, datetime, gzip, http.client, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from collections import defaultdict
from pathlib import Path

from traceability_all_publishers import CACHE, cached, current_activities, query, quoted

HERE = Path(__file__).parent
OUT = HERE / "availability_all_publishers.csv"
REPORTS = CACHE.parent / "validator"
VALIDATOR = "https://api.iatistandard.org/vs/"
KEPT_RULES = HERE / "validator_rules_kept_as_errors.txt"
SECONDS_BETWEEN_REQUESTS = 1
# A publisher with more changed files than this has all its reports fetched in one request.
MOST_FILES_FETCHED_SINGLY = 20
# A request that got no answer, or an answer cut short before its end.
INCOMPLETE = (urllib.error.URLError, TimeoutError, http.client.HTTPException, json.JSONDecodeError)


def fetch(path, key):
    """One response from the Validator API."""
    req = urllib.request.Request(VALIDATOR + path,
                                 headers={"Ocp-Apim-Subscription-Key": key, "User-Agent": "curl/8.0"})
    for attempt in range(5):
        time.sleep(SECONDS_BETWEEN_REQUESTS)
        try:
            return json.load(urllib.request.urlopen(req, timeout=600))
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                raise
            last = error
            # Rate limited or a server error: wait as long as asked, or a minute.
            time.sleep(int(error.headers.get("Retry-After") or 60))
        except INCOMPLETE as error:
            last = error
            time.sleep(60)
    raise last


def findings(report):
    """The distinct findings in one report, each [activity identifier, rule, severity]."""
    distinct = {(activity.get("identifier"), finding.get("id"), finding.get("severity"))
                for activity in report.get("errors") or []
                for group in activity.get("errors") or []
                for finding in group.get("errors") or []}
    return sorted(distinct, key=str)


def fetch_singly(documents, key):
    """The report of each file, leaving out any the Validator cannot find."""
    reports = []
    for document in documents:
        try:
            reports.append(fetch("pub/validation/existing?name=" + urllib.parse.quote(document["name"]), key))
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
    return reports


def fetch_reports(org_id, changed, key):
    """The reports of a publisher's changed files."""
    if len(changed) <= MOST_FILES_FETCHED_SINGLY:
        return fetch_singly(changed, key)
    try:
        return fetch(f"pvt/publishers/{org_id}/reports", key)
    except (urllib.error.HTTPError, *INCOMPLETE):
        # The largest publishers' reports are too big to return together.
        return fetch_singly(changed, key)


def files(publisher, key, refresh):
    """What matters from a publisher's reports: for each file its name, type and findings.

    A file the Validator has no report for has findings of None. The full
    reports can run to hundreds of megabytes, so only this is kept, in
    cache/validator. Each file's entry records which validation it came from,
    and only files validated again since are fetched.
    """
    f = REPORTS / f"{publisher}.json"
    previous = {} if refresh or not f.exists() else {file["name"]: file for file in json.loads(f.read_text())}
    organisation = fetch(f"pvt/publishers/{publisher}?lookupKey=name", key)
    if not organisation:
        return []
    org_id = organisation[0]["org_id"]
    documents = fetch(f"pvt/publishers/{org_id}/documents", key)
    changed = [document for document in documents if document.get("validation") is not None
               and document["validation"] != previous.get(document["name"], {}).get("validation")]
    fetched = {item.get("registry_name"): item["report"]
               for item in (fetch_reports(org_id, changed, key) if changed else []) if item.get("report")}
    kept = []
    for document in documents:
        name = document["name"]
        if name in fetched:
            kept.append({"name": name, "validation": document["validation"],
                         "file_type": fetched[name].get("fileType"), "findings": findings(fetched[name])})
        elif name not in previous or document.get("validation") != previous[name]["validation"]:
            kept.append({"name": name, "validation": None, "file_type": None, "findings": None})
        else:
            kept.append(previous[name])
    REPORTS.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(kept))
    return kept


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot_dir", type=Path)
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    key = os.environ.get("VALIDATOR_API_KEY")
    if not key:
        sys.exit("Set VALIDATOR_API_KEY to a key for the IATI Validator's vs API")
    snapshots = sorted(args.snapshot_dir.glob("*.json.gz"))
    if not snapshots:
        sys.exit(f"No snapshots found in {args.snapshot_dir}")

    started = time.time()
    kept_rules = set(KEPT_RULES.read_text().split())
    today = datetime.date.today()
    rows = []
    for snapshot in snapshots:
        publisher = snapshot.name[:-len(".json.gz")]
        began = time.time()
        summary = (json.load(gzip.open(snapshot)).get("stats") or {}).get("validation_summary_precalc") or {}
        current = current_activities(publisher, today)
        in_file = cached(f"{publisher}_activities_by_dataset.json", lambda: query(
            f"select dataset, iatiidentifier from activity where prefix={quoted(publisher)}"), args.refresh)
        activities_of = defaultdict(set)
        for row in in_file:
            activities_of[row["dataset"]].add(row["iatiidentifier"])

        counts = defaultdict(int)
        for report in files(publisher, key, args.refresh):
            counts["files"] += 1
            if report["findings"] is None:
                counts["files_without_report"] += 1
                continue
            activities = activities_of.get(report["name"], set())

            def counted_under_b(identifier):
                return identifier in current or identifier not in activities

            errors = [(identifier, rule) for identifier, rule, severity in report["findings"] if severity == "error"]
            counts["with_critical"] += any(severity == "critical" for _, _, severity in report["findings"])
            counts["with_error_today"] += bool(errors)
            counts["with_error_a"] += any(rule in kept_rules for _, rule in errors)
            counts["with_error_b"] += any(counted_under_b(i) for i, _ in errors)
            counts["with_error_a_and_b"] += any(rule in kept_rules and counted_under_b(i) for i, rule in errors)

        rows.append({
            "publisher": publisher,
            "dashboard_files": summary.get("documents"),
            "dashboard_with_error": summary.get("documents_with_error"),
            "dashboard_critical": summary.get("critical"),
            **{name: counts[name] for name in (
                "files", "files_without_report", "with_error_today", "with_error_a",
                "with_error_b", "with_error_a_and_b", "with_critical")},
            "seconds": round(time.time() - began, 1),
        })
        print(f"{publisher:28}{counts['files']:>6} files {rows[-1]['seconds']:>7}s", flush=True)

    with OUT.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n{len(rows)} publishers in {time.time() - started:.0f}s. Wrote {OUT.name}")


if __name__ == "__main__":
    main()
