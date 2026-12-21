#!/usr/bin/env python3
'''
Fetch the results of the full regression test runs from the LAMMPS buildbot
(https://ci.lammps.org) through its public REST API, which needs no token,
and archive them under data/full-regression/<config>/<runid>/run.json.

The buildbot runs them after every merge into develop, in one configuration
per builder: regression-serial (one MPI task), regression-parallel (four MPI
tasks), regression-openmp (two MPI tasks with two OpenMP threads each,
through the OPENMP package), and regression-kokkos (the same through
KOKKOS/OpenMP).  The step "regression" of a build keeps the run.json of its
run (the format of tools/rundata.py) as its log "json", next to a JUnit XML
file of the same data, which is not ingested since the JSON is a superset of
it.  The API serves a log with three lines in front of it (builder, build
number, worker), which are dropped up to the JSON document.

A build is read when it is complete and successful, of the develop branch of
lammps/lammps - forced builds included, but not those of a fork or of
another branch, nor the builds of pull requests, which have builders of
their own - and started in the last --days days.  A build only fails where
LAMMPS did not compile or the set of runs is incomplete, never for the
outcome of a test, so a failed build has no results to archive.  Ingestion
is idempotent on the contents: results whose generation time and commit are
already archived are skipped, and this script can run as often as necessary.

The archive keeps one run per commit, since every archived run is a point of
the trend on the dashboard.  Of the builds of one commit (a forced build
repeats one) only the newest is read.  Its results replace the run archived
for that commit (the newest run of a commit is the one with the test scripts
and the settings as they ended up), and results that repeat its every
verdict are not archived at all - that is a rerun rather than a change.

The commit and the branch are taken from the "commit" and "branch" metadata
fields; where those are absent they are recovered from the "git_info"
property ("Git info (<branch> / <describe>)"), which is also the only source
of the git describe string stored as "version".  The website and the status
issue read the commit as "sha".  The run records the build page as its
run_url and the log as its source_url.

The run id is stamped with the run's generation time, which carries a time
zone, and with the start of the build where it does not.

An unreachable buildbot, or a log that does not deliver a usable run.json, is
skipped with a warning, leaving the already archived runs untouched.

Usage: python3 tools/fetch_regression.py [--datadir data] [--dry-run]
                                         [--config serial] [--days 7]
'''

from argparse import ArgumentParser
import datetime
import json
import os
import shutil
import sys
import urllib.error

# one builder per configuration the inputs are run in: serial, 4 MPI tasks,
# 2 MPI tasks with 2 OpenMP threads each through the OPENMP package, and the
# same through KOKKOS/OpenMP.  the name of the builder is what identifies the
# configuration: the "config_file" property names a file of the tester, and
# only the title of the run spells the difference out
CONFIGS = ('serial', 'parallel', 'openmp', 'kokkos')
BUILDER = 'regression-{}'
STEP = 'regression'
LOG = 'json'
SUITE = 'full-regression'
# SUCCESS and WARNINGS: the other results of a build leave no complete run
COMPLETED = (0, 1)
# results that must not be archived, as (configuration, generation time)
# pairs: a misconfigured run is only noticed after it has been built, and it
# is the newest of its commit until the next build; listing it here keeps it
# out of the archive in the meantime.  a generation time identifies one run
# and no other, so an entry cannot reject the run that replaces it, and it
# can be dropped once that has been archived
DISCARDED = set()

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import fetch_buildbot
import rundata

def fetch_log(build):
    '''the run.json document of a build and the URL of its log'''
    path = f"/builds/{build['buildid']}/steps/{STEP}/logs/{LOG}/raw"
    raw = fetch_buildbot.api(path)
    # the three lines of the API in front of the log
    start = 0
    while start < len(raw) and not raw.startswith(b'{', start):
        end = raw.find(b'\n', start)
        if end < 0:
            raise ValueError('no JSON document in the log')
        start = end + 1
    return json.loads(raw[start:].decode('utf-8')), fetch_buildbot.API + path

def newest_per_commit(builds):
    '''of the builds of one commit only the newest, oldest commit first'''
    newest = {}
    for build in builds:
        if build['sha'] not in newest or build['number'] > newest[build['sha']]['number']:
            newest[build['sha']] = build
    return sorted(newest.values(), key=lambda build: build['number'])

