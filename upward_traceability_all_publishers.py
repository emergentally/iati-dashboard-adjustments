"""Upward traceability and the provider organisation reference test, for many publishers.

A prototype for a temporary workaround, alongside
traceability_all_publishers.py (downward traceability). The agreed changes
(dashboard-tests issue 5, items 3, 4 and 6) are not in IATI-Stats yet, so this
recomputes the figures from the IATI Tables datasette.

Upward traceability is the share of activities whose incoming transactions
all give a provider-activity-id.

  today    as IATI-Stats counts it: activities that are current by its own
           older rule, with incoming funds, commitments or pledges, or
           reported by a "donor publisher"; a donor publisher's activity
           always passes
  agreed   activities that are current by the dashboard-tests rule and have
           incoming funds or incoming commitments, leaving out those funded
           only by the reporting organisation

Incoming pledges are not counted under the agreed rules, in either test: when
a pledge is made the funder may not yet have an activity to point to.

The provider organisation reference test is new. On the same activities as
agreed upward traceability, it is the share of incoming funds and incoming
commitments whose provider-org/@ref has a recognised prefix or DAC channel
code and is not the reporting organisation.

"Funded only by the reporting organisation" is read here as: every funder
named, as a funding participating organisation or as the provider on an
incoming transaction, carries the reporting organisation's own reference. A
funder named without a reference is taken to be someone else.

As on the Dashboard, only reporting organisation types 21 to 24, 30, 40, 70 to
73, 80 and 90 are assessed. The type is the one the publisher gives in its own
data.

Run:  python upward_traceability_all_publishers.py SNAPSHOT_DIR [--refresh]

Run traceability_all_publishers.py first: this reuses the activities and
transactions it downloads. Writes upward_traceability_all_publishers.csv.
"""
import argparse, csv, datetime, gzip, json, sys, time, urllib.request
from collections import defaultdict
from pathlib import Path

from traceability_all_publishers import CACHE, COMMIT, DISB, EXP, cached, organisation_types, query, quoted

OUT = Path(__file__).parent / "upward_traceability_all_publishers.csv"
CODELISTS = "https://cdn.iatistandard.org/prod-iati-website/reference_downloads/203/codelists/downloads/clv3/json/en/"
ASSESSED_TYPES = {"21", "22", "23", "24", "30", "40", "70", "71", "72", "73", "80", "90"}
INCOMING = {"1", "IF", "11", "13"}
INCOMING_FUNDS_AND_COMMITMENTS = {"1", "IF", "11"}
FUNDING, EXTENDING, IMPLEMENTING = {"1", "Funding"}, {"3", "Extending"}, {"4", "Implementing"}


def codelist(name, refresh):
    def fetch():
        req = urllib.request.Request(CODELISTS + name + ".json", headers={"User-Agent": "curl/8.0"})
        return [c["code"] for c in json.load(urllib.request.urlopen(req, timeout=120))["data"]]
    return cached(f"codelist_{name}.json", fetch, refresh)


