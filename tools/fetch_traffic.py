#!/usr/bin/env python3
'''
Collect the weekly traffic of the LAMMPS web server for the dashboard card as
data/external/traffic.json.  Only the Python standard library is required.

The source is visitors.tsv, which visitor-report.py (webserver/ in
lammps/devops) makes from the logs of the web server: one line per week, site,
type of visitor, and program, with the requests, pages, other files, bytes,
and different visitors.  It is not public, so that this script only works
where DASHBOARD_DATA_URLS says from which file to read it (sourceurl.py).
What is written here, and so published, are the sums per site and type
of visitor (GROUPS): no names of programs, and nothing about single visitors.

The source keeps all weeks, so nothing has to be archived here: the file has
the last WEEKS weeks and is written anew every time.  A source that cannot be
read is skipped with a warning, and the file keeps what it had.

    {"columns": ["requests", "pages", "files", "bytes", "visitors"],
     "weeks": [{"week": "2026-12-21",
                "sites": {"www": {"people": [1, 1, 0, 1000, 1], ...}, ...}}]}

"week" is its Monday.  "visitors" is null for the weeks counted before it was
part of the source.

Usage: python3 tools/fetch_traffic.py [--output data/external/traffic.json]
                                      [--url URL] [--dry-run]

--url also takes a file:// URL.
'''

from argparse import ArgumentParser
import json
import os
import sys
import urllib.request

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import sourceurl

URL = 'https://www.lammps.org/internal/stats/visitors.tsv'
SITES = ('www', 'docs', 'download')
COLUMNS = ('requests', 'pages', 'files', 'bytes', 'visitors')
WEEKS = 26
# the pages of the website before that loaded no style sheets or scripts, by
# which people are told apart from programs that pretend to be a browser
FIRST_WEEK = '2026-07-20'
# the types of visitor on the dashboard, and those of visitor-report.py in
# each.  our own build machines ("buildbot") are left out
GROUPS = {
    'people': ('human',),
    'search': ('search',),
    'tools': ('tools',),
    'ai': ('ai',),
    'other': ('other', 'scan'),
    'unclear': ('noasset', 'unknown'),
}
GROUP_OF = {kind: group for group, kinds in GROUPS.items() for kind in kinds}

def read_weeks(lines):
    '''the last WEEKS weeks of the source, oldest first'''
    header = next(lines, '').rstrip('\n').split('\t')
    if header[:4] != ['week', 'log', 'category', 'agent'] or \
       header[4:8] != list(COLUMNS[:4]):
        raise ValueError('not the expected columns')
    weeks = {}
    for line in lines:
        week, site, kind, _, *values = line.rstrip('\n').split('\t')
        if week < FIRST_WEEK or site not in SITES or kind not in GROUP_OF:
            continue
        values = [int(value) for value in values]
        if len(values) == 4:
            values.append(None)
        groups = weeks.setdefault(week, {}).setdefault(site, {})
        total = groups.setdefault(GROUP_OF[kind], [0] * len(COLUMNS))
        for i, value in enumerate(values):
            total[i] = None if value is None or total[i] is None else total[i] + value
    return [{'week': week, 'sites': weeks[week]} for week in sorted(weeks)[-WEEKS:]]

if __name__ == "__main__":
    parser = ArgumentParser(description="Collect the weekly traffic of the web server")
    parser.add_argument("--output", default="data/external/traffic.json",
                        help="Output file")
    parser.add_argument("--url", default=URL, help="URL of the weekly numbers")
    parser.add_argument("--dry-run", action='store_true', default=False,
                        help="Only report what would be written")
    args = parser.parse_args()

    try:
        request = urllib.request.Request(
            sourceurl.read_from(args.url), headers={'User-Agent': 'lammps-test-results ingest'})
        with urllib.request.urlopen(request, timeout=30) as response:
            weeks = read_weeks(iter(response.read().decode('utf-8').splitlines(True)))
        if not weeks:
            raise ValueError('no week in it')
    except Exception as err:
        print(f"WARNING: skipping {args.url}: {err}", file=sys.stderr)
        sys.exit(0)

    summary = f"{len(weeks)} weeks up to that of {weeks[-1]['week']}"
    if args.dry_run:
        print(f"would write {args.output}: {summary}")
        sys.exit(0)
    os.makedirs(os.path.dirname(args.output) or '.', exist_ok=True)
    with open(args.output, 'w') as f:
        json.dump({'columns': COLUMNS, 'weeks': weeks}, f, indent=1)
        f.write('\n')
    print(f"updated {args.output}: {summary}")
