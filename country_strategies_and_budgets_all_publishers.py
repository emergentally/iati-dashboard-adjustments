"""Country strategies and country budgets for many publishers, on a shorter list of countries.

A prototype for a temporary workaround. The Dashboard tests whether a
publisher's organisation file has a country strategy or memorandum of
understanding (indicator 1.5) and forward budgets (indicator 1.8) for each of
its countries. Today "its countries" means every recipient country on an
activity with commitments and disbursements above 100,000, which is a long
list for most publishers.

Here the list is instead the countries where the publisher spent at least
USD 5 million a year, averaged over 2023 and 2024: disbursements plus
expenditure, from the IATI Country Development Finance Data (CDFD) cube. A
year with no spending counts as zero. Humanitarian spending is left out, and
so is spending reported against a region. The same list is used for both
indicators.

Which countries have a strategy or a country budget is taken unchanged from
the Dashboard's own stats files for each publisher. A publisher with no
country on the list has no result.

Three more rules from IATI-Stats issue 207 are applied:

  - a regional budget counts for every country in the region, and in the
    regions inside it. "Developing countries, unspecified" (998) covers none.
  - NGOs (reporting organisation types 21 to 24) are not assessed.
  - five UN specialized agencies, whose governing bodies approve budgets for
    two years, are not assessed on budgets three years forward.

Run:  python country_strategies_and_budgets_all_publishers.py SNAPSHOT_DIR [--refresh]

SNAPSHOT_DIR holds one <publisher>.json.gz per publisher, as saved from the
Dashboard API with ?show_stats=1. Writes
country_strategies_and_budgets_all_publishers.csv.
"""
import argparse, csv, datetime, gzip, json, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from pathlib import Path

from traceability_all_publishers import cached, organisation_types, query, quoted

OUT = Path(__file__).parent / "country_strategies_and_budgets_all_publishers.csv"
CDFD = "https://data.countrydata.iatistandard.org/api/babbage/cubes/iatiline/aggregate/"
STATS = "https://dev2-dashboard.iatistandard.org/stats/current/aggregated-publisher/"
YEARS = (2023, 2024)
MINIMUM_USD_A_YEAR = 5_000_000
PAGE_SIZE = 10_000
STRATEGY, BUDGETS = "1.5_country_strategy_or_mou", "1.8_country_budgets"
STRATEGY_TEST = "Country Strategy or MOU"
BUDGET_TESTS = {year: f"Country budget available {year} year{'s' if year > 1 else ''} forward" for year in (1, 2, 3)}
NGO_TYPES = {"21", "22", "23", "24"}
# WHO, FAO, ILO, UNESCO and UNIDO.
TWO_YEAR_BUDGET_AGENCIES = {"XM-DAC-928", "XM-DAC-41301", "XM-DAC-41302", "XM-DAC-41304", "XM-DAC-41123"}

# OECD DAC regions: the countries in each smallest region, and the regions inside each wider one.
COUNTRIES_IN_REGION = {
    "89": "AL BA BY MD ME MK RS TR UA XK",
    "189": "DZ EG LY MA TN",
    "1027": "BI DJ ER ET KE KM MG MU MW MZ RW SC SD SO SS TZ UG ZM ZW",
    "1028": "AO CD CF CG CM GA GQ ST TD",
    "1029": "BW LS SZ ZA",
    "1030": "BF BJ CI CV GH GM GN GW LR ML MR NE NG SH SL SN TG",
    "1031": "AG CU DM DO GD HT JM LC MS VC",
    "1032": "BZ CR GT HN MX NI PA SV",
    "489": "AR BO BR CL CO EC GY PE PY SR UY VE",
    "589": "IQ IR JO LB PS SY YE",
    "619": "AM AZ GE KG KZ TJ TM UZ",
    "679": "AF BD BT IN LK MM MV NP PK",
    "789": "CN ID KH KP LA MN MY PH TH TL VN",
    "1033": "FJ PG SB VU",
    "1034": "FM KI MH NR PW",
    "1035": "CK NU TK TO TV WF WS",
}
REGIONS_IN_REGION = {
    "298": ["189", "289"],
    "289": ["1027", "1028", "1029", "1030"],
    "498": ["389", "489"],
    "389": ["1031", "1032"],
    "798": ["589", "689", "789"],
    "689": ["619", "679"],
    "889": ["1033", "1034", "1035"],
}


def countries_in(region):
    """Every country a budget for this DAC region covers."""
    countries = set(COUNTRIES_IN_REGION.get(region, "").split())
    for inner in REGIONS_IN_REGION.get(region, []):
        countries |= countries_in(inner)
    return countries


def fetch_json(url):
    # The servers refuse urllib's default client name.
    req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0"})
    return json.load(urllib.request.urlopen(req, timeout=600))


def spending_by_organisation_and_country(year):
    """Rows of reporting organisation reference, country code and USD spent in the year."""
    rows, page = [], 1
    while True:
        cells = fetch_json(CDFD + "?" + urllib.parse.urlencode({
            "drilldown": "reporting_organisation.code|recipient_country_or_region.code",
            "cut": f'year:"{year}"|transaction_type.code:"3";"4"|humanitarian.code:false',
            "aggregates": "value_usd.sum", "pagesize": PAGE_SIZE, "page": page}))["cells"]
        rows += [{"organisation": c["reporting_organisation.code"], "country": c["recipient_country_or_region.code"],
                  "usd": c["value_usd.sum"] or 0} for c in cells]
        if len(cells) < PAGE_SIZE:
            return rows
        page += 1