def ingest(build, builderid, datadir, config, dry_run=False):
    '''archive the results of one build; returns 1 if a new run was written'''
    suite = f'{SUITE}/{config}'
    what = f"build {build['number']} of {BUILDER.format(config)}"
    if build['results'] not in COMPLETED:
        print(f"{suite}: {what} did not complete its runs: nothing to archive")
        return 0
    try:
        data, url = fetch_log(build)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            print(f"{suite}: {what} has no {LOG} log: nothing to archive")
        else:
            print(f"WARNING: skipping {suite}: {what}: {err}", file=sys.stderr)
        return 0
    except Exception as err:
        print(f"WARNING: skipping {suite}: {what}: {err}", file=sys.stderr)
        return 0

    tests = data.get('tests') if isinstance(data, dict) else None
    meta = data.get('metadata') if isinstance(data, dict) else None
    if not isinstance(meta, dict) or not isinstance(tests, dict) or not tests:
        print(f"WARNING: skipping {suite}: {what}: not a run.json document",
              file=sys.stderr)
        return 0

    generated = meta.get('generated', '')
    if (config, generated) in DISCARDED:
        print(f"{suite}: skipping the discarded results of {generated}")
        return 0
    # the git_info property is the fallback for results without the commit
    # and the branch as metadata in their own right
    branch, version, sha = rundata.parse_git_info(
        meta.get('properties', {}).get('git_info', ''))
    sha = meta.get('commit') or sha or build['sha']
    branch = meta.get('branch') or branch
    seen = rundata.already_archived(datadir, suite, generated, sha)
    if seen:
        print(f"{suite}: already archived as {seen}")
        return 0
    # one run per commit: results that repeat a commit replace the run
    # archived for it, and are not archived at all where they repeat its
    # every verdict as well - that is a rerun and not a change
    superseded = rundata.archived_with_commit(datadir, suite, sha)
    if superseded and not rundata.verdicts_moved(
            datadir, suite, superseded[-1], tests):
        print(f"{suite}: unchanged since {superseded[-1]}")
        return 0

    started = datetime.datetime.fromtimestamp(build['started_at'], datetime.timezone.utc)
    runid = rundata.run_id_string(started, generated, sha)
    rundir = os.path.join(datadir, suite, runid)
    if os.path.isdir(rundir):
        print(f"{suite}: {runid} already archived")
        return 0

    counts = meta.get('counts', {})
    if counts.get('tests') != len(tests):
        print(f"NOTE: {suite}/{runid}: counts cover {counts.get('tests')} of"
              f" {len(tests)} tests", file=sys.stderr)
    meta['branch'] = branch
    meta['version'] = version
    meta['sha'] = sha
    meta['run_url'] = (f"{fetch_buildbot.BUILDBOT}/#/builders/{builderid}"
                       f"/builds/{build['number']}")
    meta['source_url'] = url

    if dry_run:
        print(f"would ingest {suite}/{runid}: {counts.get('tests')} tests,"
              f" {counts.get('failed')} failed, {counts.get('error')} errors")
        for old in superseded:
            print(f"would replace {suite}/{old}: same commit {sha[:10]}")
        return 1

    os.makedirs(rundir, exist_ok=True)
    with open(os.path.join(rundir, 'run.json'), 'w') as f:
        json.dump({'metadata': meta, 'tests': tests}, f, indent=2)
        f.write('\n')
    print(f"ingested {suite}/{runid} from {what}")
    # after the new run is on disk, never before: a failure in between leaves
    # the commit archived twice, which the next ingest cleans up, rather than
    # not at all
    for old in superseded:
        shutil.rmtree(os.path.join(datadir, suite, old))
        print(f"{suite}: replaced {old}, same commit {sha[:10]}")
    if superseded:
        # a run that is gone must not be answered for out of the read cache
        rundata.load_run.cache_clear()
    return 1

def ingest_config(datadir, config, days, ids, dry_run=False):
    '''archive the new results of the builder of one configuration'''
    builder = BUILDER.format(config)
    if builder not in ids:
        print(f"WARNING: the buildbot has no builder {builder}", file=sys.stderr)
        return 0
    try:
        builds = fetch_buildbot.candidate_builds(ids[builder], days)
    except Exception as err:
        print(f"WARNING: skipping {builder}: {fetch_buildbot.API}: {err}", file=sys.stderr)
        return 0
    return sum(ingest(build, ids[builder], datadir, config, dry_run)
               for build in newest_per_commit(builds))

if __name__ == "__main__":
    parser = ArgumentParser(description="Fetch the regression test results of the buildbot")
    parser.add_argument("--datadir", default="data", help="Data directory")
    parser.add_argument("--days", type=int, default=fetch_buildbot.LOOKBACK_DAYS,
                        help="Read the builds started in this many past days")
    parser.add_argument("--config", action='append', choices=CONFIGS,
                        help="Only fetch this configuration (repeatable)")
    parser.add_argument("--dry-run", action='store_true', default=False,
                        help="Only report what would be ingested")
    args = parser.parse_args()

    try:
        ids = fetch_buildbot.builder_ids()
    except Exception as err:
        print(f"WARNING: skipping the regression results: {fetch_buildbot.API}: {err}",
              file=sys.stderr)
        sys.exit(0)
    total = 0
    for config in (args.config or CONFIGS):
        total += ingest_config(args.datadir, config, args.days, ids, args.dry_run)
    print(f"ingested {total} new regression run(s) from {fetch_buildbot.BUILDBOT}")
