"""Downward traceability for many publishers, as tested today and as agreed.

A prototype for a temporary workaround: the agreed changes to the traceability
test (dashboard-tests issue 5) are not in IATI-Stats yet, so this recomputes
the figure from the IATI Tables datasette for every publisher in a list.

An activity is traceable downwards when its IATI identifier is quoted as a
provider-activity-id by a different publisher. The score is the value of those
activities over the value of all the publisher's activities.

  today    all activities; commitments and disbursements
  agreed   current activities, leaving out those whose only implementing
           organisations are government or private sector; disbursements only

  proposed current activities, leaving out those whose implementing
           organisations are all government, private sector or the reporting
           organisation itself; disbursements and expenditure

The agreed rules are items 1, 2 and 8 of dashboard-tests issue 5. The proposed
rules are a variant under discussion, to bring in publishers that report money
passed on to others as expenditure. A publisher
with no disbursements on the activities in scope has no result. As on the
Dashboard, only reporting organisation types 10, 11, 15, 30, 40 and 60 are
assessed on downward traceability. The type is the one the publisher gives in
its own data, which is not always the type on its registry record.

Not covered here: upward traceability and the provider organisation reference
test (items 3, 4 and 6 of that issue).

"Current" follows the dashboard-tests step "the activity is current": status
2, or a planned or actual end date less than 12 months ago, or a commitment,
disbursement or expenditure dated in the last 12 months.

Run:  python traceability_all_publishers.py SNAPSHOT_DIR [--refresh]

SNAPSHOT_DIR holds one <publisher>.json.gz per publisher, as saved from the
Dashboard API with ?show_stats=1. It supplies the list of publishers and the
Dashboard's own figure, which is printed beside ours as a check.

Writes traceability_all_publishers.csv and prints how long each part took.
"""
import argparse, csv, datetime, gzip, json, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from pathlib import Path

BASE = "https://datasette-tables.iatistandard.org/iati.json"
CACHE = Path(__file__).parent / "cache" / "traceability_all"
OUT = Path(__file__).parent / "traceability_all_publishers.csv"
COMMIT, DISB, EXP = {"2", "C"}, {"3", "D"}, {"4", "E"}
# Reporting organisation types assessed on downward traceability.
ASSESSED_TYPES = {"10", "11", "15", "30", "40", "60"}
# Implementing organisations of these types do not publish to IATI, so no link
# back can be expected from them: government and private sector.
NOT_EXPECTED_TO_PUBLISH = {"10", "11", "15", "70", "71", "72", "73"}
# The datasette returns up to 1,200,000 rows for one query.
MAX_ROWS = 1_200_000


def query(sql):
    """Every row for a query, in one request."""
    url = BASE + "?" + urllib.parse.urlencode({"sql": f"{sql} limit {MAX_ROWS}", "_shape": "array"})
    for attempt in range(4):
        try:
            # The server refuses urllib's default client name.
            req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0"})
            rows = json.load(urllib.request.urlopen(req, timeout=300))
            break
        except Exception:
            if attempt == 3:
                raise
            time.sleep(10)
    if isinstance(rows, dict):
        raise RuntimeError(rows.get("error"))
    if len(rows) >= MAX_ROWS:
        raise RuntimeError("the query reached the row limit, so its result is incomplete")
    return rows


def cached(name, fn, refresh):
    f = CACHE / name
    if f.exists() and not refresh:
        return json.loads(f.read_text())
    data = fn()
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data))
    return data


def quoted(text):
    return "'" + text.replace("'", "''") + "'"


def current_activities(publisher, today):
    """Identifiers of the publisher's current activities, from the cached downloads.

    Current follows the dashboard-tests step "the activity is current".
    """
    cutoff = today.replace(year=today.year - 1).isoformat()
    acts = json.loads((CACHE / f"{publisher}_activities.json").read_text())
    trans = json.loads((CACHE / f"{publisher}_transactions.json").read_text())
    recent = {t["iatiidentifier"] for t in trans
              if t["type"] in COMMIT | DISB | EXP and (t["latest"] or "")[:10] > cutoff}
    return {a["iatiidentifier"] for a in acts
            if str(a["status"]) == "2" or (a["plannedend"] or "")[:10] > cutoff
            or (a["actualend"] or "")[:10] > cutoff or a["iatiidentifier"] in recent}


def data_downloaded(refresh):
    """When the IATI data the datasette holds was downloaded, as an ISO date-time in UTC."""
    row = cached("tables_metadata.json", lambda: query("select data_dump_updated_at from metadata"), refresh)[0]
    return row["data_dump_updated_at"].replace(" ", "T") + "Z"


def organisation_types(refresh):
    """Each publisher's reporting organisation type, as given on most of its activities."""
    counts = cached("organisation_types.json", lambda: query(
        "select prefix, reportingorg_type as type, count(*) as n from activity group by 1, 2"), refresh)
    most_used = {}
    for row in counts:
        if row["prefix"] not in most_used or row["n"] > most_used[row["prefix"]]["n"]:
            most_used[row["prefix"]] = row
    return {publisher: str(row["type"] or "") for publisher, row in most_used.items()}


def dashboard_figure(snapshot):
    """The Dashboard's downward traceability ratio."""
    raw = json.load(gzip.open(snapshot))
    for group, tests in ((raw.get("stats") or {}).get("comprehensiveness_new_non_gherkin") or {}).items():
        if group.endswith("_traceability"):
            return tests.get("Downward traceability")
    return None


