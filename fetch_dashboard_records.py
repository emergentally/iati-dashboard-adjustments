"""Download each publisher's record, with its statistics, from the Dashboard API.

Run:  python fetch_dashboard_records.py SNAPSHOT_DIR

Reads the publishers to fetch from publishers.txt, one short name per line,
and writes SNAPSHOT_DIR/<publisher>.json.gz for each. The other scripts take
that folder as their input.
"""
import gzip, sys, time, urllib.request
from pathlib import Path

API = "https://dev2-dashboard.iatistandard.org/api/reporting-orgs/"
PUBLISHERS = Path(__file__).parent / "publishers.txt"


def fetch(url):
    for attempt in range(4):
        try:
            # The server refuses urllib's default client name.
            req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0"})
            return urllib.request.urlopen(req, timeout=300).read()
        except Exception:
            if attempt == 3:
                raise
            time.sleep(10)


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    publishers = PUBLISHERS.read_text().split()
    for publisher in publishers:
        (out / f"{publisher}.json.gz").write_bytes(gzip.compress(fetch(f"{API}{publisher}.json?show_stats=1")))
        print(publisher, flush=True)
    print(f"\n{len(publishers)} publishers. Wrote {out}")


if __name__ == "__main__":
    main()