def dashboard_figures(snapshot):
    """The Dashboard's upward traceability counts and ratio."""
    raw = json.load(gzip.open(snapshot))
    stats = raw.get("stats") or {}
    ratio = None
    for group, tests in (stats.get("comprehensiveness_new_non_gherkin") or {}).items():
        if group.endswith("_traceability"):
            ratio = tests.get("Upward traceability")
    return ((stats.get("comprehensiveness") or {}).get("transaction_traceability"),
            (stats.get("comprehensiveness_denominators") or {}).get("transaction_traceability"),
            ratio)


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

    def valid(ref):
        return ref.startswith(prefixes)

    org_types = organisation_types(args.refresh)
    started = time.time()
    today = datetime.date.today()
    today_iso = today.isoformat()
    cutoff = today.replace(year=today.year - 1).isoformat()
    rows = []
    for snapshot in snapshots:
        publisher = snapshot.name[:-len(".json.gz")]
        began = time.time()
        acts = json.loads((CACHE / f"{publisher}_activities.json").read_text())
        trans = json.loads((CACHE / f"{publisher}_transactions.json").read_text())
        incoming = cached(f"{publisher}_incoming.json", lambda: query(
            "select iatiidentifier, reportingorg_ref as reporter, transactiontype_code as type, "
            "providerorg_ref as ref, coalesce(providerorg_provideractivityid, '')<>'' as has_id, count(*) as n "
            f"from trans where prefix={quoted(publisher)} and transactiontype_code in ('1', 'IF', '11', '13') "
            "group by 1, 2, 3, 4, 5"), args.refresh)
        orgs = cached(f"{publisher}_participating_orgs.json", lambda: query(
            "select distinct iatiidentifier, role, ref, reportingorg_ref as reporter from participatingorg "
            f"where prefix={quoted(publisher)}"), args.refresh)

        reporter = {}
        incoming_of = defaultdict(list)
        funds_and_commitments_of = defaultdict(list)
        for t in incoming:
            incoming_of[t["iatiidentifier"]].append(t)
            if t["type"] in INCOMING_FUNDS_AND_COMMITMENTS:
                funds_and_commitments_of[t["iatiidentifier"]].append(t)
            reporter[t["iatiidentifier"]] = t["reporter"]
        refs_by_role = defaultdict(lambda: defaultdict(set))
        for o in orgs:
            reporter[o["iatiidentifier"]] = o["reporter"]
            for name, codes in (("funding", FUNDING), ("extending", EXTENDING), ("implementing", IMPLEMENTING)):
                if str(o["role"]) in codes:
                    refs_by_role[o["iatiidentifier"]][name].add(o["ref"])

        recent = {t["iatiidentifier"] for t in trans
                  if t["type"] in COMMIT | DISB | EXP and (t["latest"] or "")[:10] > cutoff}

        def current(a):
            """Current by the dashboard-tests step "the activity is current"."""
            return (str(a["status"]) == "2" or (a["plannedend"] or "")[:10] > cutoff
                    or (a["actualend"] or "")[:10] > cutoff or a["iatiidentifier"] in recent)

        def current_in_iati_stats(a):
            """Current by the older rule IATI-Stats uses for this test today."""
            planned, actual = (a["plannedend"] or "")[:10], (a["actualend"] or "")[:10]
            return ((not planned and str(a["status"]) in ("2", "4"))
                    or (actual and cutoff <= actual <= today_iso)
                    or (planned and planned >= today_iso))

        def donor_publisher(identifier):
            """The reporting organisation funds or extends the activity and does not implement it."""
            roles, me = refs_by_role[identifier], reporter.get(identifier)
            return bool(me) and me in roles["funding"] | roles["extending"] and me not in roles["implementing"]

        def funded_only_by_reporter(identifier):
            funders = set(refs_by_role[identifier]["funding"]) | {t["ref"] for t in funds_and_commitments_of[identifier]}
            return bool(funders) and funders == {reporter.get(identifier)}

        today_passed = today_assessed = 0
        agreed_passed = agreed_assessed = 0
        references = valid_references = 0
        for a in acts:
            identifier = a["iatiidentifier"]
            mine = incoming_of.get(identifier, [])
            if current_in_iati_stats(a) and (mine or donor_publisher(identifier)):
                today_assessed += 1
                today_passed += (bool(mine) and all(t["has_id"] for t in mine)) or donor_publisher(identifier)
            received = funds_and_commitments_of.get(identifier, [])
            if current(a) and received and not funded_only_by_reporter(identifier):
                agreed_assessed += 1
                agreed_passed += all(t["has_id"] for t in received)
                for t in received:
                    references += t["n"]
                    ref = t["ref"] or ""
                    if ref and ref != reporter.get(identifier) and valid(ref):
                        valid_references += t["n"]

        org_type = org_types.get(publisher, "")
        dashboard_passed, dashboard_assessed, dashboard_ratio = dashboard_figures(snapshot)
        assessed = org_type in ASSESSED_TYPES
        rows.append({
            "publisher": publisher,
            "organisation_type": org_type,
            "assessed_type": assessed,
            "dashboard_today_passed": dashboard_passed,
            "dashboard_today_assessed": dashboard_assessed,
            "dashboard_today": dashboard_ratio,
            "ours_today_passed": today_passed,
            "ours_today_assessed": today_assessed,
            "ours_agreed_passed": agreed_passed if assessed else None,
            "ours_agreed_assessed": agreed_assessed if assessed else None,
            "ours_agreed": agreed_passed / agreed_assessed if assessed and agreed_assessed else None,
            "provider_references": references if assessed else None,
            "provider_references_valid": valid_references if assessed else None,
            "provider_reference_valid": valid_references / references if assessed and references else None,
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