def score(activities, value, quoted_by_others, types):
    """Share of the activities' value, in these transaction types, that is traceable."""
    total = traceable = 0.0
    for identifier in activities:
        amount = sum(value[identifier][t] for t in types)
        total += amount
        if identifier in quoted_by_others:
            traceable += amount
    return (traceable / total if total else None), total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot_dir", type=Path)
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    snapshots = sorted(args.snapshot_dir.glob("*.json.gz"))
    if not snapshots:
        sys.exit(f"No snapshots found in {args.snapshot_dir}")

    started = time.time()
    print(f"IATI data downloaded {data_downloaded(args.refresh)}")
    # Every identifier quoted as a provider activity, and by which publisher.
    references = cached("references.json", lambda: query(
        "select distinct providerorg_provideractivityid as id, prefix from trans "
        "where providerorg_provideractivityid is not null and providerorg_provideractivityid<>''"), args.refresh)
    quoted_by = defaultdict(set)
    for r in references:
        quoted_by[r["id"]].add(r["prefix"])
    print(f"{len(references):,} provider activity references fetched in {time.time() - started:.0f}s")

    org_types = organisation_types(args.refresh)
    today = datetime.date.today()
    cutoff = today.replace(year=today.year - 1).isoformat()
    rows = []
    for snapshot in snapshots:
        publisher = snapshot.name[:-len(".json.gz")]
        began = time.time()
        acts = cached(f"{publisher}_activities.json", lambda: query(
            "select iatiidentifier, activitystatus_code as status, plannedend, actualend "
            f"from activity where prefix={quoted(publisher)}"), args.refresh)
        trans = cached(f"{publisher}_transactions.json", lambda: query(
            "select iatiidentifier, transactiontype_code as type, sum(value_usd) as usd, "
            f"max(transactiondate_isodate) as latest from trans where prefix={quoted(publisher)} group by 1, 2"),
            args.refresh)

        implementers = cached(f"{publisher}_implementing_orgs.json", lambda: query(
            "select distinct iatiidentifier, type, ref, reportingorg_ref from participatingorg "
            f"where prefix={quoted(publisher)} and role in ('4', 'Implementing')"), args.refresh)
        implementers_of = defaultdict(list)
        for i in implementers:
            implementers_of[i["iatiidentifier"]].append(i)

        def not_expected_to_publish(i):
            return str(i["type"] or "") in NOT_EXPECTED_TO_PUBLISH

        def is_reporter(i):
            return bool(i["ref"]) and i["ref"] == i["reportingorg_ref"]

        def link_expected(identifier):
            """False when every implementing organisation is government or private sector."""
            named = implementers_of.get(identifier)
            return not named or not all(not_expected_to_publish(i) for i in named)

        def link_expected_proposed(identifier):
            """False when every implementing organisation is government, private sector or the reporter."""
            named = implementers_of.get(identifier)
            return not named or not all(not_expected_to_publish(i) or is_reporter(i) for i in named)

        value = defaultdict(lambda: defaultdict(float))
        recent = set()
        for t in trans:
            value[t["iatiidentifier"]][t["type"]] += t["usd"] or 0
            if t["type"] in COMMIT | DISB | EXP and (t["latest"] or "")[:10] > cutoff:
                recent.add(t["iatiidentifier"])

        def current(a):
            return (str(a["status"]) == "2" or (a["plannedend"] or "")[:10] > cutoff
                    or (a["actualend"] or "")[:10] > cutoff or a["iatiidentifier"] in recent)

        every = {a["iatiidentifier"] for a in acts}
        now = {a["iatiidentifier"] for a in acts if current(a)}
        in_scope = {i for i in now if link_expected(i)}
        in_scope_proposed = {i for i in now if link_expected_proposed(i)}
        quoted_by_others = {i for i in every if quoted_by.get(i, set()) - {publisher}}

        org_type = org_types.get(publisher, "")
        dashboard_today = dashboard_figure(snapshot)
        today_share = today_total = agreed_share = agreed_total = proposed_share = proposed_total = None
        if org_type in ASSESSED_TYPES:
            today_share, today_total = score(every, value, quoted_by_others, COMMIT | DISB)
            agreed_share, agreed_total = score(in_scope, value, quoted_by_others, DISB)
            proposed_share, proposed_total = score(in_scope_proposed, value, quoted_by_others, DISB | EXP)
        rows.append({
            "publisher": publisher,
            "organisation_type": org_type,
            "activities": len(every),
            "current_activities": len(now),
            "activities_in_scope": len(in_scope),
            "activities_quoted_by_others": len(quoted_by_others),
            "dashboard_today": dashboard_today,
            "ours_today": today_share,
            "ours_today_total_usd": today_total and round(today_total),
            "ours_agreed": agreed_share,
            "ours_agreed_total_usd": agreed_total and round(agreed_total),
            "activities_in_scope_proposed": len(in_scope_proposed),
            "activities_without_implementer": sum(1 for i in now if i not in implementers_of),
            "ours_proposed": proposed_share,
            "ours_proposed_total_usd": proposed_total and round(proposed_total),
            "seconds": round(time.time() - began, 1),
        })
        print(f"{publisher:28}{len(every):>8,} activities {rows[-1]['seconds']:>6}s", flush=True)

    with OUT.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n{len(rows)} publishers in {time.time() - started:.0f}s. Wrote {OUT.name}")


if __name__ == "__main__":
    main()