def dashboard_stats(publisher, name):
    try:
        return fetch_json(f"{STATS}{publisher}/{name}.json")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {}
        raise


def countries_with_regional_budget(budgets, today):
    """{years forward: countries} covered by regional budgets ending in that year."""
    covered = defaultdict(set)
    for budget in budgets:
        # Vocabulary 1, the default, is the OECD DAC region list.
        if str(budget["vocabulary"] or "1") != "1" or not budget["period_end"]:
            continue
        period_end = datetime.date.fromisoformat(budget["period_end"][:10])
        for year in BUDGET_TESTS:
            window_start = today + datetime.timedelta(days=365 * (year - 1))
            if window_start <= period_end <= window_start + datetime.timedelta(days=365):
                covered[year] |= countries_in(str(budget["region"]))
    return covered


def share(countries, having):
    """Share of the countries that are in `having`."""
    return sum(country in having for country in countries) / len(countries) if countries else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot_dir", type=Path)
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    snapshots = sorted(args.snapshot_dir.glob("*.json.gz"))
    if not snapshots:
        sys.exit(f"No snapshots found in {args.snapshot_dir}")

    started = time.time()
    # Average USD a year by reporting organisation reference and country.
    spent = defaultdict(lambda: defaultdict(float))
    for year in YEARS:
        spending = cached(f"cdfd_non_humanitarian_spending_{year}.json",
                          lambda: spending_by_organisation_and_country(year), args.refresh)
        for row in spending:
            # Region codes are numbers; country codes are two letters.
            if len(row["country"]) == 2 and row["country"].isalpha():
                spent[row["organisation"]][row["country"]] += row["usd"] / len(YEARS)

    # A publisher can report under more than one organisation reference.
    references = cached("reporting_org_references.json", lambda: query(
        "select distinct prefix, reportingorg_ref as ref from activity"), args.refresh)
    references_of = defaultdict(set)
    for row in references:
        references_of[row["prefix"]].add(row["ref"])

    org_types = organisation_types(args.refresh)
    today = datetime.date.today()
    rows = []
    for snapshot in snapshots:
        publisher = snapshot.name[:-len(".json.gz")]
        stats = json.load(gzip.open(snapshot)).get("stats") or {}
        dashboard = stats.get("comprehensiveness_new_non_gherkin") or {}
        files = cached(f"{publisher}_country_stats.json", lambda: {
            "countries": dashboard_stats(publisher, "comprehensiveness_new_countries"),
            "strategies": dashboard_stats(publisher, "comprehensiveness_new_countries_with_strategy_or_mou"),
            "budgets": dashboard_stats(publisher, "comprehensiveness_new_disaggregated_budgets"),
        }, args.refresh)
        regional_budgets = cached(f"{publisher}_regional_budgets.json", lambda: query(
            "select recipientregion_code as region, recipientregion_vocabulary as vocabulary, "
            f"periodend_isodate as period_end from organisation_recipientregionbudget where prefix={quoted(publisher)}"),
            args.refresh)
        regionally_covered = countries_with_regional_budget(regional_budgets, today)

        usd = defaultdict(float)
        for reference in references_of.get(publisher, ()):
            for country, amount in spent.get(reference, {}).items():
                usd[country] += amount
        countries = sorted(country for country, amount in usd.items() if amount >= MINIMUM_USD_A_YEAR)
        org_type = org_types.get(publisher, "")
        if org_type in NGO_TYPES:
            countries = []
        two_year_budgets = bool(references_of.get(publisher, set()) & TWO_YEAR_BUDGET_AGENCIES)
        with_strategy = set(files["strategies"])

        row = {
            "publisher": publisher,
            "organisation_type": org_type,
            "dashboard_countries": len(files["countries"]),
            "countries": len(countries),
            "country_codes": " ".join(countries),
            "countries_without_strategy": " ".join(c for c in countries if c not in with_strategy),
            f"dashboard {STRATEGY_TEST}": (dashboard.get(STRATEGY) or {}).get(STRATEGY_TEST),
            f"new {STRATEGY_TEST}": share(countries, with_strategy),
        }
        for year, test in BUDGET_TESTS.items():
            row[f"dashboard {test}"] = (dashboard.get(BUDGETS) or {}).get(test)
            with_budget = set(files["budgets"].get(str(year), {})) | regionally_covered[year]
            row[f"new {test}"] = None if year == 3 and two_year_budgets else share(countries, with_budget)
            row[f"countries covered only by a regional budget, year {year}"] = sum(
                country in regionally_covered[year] and country not in files["budgets"].get(str(year), {})
                for country in countries)
        rows.append(row)
        print(f"{publisher:28}{len(files['countries']):>5} countries today {len(countries):>4} on the new list", flush=True)

    with OUT.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n{len(rows)} publishers in {time.time() - started:.0f}s. Wrote {OUT.name}")


if __name__ == "__main__":
    main()
