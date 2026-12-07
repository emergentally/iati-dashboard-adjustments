"""Organisation identifiers (indicator 4.7) for many publishers, as tested today and as agreed.

A prototype for a temporary workaround: the agreed changes (dashboard-tests
issue 6) are not in IATI-Stats yet, so this recomputes the two tests from the
IATI Tables datasette.

An identifier is "valid" when it starts with a prefix from the
OrganisationRegistrationAgency codelist or a DAC channel code.

Implementing organisations
  today    valid references that are not the reporting organisation, over
           every implementing organisation on every activity
  agreed   on current activities: valid references, over the implementing
           organisations that are not the reporting organisation

Receiver organisations
  today    valid references that are not the reporting organisation, over
           every transaction that names a receiver
  agreed   on current activities with more than one implementing
           organisation other than the reporting organisation: disbursements
           with a valid receiver reference, over all disbursements except
           those whose receiver is the reporting organisation. A disbursement
           with no receiver counts against the publisher.

With one other implementing organisation or none, the receiver of a
disbursement can be worked out, so nothing is expected.

A publisher with nothing in the denominator has no result.

The datasette does not record whether a transaction has a receiver-org
element, so for "today" a transaction names a receiver when it gives a
receiver reference, type, name or activity identifier.

"Current" follows the dashboard-tests step "the activity is current".

Run:  python organisation_identifiers_all_publishers.py SNAPSHOT_DIR [--refresh]

Run traceability_all_publishers.py first: this reuses the activities and
transactions it downloads. Writes organisation_identifiers_all_publishers.csv.
"""
import argparse, csv, datetime, gzip, json, sys, time
from collections import defaultdict
from pathlib import Path

from traceability_all_publishers import CACHE, COMMIT, DISB, EXP, cached, query, quoted
from upward_traceability_all_publishers import codelist

OUT = Path(__file__).parent / "organisation_identifiers_all_publishers.csv"
INDICATOR = "4.7_organisation_identifiers"
IMPLEMENTING_TEST = "Implementing Org Transaction Valid Refs"
RECEIVER_TEST = "Receiver Org Transaction Valid Refs"


def dashboard_figures(snapshot):
    """The Dashboard's two ratios for this indicator."""
    stats = json.load(gzip.open(snapshot)).get("stats") or {}
    tests = (stats.get("comprehensiveness_new_non_gherkin") or {}).get(INDICATOR) or {}
    return tests.get(IMPLEMENTING_TEST), tests.get(RECEIVER_TEST)


def ratio(valid, total):
    return valid / total if total else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot_dir", type=Path)
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    snapshots = sorted(args.snapshot_dir.glob("*.json.gz"))
    if not snapshots:
        sys.exit(f"No snapshots found in {args.snapshot_dir}")

    prefixes = tuple(codelist("OrganisationRegistrationAgency", args.refresh)
                     + codelist("CRSChannelCode", args.refresh))

    def valid(ref, reporter):
        return bool(ref) and ref != reporter and ref.startswith(prefixes)

    started = time.time()
    today = datetime.date.today()
    cutoff = today.replace(year=today.year - 1).isoformat()
    rows = []
    for snapshot in snapshots:
        publisher = snapshot.name[:-len(".json.gz")]
        began = time.time()
        acts = json.loads((CACHE / f"{publisher}_activities.json").read_text())
        trans = json.loads((CACHE / f"{publisher}_transactions.json").read_text())
        implementers = cached(f"{publisher}_implementing_org_counts.json", lambda: query(
            "select iatiidentifier, ref, reportingorg_ref as reporter, count(*) as n from participatingorg "
            f"where prefix={quoted(publisher)} and role in ('4', 'Implementing') group by 1, 2, 3"), args.refresh)
        receivers = cached(f"{publisher}_receivers.json", lambda: query(
            "select iatiidentifier, reportingorg_ref as reporter, transactiontype_code as type, "
            "receiverorg_ref as ref, "
            "(coalesce(receiverorg_ref, '') || coalesce(receiverorg_type, '') || coalesce(receiverorg_narrative, '') "
            "|| coalesce(receiverorg_receiveractivityid, ''))<>'' as named, count(*) as n "
            f"from trans where prefix={quoted(publisher)} group by 1, 2, 3, 4, 5"), args.refresh)

        recent = {t["iatiidentifier"] for t in trans
                  if t["type"] in COMMIT | DISB | EXP and (t["latest"] or "")[:10] > cutoff}
        current = {a["iatiidentifier"] for a in acts
                   if str(a["status"]) == "2" or (a["plannedend"] or "")[:10] > cutoff
                   or (a["actualend"] or "")[:10] > cutoff or a["iatiidentifier"] in recent}

        other_implementers = defaultdict(int)
        today_implementers = today_implementers_valid = 0
        agreed_implementers = agreed_implementers_valid = 0
        for i in implementers:
            ref, reporter = i["ref"] or "", i["reporter"]
            if ref != reporter:
                other_implementers[i["iatiidentifier"]] += i["n"]
            today_implementers += i["n"]
            today_implementers_valid += i["n"] * valid(ref, reporter)
            if i["iatiidentifier"] in current and ref != reporter:
                agreed_implementers += i["n"]
                agreed_implementers_valid += i["n"] * valid(ref, reporter)

        today_receivers = today_receivers_valid = 0
        agreed_disbursements = agreed_disbursements_valid = disbursements_without_receiver = 0
        for t in receivers:
            ref, reporter = t["ref"] or "", t["reporter"]
            if t["named"]:
                today_receivers += t["n"]
                today_receivers_valid += t["n"] * valid(ref, reporter)
            if (t["type"] in DISB and t["iatiidentifier"] in current
                    and other_implementers[t["iatiidentifier"]] > 1 and ref != reporter):
                agreed_disbursements += t["n"]
                agreed_disbursements_valid += t["n"] * valid(ref, reporter)
                disbursements_without_receiver += t["n"] * (not t["named"])

        dashboard_implementing, dashboard_receiver = dashboard_figures(snapshot)
        rows.append({
            "publisher": publisher,
            "activities": len(acts),
            "current_activities": len(current),
            "current_activities_with_several_other_implementers":
                sum(1 for identifier in current if other_implementers[identifier] > 1),
            "dashboard_implementing": dashboard_implementing,
            "today_implementing": ratio(today_implementers_valid, today_implementers),
            "agreed_implementing": ratio(agreed_implementers_valid, agreed_implementers),
            "agreed_implementing_organisations": agreed_implementers,
            "dashboard_receiver": dashboard_receiver,
            "today_receiver": ratio(today_receivers_valid, today_receivers),
            "agreed_receiver": ratio(agreed_disbursements_valid, agreed_disbursements),
            "agreed_disbursements": agreed_disbursements,
            "agreed_disbursements_without_receiver": disbursements_without_receiver,
            "seconds": round(time.time() - began, 1),
        })
        print(f"{publisher:28}{len(acts):>8,} activities {rows[-1]['seconds']:>6}s", flush=True)

    with OUT.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n{len(rows)} publishers in {time.time() - started:.0f}s. Wrote {OUT.name}")


if __name__ == "__main__":
    main()
