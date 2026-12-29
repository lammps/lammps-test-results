#!/usr/bin/env python3
'''
Generate the static LAMMPS test status website from the archived run data.

Reads:  data/<suite>/<runid>/run.json   (see tools/rundata.py for the layout)
        data/performance/               (see tools/perfdata.py)
        data/nightly/                   (see tools/nightlydata.py)
        data/codesize/                  (see tools/codesizedata.py)
        data/external/*.json            (optional summaries, e.g. coverage)
        static/                         (vendored Bootstrap, brand CSS, logo)
Writes: _site/index.html                (dashboard)
        _site/trends.html               (outcome history, selectable range)
        _site/runs/<suite-slug>/<runid>.html  (per-run detail pages)
        _site/compare.html              (configurations of one commit)
        _site/spelling.html             (spellchecker findings of the manual)
        _site/team.html                 (monthly activity of the core team)
        _site/performance.html          (performance benchmarks)
        _site/api/summary.json          (machine readable snapshot)
        _site/static/                   (copy of the static assets)

The page layout and styling follow the design of the LAMMPS website
(www.lammps.org): Bootstrap 5 with the LAMMPS brand palette layered on
top (static/css/lammps-status.css), a dark navbar with the gold accent,
and a light/dark theme toggle. Only the Python standard library is
required.

Usage:  python3 generator/build_site.py [--datadir data] [--outdir _site]
'''

from argparse import ArgumentParser
from urllib.parse import quote
import datetime
import html
import json
import os
import re
import shutil
import sys

TOPDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.append(os.path.join(TOPDIR, 'tools'))
import buildbotdata
import codesizedata
import docsdata
import nightlydata
import perfdata
import rundata

# a runtest is a run that completed without being checked: the empty circle
# of a skip with a dot in it, short of the tick of a pass.  (the half-filled
# circles of the same block come out a third of the size in the site font)
ICONS = {'passed': '&#10003;', 'failed': '&#10007;',
         'error': '&#9888;', 'timeout': '&#9716;', 'runtest': '&#9673;',
         'skipped': '&#9675;',
         'pending': '&#8635;', 'stale': '&#9888;', 'unknown': '&#8212;'}
LABELS = {'passed': 'passed', 'failed': 'failed',
          'error': 'error', 'timeout': 'timeout', 'runtest': 'runtest',
          'skipped': 'skipped',
          'pending': 'pending', 'stale': 'stale', 'unknown': 'unknown'}
# what a runtest is, in one sentence, for wherever the word is first met
RUNTEST_NOTE = ('A "runtest" ran to completion but could not be checked against'
                ' anything - there is no reference log file, or the run was a'
                ' "-skiprun" dry run - so only the run itself was tested: it is'
                ' neither passed nor skipped, and counted apart from both.')

def esc(text):
    return html.escape(str(text), quote=True)

def status_chip(status):
    ico = ICONS.get(status, '?')
    return (f'<span class="status st-{esc(status)}"><span class="ico">{ico}</span>'
            f' {esc(LABELS.get(status, status))}</span>')

def page(title, body, root=''):
    '''wrap page content in the site chrome (navbar, footer, theme toggle)'''
    now = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} &middot; LAMMPS Test Status</title>
<script>
  (function () {{
    try {{
      var t = localStorage.getItem('theme') ||
              (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
      document.documentElement.setAttribute('data-bs-theme', t);
    }} catch (e) {{}}
  }})();
</script>
<link rel="shortcut icon" href="{root}static/favicon.ico">
<link rel="apple-touch-icon" href="{root}static/apple-touch-icon.png">
<link href="{root}static/vendor/bootstrap/bootstrap.min.css" rel="stylesheet">
<link href="{root}static/css/lammps-status.css" rel="stylesheet">
</head>
<body>
<header>
<nav class="navbar navbar-expand-lg navbar-dark bg-dark">
  <div class="container-fluid px-md-4">
    <a class="navbar-brand py-0" href="{root}index.html">
      <img src="{root}static/images/lammps-logo.png" alt="LAMMPS" height="32"
           onerror="this.replaceWith(document.createTextNode('LAMMPS'))">
    </a>
    <span class="navbar-text text-white me-auto">Test Status</span>
    <ul class="navbar-nav flex-row gap-3 me-3">
      <li class="nav-item"><a class="nav-link" href="https://ci.lammps.org/">Buildbot</a></li>
      <li class="nav-item"><a class="nav-link" href="{root}index.html">Dashboard</a></li>
      <li class="nav-item"><a class="nav-link" href="{root}trends.html">Trends</a></li>
      <li class="nav-item"><a class="nav-link" href="https://www.lammps.org/">lammps.org</a></li>
      <li class="nav-item"><a class="nav-link" href="https://docs.lammps.org/">Docs</a></li>
      <li class="nav-item"><a class="nav-link" href="https://github.com/lammps/lammps">GitHub</a></li>
    </ul>
    <button id="theme-toggle" type="button" class="theme-toggle"
            aria-label="Toggle dark mode" title="Toggle dark mode">&#9790;</button>
  </div>
</nav>
</header>
<main class="py-4">
<div class="container-fluid px-md-4">
<h1 class="h4 mb-3">{esc(title)}</h1>
{body}
</div>
</main>
<footer class="border-top py-4 text-body-secondary">
  <div class="container-fluid px-md-4 d-flex flex-wrap justify-content-between gap-2 small">
    <div>Aggregated results of the automated LAMMPS test runs.</div>
    <div>Last updated: {now} &middot;
      <a href="https://github.com/lammps/lammps-test-results">site source</a></div>
  </div>
</footer>
<script src="{root}static/vendor/bootstrap/bootstrap.bundle.min.js"></script>
<script>
  // absolute timestamps marked <time class="rel"> become relative ages when
  // the page is viewed, which a page rebuilt only once a day cannot bake in
  (function () {{
    function age(seconds) {{
      var minutes = seconds / 60;
      if (minutes < 1) return 'just now';
      if (minutes < 90) return Math.round(minutes) + ' min ago';
      if (minutes < 2880) return Math.round(minutes / 60) + ' h ago';
      return Math.round(minutes / 1440) + ' d ago';
    }}
    document.querySelectorAll('time.rel[datetime]').forEach(function (el) {{
      var when = Date.parse(el.getAttribute('datetime'));
      if (!isNaN(when)) el.textContent = age((Date.now() - when) / 1000);
    }});
  }})();
</script>
<script>
  (function () {{
    var btn = document.getElementById('theme-toggle');
    if (!btn) return;
    function sync() {{
      var dark = document.documentElement.getAttribute('data-bs-theme') === 'dark';
      btn.innerHTML = dark ? '&#9728;' : '&#9790;';
    }}
    btn.addEventListener('click', function () {{
      var dark = document.documentElement.getAttribute('data-bs-theme') === 'dark';
      var next = dark ? 'light' : 'dark';
      document.documentElement.setAttribute('data-bs-theme', next);
      try {{ localStorage.setItem('theme', next); }} catch (e) {{}}
      sync();
    }});
    sync();
  }})();
</script>
</body>
</html>
'''

def suite_slug(suite):
    return suite.replace('/', '-')

# the website and the status issue name a suite the same way (tools/rundata.py)
suite_title = rundata.suite_title

def time_tag(stamp):
    '''an absolute UTC timestamp that the browser turns into a relative age
    ("3 h ago") when the page is viewed; the pages are static and rebuilt
    only once a day, so a relative age baked in here would be wrong by the
    time anybody reads it.  the absolute time remains as the tooltip and as
    the fallback without JavaScript'''
    when = docsdata.parse_iso(stamp)
    if when is None:
        return ''
    text = esc(when.strftime('%Y-%m-%d %H:%M UTC'))
    return (f'<time class="rel" datetime="{esc(when.isoformat())}" '
            f'title="{text}">{text}</time>')

def runid_parts(runid):
    '''split a run id like 2026-07-14T00-44-31Z_4e2bce0464 into a readable
    "YYYY-MM-DD hh:mm" timestamp and the commit hash; manually ingested runs
    may lack the trailing Z. if the id does not follow either pattern, it is
    returned verbatim with an empty hash'''
    stamp, _, sha = runid.partition('_')
    for fmt in ('%Y-%m-%dT%H-%M-%SZ', '%Y-%m-%dT%H-%M-%S'):
        try:
            when = datetime.datetime.strptime(stamp, fmt)
            return when.strftime('%Y-%m-%d %H:%M'), sha
        except ValueError:
            pass
    return runid, ''

def tiles_html(counts):
    '''the counts of a run as a row of tiles, in the order of the columns of
       the status issue: the verdicts first, then the runs that are not
       verdicts.  the timeout and runtest tiles are only carried where a run
       has any, which the unit test suites never do, so that their rows stay
       short'''
    tiles = [('Tests', counts['tests'], ''), ('Passed', counts['passed'], 'st-passed'),
             ('Failed', counts['failed'], 'st-failed'), ('Errors', counts['error'], 'st-error')]
    if counts.get('timeout'):
        tiles.append(('Timeouts', counts['timeout'], 'st-timeout'))
    if counts.get('runtest'):
        tiles.append(('Runtest', counts['runtest'], 'st-runtest'))
    tiles.append(('Skipped', counts['skipped'], 'st-skipped'))
    # the gap is what decides whether the tiles fit on one line in a card of
    # a three-column dashboard: six do at gap-3, the seven of a regression
    # run only at gap-2 - with the wider gap the last one wraps alone onto a
    # line of its own, which reads as if it were something else
    gap = 'gap-2' if len(tiles) > 6 else 'gap-3'
    out = f'<div class="d-flex flex-wrap {gap} my-2">'
    for label, num, cls in tiles:
        out += (f'<div class="tile {cls}"><div class="num">{num}</div>'
                f'<div class="lbl">{label}</div></div>')
    return out + '</div>'

def limits_note(limits):
    '''how the time limit that produced the timeouts of a run is named'''
    if not limits:
        return ''
    return ' / '.join(f'{limit} s' for limit in limits) + ' limit'

# how many runs a card shows: the results of the test machines are collected
# once a day, so this is about a month of history, and 25 bars over the width
# of a card come out as wide as the weekly commit bars of the activity card.
# a poll that finds the same results again archives nothing
# (tools/fetch_regression.py), so a bar is a run and not a poll
TREND_RUNS = 25

# the segments of a bar, stacked from the bottom up.  the outcomes worth
# watching sit on the baseline, where a change in one of them is a change in
# the height of that band rather than a shift of everything above it; the
# tests that passed float on top, so that the top edge of a bar stays the
# number of tests of that run, with the runs that completed unchecked right
# below them: the two bands together are what did not break
BAR_SEGMENTS = (('failed', 'failed'), ('error', 'errors'), ('timeout', 'timed out'),
                ('skipped', 'skipped'), ('runtest', 'ran unchecked'),
                ('passed', 'passed'))

def bar_total(counts):
    '''the tests of a run that reached one of the states a bar is made of'''
    return sum(counts.get(key, 0) for key, _ in BAR_SEGMENTS)

def history_bars(history, width=234, height=96):
    '''how the outcomes of a suite are distributed over its last TREND_RUNS
       runs: one stacked bar per run, the whole bar the number of tests of
       that run, so that both the distribution and the way it moves can be
       read off it.  the bars keep their pitch while the archive fills, with
       the newest run at the right edge - three runs spread over the width of
       a card would read as a trend over a fortnight'''
    history = history[-TREND_RUNS:]
    if not history:
        return ''
    top = max(max(bar_total(counts) for _, counts in history), 1)
    barw = width // TREND_RUNS
    svg = (f'<svg class="trend d-block mt-2" width="100%" height="{height}" '
           f'viewBox="0 0 {width} {height}" preserveAspectRatio="none" role="img" '
           f'aria-label="test outcomes of the last {len(history)} runs">')
    for i, (runid, counts) in enumerate(history):
        x = (TREND_RUNS - len(history) + i) * barw
        when, sha = runid_parts(runid)
        detail = ', '.join(f'{counts[key]} {name}' for key, name in BAR_SEGMENTS
                           if counts.get(key))
        svg += (f'<g><title>{esc(when)} {esc(sha)}: {bar_total(counts)} tests'
                f' ({esc(detail)})</title>')
        # stacked from the baseline up, one pixel of margin above and below
        y = height - 1
        for key, _ in BAR_SEGMENTS:
            num = counts.get(key, 0)
            if not num:
                continue
            # a handful of tests out of a thousand is under a pixel tall and
            # would disappear; it is drawn as a sliver instead
            barh = max(num / top * (height - 2), 0.75)
            y -= barh
            svg += (f'<rect class="st-{key}" x="{x}" y="{y:.2f}" '
                    f'width="{barw - 2}" height="{barh:.2f}"/>')
        svg += '</g>'
    svg += f'<line x1="0" y1="{height - 0.5}" x2="{width}" y2="{height - 0.5}"/></svg>'
    return svg + (f'<div class="text-body-secondary small">test outcomes, last '
                  f'{len(history)} run(s)</div>')

def delta_html(diff):
    '''what changed since the previous run, as the one line a card has room
       for: the detail behind it is on the run page the card links to.  both
       numbers are always shown, so that the line reads the same on every
       card, with the color carried only by the one that is not zero'''
    new, fixed = len(diff['new_failures']), len(diff['fixed'])
    bad = 'delta-bad' if new else 'delta-zero'
    good = 'delta-good' if fixed else 'delta-zero'
    return (f'<div class="mt-2"><span class="{bad}">+{new} failed</span> '
            f'<span class="{good}">-{fixed} fixed</span> '
            f'<span class="text-body-secondary">since last run</span></div>')

def diff_summary_html(diff):
    '''one-line rendering of a run-to-run comparison'''
    parts = []
    if diff['new_failures']:
        parts.append(f'<span class="delta-bad">+{len(diff["new_failures"])} new failures</span>')
    if diff['fixed']:
        parts.append(f'<span class="delta-good">{len(diff["fixed"])} fixed</span>')
    if diff.get('new_timeouts'):
        parts.append(f'{len(diff["new_timeouts"])} newly out of time')
    if diff['new_tests']:
        parts.append(f'{len(diff["new_tests"])} new tests')
    if diff['removed_tests']:
        parts.append(f'{len(diff["removed_tests"])} removed')
    if not parts:
        return 'no changes vs previous run'
    return ' &middot; '.join(parts) + ' vs previous run'

def utc_stamp(stamp):
    '''a timestamp of a report as "YYYY-MM-DD hh:mm UTC".  the Coverity page
       publishes a day rather than a time ("Jul 27, 2026"), which is
       normalized to the same order without inventing a time of day; anything
       else is passed through as it came'''
    when = docsdata.parse_iso(stamp)
    if when is not None:
        return when.strftime('%Y-%m-%d %H:%M UTC')
    try:
        return datetime.datetime.strptime(str(stamp), '%b %d, %Y').strftime('%Y-%m-%d')
    except ValueError:
        return str(stamp)

def report_day(stamp):
    '''the day a report timestamp falls on, or None where it cannot be read.
       the Coverity page dates its analysis by the day, the build summaries
       carry a full ISO timestamp; the day is all the two have in common'''
    when = docsdata.parse_iso(stamp)
    if when is not None:
        return when.date()
    try:
        return datetime.datetime.strptime(str(stamp), '%b %d, %Y').date()
    except ValueError:
        return None

def card_footer(branch, commit, when, stale=''):
    '''the line every card that reports on a commit ends on: which branch and
       commit the result is of, and when it was produced.  one shape for all
       of them, so that the cards can be read against one another - the parts
       a report does not record are left out rather than replaced.  "stale"
       is the explanation of a result that a part of the same cron job has
       overtaken (stale_chain_parts) or that is overdue (overdue_state): the
       line turns red and carries the explanation as its tooltip'''
    ident = ' @ '.join(part for part in (str(branch), str(commit)[:10]) if part)
    parts = [esc(part) for part in (ident, when) if part]
    if not parts:
        return ''
    if stale:
        return (f'<div class="stale small mt-2" title="{esc(stale)}">'
                f'{" &middot; ".join(parts)}</div>')
    return (f'<div class="text-body-secondary small mt-2">'
            f'{" &middot; ".join(parts)}</div>')

# the static analysis, the linux-x86_64-gcc unit tests, and the code
# coverage analysis run back to back in one cron job, from one checkout of
# the repository, so a healthy night reports the same branch and commit
# three times.  the parts finish in that order: one of them naming an older
# commit than a part before it means the job broke off partway, and what it
# shows is left over from an earlier night
CHAIN_SUITE = 'unit-tests/linux-x86_64-gcc'
STALE_NOTE = ('does not match the commit of an earlier part of the same cron '
              'job (static analysis, unit tests, code coverage share one '
              'checkout): that run did not get this far')

def stale_chain_parts(summary):
    '''which parts of that cron job report a different commit than a part
       that ran before them, as a set of "analysis", "unittest", "coverage".
       an empty set is a consistent dashboard'''
    external = summary.get('external', {})
    chain = (('analysis', external.get('analysis', {})),
             ('unittest', next((s for s in summary['suites']
                                if s['suite'] == CHAIN_SUITE), {})),
             ('coverage', external.get('coverage', {})))
    stale = set()
    seen = []
    for name, info in chain:
        sha = str(info.get('commit') or info.get('sha') or '')
        if not sha:
            continue
        # the reports may abbreviate the hash; the branch belongs to the
        # identity too, because a checkout that switched branches can sit
        # on the very commit the old branch was left at
        ident = (str(info.get('branch') or ''), sha[:10])
        if any(ident != earlier for earlier in seen):
            stale.add(name)
        seen.append(ident)
    return stale

# the dashboard warns about data that is out of date, and only where that
# needs somebody's attention.  a GitHub Actions run does not: its badge says
# directly whether it failed.  what does is a test machine that has stopped
# publishing, and a collection that has stopped altogether.
#
# the test machines (the suites collected from download.lammps.org, whose
# runs record a source_url) run only when the branch they test has changed,
# so the age of a result says nothing by itself.  a result is overdue when
# that branch moved on from the commit it tested and nothing newer has come
# in for OVERDUE_HOURS - counted from the end of the run, where the branch
# moved while it ran: one instance runs at a time, so a push made meanwhile
# has to wait for the next one.  that is what the day of grace is for: the next run and the time it
# takes to be launched.  the day between two polls of this site does not
# add to it, since the results are fetched right before the site is built.
# when the branch moved is taken from the pushes GitHub records for it
# (tools/fetch_pushes.py); a branch that is not on GitHub has none, and a
# result of it is not judged
OVERDUE_HOURS = rundata.OVERDUE_HOURS
# the collectors are polled once a day, and tools/fetch_buildbot.py rewrites
# data/external/buildbot.json each time: when that is older than two days, the
# collection itself stopped (or cannot reach the buildbot), and every result on
# the page may be older than it looks.  a site made by the daily build has a new
# one, so this is only ever seen on a site rebuilt after a push to this repository
COLLECT_STALE_HOURS = 50
# the nightly package builds are not a suite, but are judged like one, by the
# branch and commit they report.  they are listed under this name
NIGHTLY_SUITE = 'nightly-builds'
NIGHTLY_URL = 'https://download.lammps.org/nightly/'

def runid_time(runid):
    '''the time a run id is stamped with, as an aware datetime, or None'''
    stamp = runid.partition('_')[0]
    for fmt in ('%Y-%m-%dT%H-%M-%SZ', '%Y-%m-%dT%H-%M-%S'):
        try:
            return datetime.datetime.strptime(stamp, fmt).replace(
                tzinfo=datetime.timezone.utc)
        except ValueError:
            pass
    return None

moved_on = rundata.moved_on

def overdue_state(summary, now=None):
    '''what the dashboard warns about, as a dict with

         note     the one line the dashboard leads with, empty where all is well
         entries  (text, url) of each overdue result
         suites   the overdue suites and why, for the marks further down'''
    now = now or datetime.datetime.now(datetime.timezone.utc)
    external = summary.get('external', {})
    branches = (external.get('pushes') or {}).get('branches', {})
    state = {'note': '', 'entries': [], 'suites': {}}
    for entry in summary['suites']:
        if not entry.get('published'):
            continue
        branch, sha = entry.get('branch', ''), entry.get('sha', '')
        finished = runid_time(entry['latest'])
        moved = moved_on(branches.get(branch, []), sha, finished)
        if moved is None:
            continue
        # a push made while the run was going could not be in it
        waiting = max(moved, finished) if finished else moved
        if (now - waiting).total_seconds() <= OVERDUE_HOURS * 3600:
            continue
        when = runid_parts(entry['latest'])[0]
        text = (f"{entry['suite']}: the newest result is of {branch} @ {sha[:10]}"
                f" from {when} UTC, and {branch} moved on"
                f" {moved:%Y-%m-%d %H:%M} UTC")
        state['suites'][entry['suite']] = text
        state['entries'].append((text, run_link(entry['suite'], entry['latest'])))
    builds = summary.get('nightly')
    latest = builds[-1] if builds else {}
    moved = nightlydata.overdue_since(latest, branches, now)
    if moved:
        branch, sha = latest.get('branch', ''), latest.get('commit', '')
        finished = docsdata.parse_iso(latest.get('date'))
        text = (f"nightly package builds: the newest build is of {branch} @ {sha[:10]}"
                f" from {finished:%Y-%m-%d %H:%M} UTC, and {branch} moved on"
                f" {moved:%Y-%m-%d %H:%M} UTC")
        state['suites'][NIGHTLY_SUITE] = text
        state['entries'].append((text, latest.get('url', NIGHTLY_URL)))
    notes = []
    report = external.get('buildbot')
    if report:
        age = docsdata.parse_iso(report.get('generated', ''))
        if age is None or (now - age).total_seconds() > COLLECT_STALE_HOURS * 3600:
            notes.append('the results were last collected on '
                         + (utc_stamp(report.get('generated')) or 'an unknown date'))
    if state['entries']:
        notes.append(f"{len(state['entries'])} result(s) from the test machines"
                     f" are more than {OVERDUE_HOURS} h behind the branch they test")
    state['note'] = '; '.join(notes)
    return state

def overdue_banner(state):
    '''the line the dashboard leads with when data on it is out of date, and
       nothing at all when it is not'''
    if not state['note']:
        return ''
    body = (f'<div class="alert alert-danger py-2 px-3 mt-2" role="alert">'
            f'<div>{status_chip("stale")} <strong>Out-of-date data:</strong> '
            f'{esc(state["note"])}.</div>')
    if state['entries']:
        body += '<ul class="small mb-0 mt-2">'
        for text, url in state['entries']:
            body += f'<li><a href="{esc(url)}">{esc(text)}</a></li>'
        body += '</ul>'
    return body + '</div><hr class="my-4">'

def overdue_mark(state, suite):
    '''the warning glyph an overdue suite carries, with the reason as the
       tooltip of the sign itself'''
    if suite not in state['suites']:
        return ''
    return (f' <span class="status st-stale" title="{esc(state["suites"][suite])}">'
            f'<span class="ico">{ICONS["stale"]}</span></span>')

# live GitHub Actions status badges, mirroring data/ci.yaml on the LAMMPS
# website (update both when a workflow file is renamed)
CI_REPO = 'lammps/lammps'
CI_BRANCH = 'develop'
CI_BADGES_GITHUB = (
    ('Style check', 'style-check.yml'),
    ('GNU make', 'check-gnu-make.yml'),
    ('CodeQL', 'codeql-analysis.yml'),
)

# live Worker status badges from the buildbot CI at Temple
CI_BUILDBOT = 'https://ci.lammps.org'
CI_BADGES_BUILDBOT = (
    (20, 'Linux Clang 21 w/ C++17', 'linux-x86-clang-cxx17'),
    (15, 'Linux Clang 21 w/ C++23', 'linux-x86-clang-cxx23'),
    (18, 'Linux GCC 14 w/ C++23', 'linux-x86-gcc-cxx23'),
    (24, 'Linux GCC 14 Basic preset', 'linux-x86-gcc-basic'),
    (17, 'Linux GCC 14 w/ BIGBIG', 'linux-x86-gcc-bigbig'),
    (19, 'Linux GCC 14 w/ FFT_SINGLE', 'linux-x86-gcc-fftsingle'),
    (25, 'Linux GCC 11 on RHEL 9', 'linux-x86-gcc-el9'),
    (70, 'Linux GCC 14 on ARM64', 'linux-arm64-gcc'),
    (16, 'Linux Intel oneAPI w/ MKL', 'linux-x86-oneapi'),
    ( 6, 'Linux GPU/CUDA 12.9, double precision', 'linux-x86-gpu-cuda-double'),
    ( 3, 'Linux GPU/CUDA 12.9, single precision', 'linux-x86-gpu-cuda-single'),
    ( 4, 'Linux GPU/OpenCL, mixed precision', 'linux-x86-gpu-opencl-mixed'),
    ( 5, 'Linux KOKKOS/CUDA 12.9, double precision', 'linux-x86-kokkos-cuda-double'),
    ( 7, 'Linux KOKKOS/CUDA 12.9, mixed precision', 'linux-x86-kokkos-cuda-mixed'),
    (92, 'Linux KOKKOS/CUDA 12.9, single precision', 'linux-x86-kokkos-cuda-single'),
    ( 9, 'Linux KOKKOS/OpenMP, double precision', 'linux-x86-kokkos-openmp-double'),
    (12, 'Linux KOKKOS/OpenMP, mixed precision', 'linux-x86-kokkos-openmp-mixed'),
    ( 8, 'Linux KOKKOS/OpenMP, single precision', 'linux-x86-kokkos-openmp-single'),
    (13, 'Linux KOKKOS/Serial, double precision', 'linux-x86-kokkos-serial-double'),
    (11, 'Linux KOKKOS/Serial, mixed precision', 'linux-x86-kokkos-serial-mixed'),
    (14, 'Linux KOKKOS/Serial, single precision', 'linux-x86-kokkos-serial-single'),
    (27, 'Windows 11, MSVC 19.51', 'windows-x86-msvc'),
    (23, 'macOS 12 on Intel, Clang 14', 'macos12-x86-clang'),
    (26, 'macOS 26 on Intel, Clang 21', 'macos26-x86-clang'),
    (53, 'macOS 27 on Apple M1, Clang 21', 'macos-arm64-clang'),
    (22, 'FreeBSD 15, Clang 19 ', 'freebsd-x86-clang'),
    (51, 'Check examples with -skiprun', 'check-examples'),
    (56, 'Build and load plugins', 'check-plugins'),
    (96, 'Build Windows installers', 'package-windows'),
)

def ci_badges_github_html():
    '''row of live workflow status badges served by GitHub; they reflect
       the latest post-merge run at view time, complementing the archived
       results below'''
    out = '<div class="d-flex flex-wrap gap-2 my-2">'
    for label, file in CI_BADGES_GITHUB:
        out += (f'<a href="https://github.com/{CI_REPO}/actions/workflows/{file}'
                f'?query=branch%3A{CI_BRANCH}" target="_blank" rel="noopener" '
                f'title="{esc(label)} - {CI_BRANCH} branch">'
                f'<img src="https://github.com/{CI_REPO}/actions/workflows/{file}'
                f'/badge.svg?branch={CI_BRANCH}" alt="{esc(label)} build status" '
                f'height="20" loading="lazy"></a>')
    return out + '</div>'

def ci_badges_buildbot_html():
    '''row of live buildbot status badges served by Buildbot@Temple; they reflect
       the latest post-merge run at view time, complementing the archived
       results below'''
    out = '<div class="d-flex flex-wrap gap-2 my-2">'
    for num, label, builder in CI_BADGES_BUILDBOT:
        out += (f'<a href="{CI_BUILDBOT}/#/builders/{num}" target="_blank" rel="noopener"> '
                f'<img src="{CI_BUILDBOT}/plugins/badges/{builder}.svg'
                f'?left_text={quote(label)}" alt="{esc(label)} build status" '
                f'height="20" loading="lazy"></a>')
    return out + '</div>'

def activity_card(activity, team_page=False):
    '''dashboard card with repository activity: open work tiles and a
       bar chart of weekly commit counts (last half year)'''
    out = '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
    out += (f'<h3 class="h6 card-title"><a href="{esc(activity.get("url", ""))}">'
            'Repository activity</a></h3>')
    out += '<div class="d-flex flex-wrap gap-4 my-2">'
    for label, key in (('open PRs', 'open_prs'), ('open issues', 'open_issues'),
                       ('stars', 'stars'), ('forks', 'forks')):
        if key in activity:
            out += (f'<div class="tile"><div class="num">{activity[key]}</div>'
                    f'<div class="lbl">{esc(label)}</div></div>')
    out += '</div>'

    weeks = activity.get('commits_per_week', [])[-26:]
    if len(weeks) > 1:
        # the bars keep their proportions in a coordinate system of their own
        # and are stretched to whatever width the card has; the height is in
        # pixels, so the baseline stays one pixel thick
        width, height = 234, 96
        top = max(max(n for _, n in weeks), 1)
        barw = width // len(weeks)
        svg = (f'<svg class="actbar d-block mt-2" width="100%" height="{height}" '
               f'viewBox="0 0 {width} {height}" preserveAspectRatio="none" '
               f'role="img" aria-label="commits per week">')
        for i, (day, n) in enumerate(weeks):
            barh = round((n / top) * (height - 10))
            svg += (f'<rect x="{i * barw}" y="{height - 2 - barh}" '
                    f'width="{barw - 2}" height="{max(barh, 1)}" rx="1">'
                    f'<title>week of {esc(day)}: {n} commits</title></rect>')
        svg += (f'<line x1="0" y1="{height - 1}" x2="{width}" y2="{height - 1}"/>')
        svg += '</svg>'
        out += svg
        out += (f'<div class="text-body-secondary small">commits per week, last '
                f'{len(weeks)} weeks</div>')
    # the card counts the repository as a whole; who did the work is a page
    # of its own, because it needs a chart per person and metric
    if team_page:
        out += ('<div class="mt-2 small"><a href="team.html">'
                'Core developer activity</a></div>')
    return out + '</div></div></div>'

BUILDBOT_URL = 'https://ci.lammps.org'
# a day is archived on the morning after; none for two days means that the
# fetch does not work
BUILDBOT_STALE_DAYS = 2

def per_day(value, days):
    return f'{value / days:.1f}' if days else '&ndash;'

def minutes_text(minutes):
    return duration_text(round(minutes * 60)) if minutes is not None else '&ndash;'

def busy_text(sums, pool):
    share = buildbotdata.utilization(sums, pool)
    if share is None:
        return '&ndash;'
    return (f'<span title="{sums["busy_hours"].get(pool, 0):.0f} of'
            f' {sums["available_hours"][pool]:.0f} worker hours">{share:.0f}%</span>')

def buildbot_card(days, live, today=None):
    '''dashboard card with the work of the buildbot (ci.lammps.org): the
       numbers of the last complete day next to the means of the last
       buildbotdata.WEEK days (tools/fetch_buildbot.py), and the live state of
       its builders, workers, and machines.  the days are those of New York,
       where the build windows are set, and only complete ones, so that every
       update on the next day shows the same numbers, at whatever time it runs.
       there are no charts: merges and pushes come in bursts, so a day says
       little, and the week is the mean'''
    live = live or {}
    url = live.get('url', BUILDBOT_URL)
    out = '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
    if days:
        last = days[-1]
        one = buildbotdata.totals([last])
        week = buildbotdata.totals(days)
        n = week['days']
        when = buildbotdata.newest_day(days)
        heading = when.strftime('%b %d') if when else esc(last.get('day', ''))
        out += ('<table class="table table-sm table-borderless small mb-1"><thead><tr>'
                f'<th class="h6 card-title" style="padding-left: 0;"><a style="font-size: 105%;" href="{esc(url)}">Buildbot</a></th><th class="n">{heading}</th>'
                f'<th class="n" title="the mean of the last {n} day(s)">per day, {n} d</th>'
                '</tr></thead><tbody>')
        rows = (
            ('merges tested', 'merges into develop and maintenance',
             one['merges'], per_day(week['merges'], n)),
            ('PR pushes tested', 'new head commits of pull requests that were built',
             one['pr_pushes'], per_day(week['pr_pushes'], n)),
            ('builds of branches', 'builds of develop and maintenance, forced builds and rebuilds',
             one['branch'], per_day(week['branch'], n)),
            ('of them failed', 'failed or broken builds of branches (those of pull'
             ' requests fail whenever the pull request does)',
             one['failed'], per_day(week['failed'], n)),
            ('builds of PRs', 'builds of pull requests, of them failed: last day'
             f' {one["pr_failed"]}, {n} days {week["pr_failed"]}',
             one['pr'], per_day(week['pr'], n)),
            ('merge to results', 'median time from a merge to the end of its last CPU'
             ' and VM build (the GPU builds are not counted); longest: last'
             f' day {minutes_text(max(one["merge_minutes"], default=None))},'
             f' {n} days {minutes_text(max(week["merge_minutes"], default=None))}',
             minutes_text(buildbotdata.median(one['merge_minutes'])),
             minutes_text(buildbotdata.median(week['merge_minutes']))),
            ('CPU worker wait', '90% of the CPU builds started within this time after'
             ' they were requested: the CPU workers are short when it grows',
             minutes_text(None if not one['queue_seconds'] else
                          buildbotdata.percentile(one['queue_seconds'], 0.9) / 60),
             minutes_text(None if not week['queue_seconds'] else
                          buildbotdata.percentile(week['queue_seconds'], 0.9) / 60)),
            ('GPU busy', 'share of the hours the GPU workers of gpu,'
             ' gpu2, a01, and a02 may build that they did', busy_text(one, 'gpu'),
             busy_text(week, 'gpu')),
            ('CPU busy', 'share of the hours the CPU workers of compute, c01-c08, and'
             ' rstudio may build that they did', busy_text(one, 'cpu'), busy_text(week, 'cpu')),
        )
        for label, tip, value, mean in rows:
            out += (f'<tr><td title="{esc(tip)}" style="padding: 0;">{esc(label)}</td>'
                    f'<td class="n" style="padding: 0;">{value}</td><td class="n" style="padding: 0;">{mean}</td></tr>')
        out += '</tbody></table>'
        # disabled for now. not sure it is useful here
        if False:
            failing = {}
            for day in days:
                for builderid, name in day.get('failed_builders', []):
                    failing[name] = builderid
            if failing:
                links = ', '.join(f'<a href="{esc(url)}/#/builders/{builderid}">{esc(name)}</a>'
                                  for name, builderid in sorted(failing.items()))
                out += f'<div class="small mt-1">failed in {n} days: {links}</div>'
    else:
        out += '<div class="text-body-secondary small">no day archived yet</div>'

    if live.get('workers'):
        missing = live.get('disconnected', [])
        state = (f', <span class="stale" title="{esc(", ".join(missing))}">{len(missing)}'
                 f' not connected</span>' if missing else ', all connected')
        out += (f'<div class="small mt-2"> {live.get("builders", 0)+live.get("pr_builders", 0)} '
                f'builders  on {live["workers"]} workers{state}</div>')
    machines = list(live.get('hardware', {}).get('machines', {}).values())
    if machines:
        memory = sum(m.get('memory_gib', 0) for m in machines) / 1024
        gpus = sum(m.get('gpus', 0) for m in machines)
        out += (f'<div class="text-body-secondary small">'
                f'<a href="{esc(url)}/monitor/">{len(machines)}'
                f' machine{"" if len(machines) == 1 else "s"}</a>:'
                f' {sum(m.get("cores", 0) for m in machines)} CPU cores '
                f' {memory:.1f} TiB memory, {gpus} GPU{"" if gpus == 1 else "s"}</div>')
    if days:
        today = today or datetime.datetime.now(datetime.timezone.utc).date()
        when = buildbotdata.newest_day(days)
        stale = ''
        if when and (today - when).days > BUILDBOT_STALE_DAYS:
            stale = f'no new day of statistics for {(today - when).days - 1} days'
            out += card_footer('', '', f'{when.isoformat() if when else ""} ', stale)
    return out + '</div></div></div>'

CODE_WEEKS = 26
# two runs of the weekly count in a row would have to be missing
CODE_STALE_DAYS = 14
# a group that hardly changes should not look as busy as one that does
CODE_MIN_SCALE = 100

def lines_text(lines):
    '''a number of lines in the few digits a card has room for'''
    if lines >= 1000000:
        return f'{lines / 1000000:.2f} M'
    return f'{lines / 1000:.0f} k' if lines >= 1000 else str(lines)

def code_size_card(weeks, now=None, width=234, stack=60, strip=14):
    '''dashboard card with the lines of code over the last CODE_WEEKS weeks,
       as two charts on the same columns like the performance card.

       above, one stacked bar per week with one segment per group: the height
       of a bar is the size of the code.  a bar stands on zero, and the code
       grows by a percent or so in a month, so it can only show the larger
       steps.  the strips below it show what happened in a week, one per
       group, with a bar up for the lines it gained and down for those it
       lost, each to its largest change, since they differ by orders of
       magnitude: a week without a bar is one in which nothing changed.  the
       strips carry the colors and the names of the segments, which makes them
       the legend of the bars above.  "weeks" may hold one more week than is
       drawn, for the change in the first one'''
    now = now or datetime.datetime.now(datetime.timezone.utc)
    latest = weeks[-1]
    presets = latest.get('presets', {})
    groups = [codesizedata.group_lines(week, presets) for week in weeks]
    first = max(len(weeks) - CODE_WEEKS, 0)
    keys = [key for key, _, _ in codesizedata.GROUPS]
    barw = width // CODE_WEEKS
    left = CODE_WEEKS - (len(weeks) - first)
    totals = [sum(lines.values()) for lines in groups]
    top = max(max(totals), 1)
    svg = (f'<svg width="100%" height="{stack}" viewBox="0 0 {width} {stack}" '
           f'preserveAspectRatio="none" role="img" aria-label="lines of code of the'
           f' last {len(weeks) - first} weeks">')
    for i in range(first, len(weeks)):
        detail = ', '.join(f'{label} {groups[i][key]:,}'
                           for key, label, _ in codesizedata.GROUPS)
        svg += (f'<g><title>week of {esc(weeks[i].get("week", ""))}: {totals[i]:,} lines'
                f' ({esc(detail)})</title>')
        y = stack - 1
        for key in keys:
            barh = groups[i][key] / top * (stack - 2)
            y -= barh
            svg += (f'<rect class="code-{key}" x="{(left + i - first) * barw}" y="{y:.2f}" '
                    f'width="{barw - 2}" height="{barh:.2f}"/>')
        svg += '</g>'
    svg += f'<line x1="0" y1="{stack - 0.5}" x2="{width}" y2="{stack - 0.5}"/></svg>'
    out = '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
    out += (f'<h3 class="h6 card-title"><a href="https://github.com/{CI_REPO}/tree/'
            f'{esc(latest.get("branch", CI_BRANCH))}">Code size</a></h3>')
    out += (f'<div class="perf"><div class="lbl">all</div>{svg}'
            f'<div class="lbl n" title="{totals[-1]:,} lines">{lines_text(totals[-1])}</div>')

    mid = strip / 2
    for key, label, detail in codesizedata.GROUPS:
        changes = [groups[i][key] - groups[i - 1][key] if i else 0
                   for i in range(len(weeks))]
        scale = max(max(abs(change) for change in changes[first:]), CODE_MIN_SCALE)
        svg = (f'<svg width="100%" height="{strip}" viewBox="0 0 {width} {strip}" '
               f'preserveAspectRatio="none" role="img" '
               f'aria-label="{esc(label)}, lines of code gained or lost per week">')
        svg += f'<line x1="0" y1="{mid}" x2="{width}" y2="{mid}"/>'
        for i in range(first, len(weeks)):
            if not changes[i]:
                continue
            barh = max(abs(changes[i]) / scale * (mid - 0.5), 0.6)
            y = mid - barh if changes[i] > 0 else mid
            svg += (f'<g><title>week of {esc(weeks[i].get("week", ""))}: {esc(label)}'
                    f' {groups[i][key]:,} lines ({changes[i]:+,})</title>'
                    f'<rect class="code-{key}" x="{(left + i - first) * barw}" y="{y:.2f}" '
                    f'width="{barw - 2}" height="{barh:.2f}"/></g>')
        svg += '</svg>'
        out += (f'<div class="lbl" title="{esc(detail)}">'
                f'<span class="sw code-{key}"></span>{esc(label)}</div>{svg}'
                f'<div class="lbl n" title="{groups[-1][key]:,} lines">'
                f'{lines_text(groups[-1][key])}</div>')
    out += '</div>'
    out += (f'<div class="text-body-secondary small mt-1">lines of code, last'
            f' {len(weeks) - first} weeks; strips: change per week, each to its largest</div>')
    ended = datetime.date.fromisoformat(latest['week']) + datetime.timedelta(days=7)
    stale = ''
    if (now.date() - ended).days > CODE_STALE_DAYS:
        stale = f'the lines of code were last counted for the week of {latest["week"]}'
    out += card_footer(latest.get('branch', ''), latest.get('commit', ''),
                       utc_stamp(latest.get('date', '')), stale)
    return out + '</div></div></div>'

def coverity_body(coverity):
    '''the contents of the Coverity Scan card: the metrics of the analysis the
       project page reports, and below them the last build that was submitted
       for one.  those are the two ends of a long pipeline - the build is
       submitted from here, the analysis runs on the Coverity servers and can
       take days to appear - so they are stated as two things, and a
       submission that postdates the last analysis says so'''
    metrics = coverity.get('metrics', {})
    out = ''
    if metrics:
        out += '<div class="d-flex flex-wrap gap-4 my-2">'
        for label in ('Outstanding', 'Newly detected', 'Fixed', 'Defect Density'):
            if label in metrics:
                out += (f'<div class="tile"><div class="num">{esc(metrics[label])}</div>'
                        f'<div class="lbl">{esc(label.lower())}</div></div>')
        out += '</div>'
        if metrics.get('Lines of Code Analyzed'):
            # the day is named here rather than left as a bare date: the line
            # below carries one of its own, of a different event
            analyzed = utc_stamp(coverity.get('date', ''))
            parts = [f'{esc(metrics["Lines of Code Analyzed"])} lines analyzed'
                     + (f' on {esc(analyzed)}' if analyzed else '')]
            if coverity.get('version'):
                parts.append(esc(str(coverity['version'])[:10]))
            out += ('<div class="text-body-secondary small">'
                    + ' &middot; '.join(parts) + '</div>')
    else:
        out += ('<div class="text-body-secondary small">metrics not scraped yet;'
                ' see scan.coverity.com</div>')

    build = coverity.get('build') or {}
    if build:
        stamp = utc_stamp(build.get('built', ''))
        when = f'submitted {stamp}' if stamp else ''
        submitted = report_day(build.get('built'))
        analyzed = report_day(coverity.get('date'))
        # the numbers above are of an analysis of a day the build machine had
        # not even built this commit on, so they cannot be of this one
        if submitted and analyzed and submitted > analyzed:
            when += ', analysis pending'
        out += card_footer(build.get('branch', ''), build.get('commit', ''), when)
    return out

DOCS_URL = 'https://docs.lammps.org/'

def docs_detail(state):
    '''the detail of a classified build as markup: its plain text plus, where
    the state carries one, the timestamp it refers to'''
    parts = [esc(state['text'])] if state['text'] else []
    if state['stamp']:
        parts.append(time_tag(state['stamp']))
    return ' '.join(parts)

def docs_card(docs):
    '''dashboard card with the status of the automated manual builds for the
       three published variants (develop, release, and stable branch)'''
    now = datetime.datetime.now(datetime.timezone.utc)
    out = '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
    out += (f'<h3 class="h6 card-title"><a href="{esc(docs.get("url", DOCS_URL))}">'
            'Documentation builds</a></h3>')
    out += ('<table class="table table-sm table-borderless docs mb-1">'
            '<tbody>')
    notes = []
    for entry in docs.get('branches', []):
        branch = entry.get('branch', '?')
        state = docsdata.state(entry, now)

        # left column: which manual, and what it currently documents
        ident = []
        if entry.get('version'):
            # the git-describe suffix repeats the commit hash shown next to it
            version = str(entry['version']).split('-g')[0]
            ident.append(f'<span title="{esc(entry["version"])}">{esc(version)}</span>')
        if entry.get('commit'):
            ident.append(f'<code>{esc(str(entry["commit"])[:10])}</code>')
        out += (f'<tr><td><a href="{esc(entry.get("url", DOCS_URL))}">{esc(branch)}</a>'
                f'<div class="lbl">{" &middot; ".join(ident)}</div></td>')

        # right column: how that build went, and how long ago it ran
        detail = docs_detail(state)
        seconds = docsdata.total_seconds(entry)
        meta = []
        if detail:
            meta.append(detail)
        elif seconds:
            meta.append(f'<span title="{esc(docsdata.timing(entry))}">{seconds} s</span>')
        if entry.get('built'):
            # labelled: a failure detail can carry an age of its own
            meta.append(f'built {time_tag(entry["built"])}')
        out += (f'<td class="text-end">{status_chip(state["status"])}'
                f'<div class="lbl">{" &middot; ".join(meta)}</div></td></tr>')

        if entry.get('error'):
            read = time_tag(entry.get('checked'))
            when = f' (last read {read})' if read else ''
            notes.append(f'{esc(branch)}: status file unreachable{when}')
    out += '</tbody></table>'

    # the spellchecker runs with the manual but says nothing about the build
    # itself, so its findings are a line of their own rather than a verdict
    flagged = []
    for entry in docs.get('branches', []):
        if docsdata.spelling_ran(entry):
            count = docsdata.spelling_count(entry)
            text = f'{count} flagged word{"" if count == 1 else "s"}'
            # a clean run is worth saying; a page listing nothing is not
            if docsdata.spelling_lines(entry):
                text = f'<a href="spelling.html">{text}</a>'
            flagged.append(f'{text} in {esc(entry.get("branch", "?"))}')
    if flagged:
        out += (f'<div class="small mb-1">spellchecker: '
                f'{" &middot; ".join(flagged)}</div>')

    fetched = time_tag(docs.get('fetched'))
    if fetched:
        notes.append(f'checked {fetched}')
    if notes:
        out += (f'<div class="text-body-secondary small">'
                f'{" &middot; ".join(notes)}</div>')
    return out + '</div></div></div>'

duration_text = nightlydata.duration_text

def nightly_strip(builds, task, label, width=234, strip=14):
    '''one task of the nightly package builds over the last TREND_RUNS builds:
       a bar per build as tall as the time it took, against the longest of
       them, since the tasks take anything from seconds to more than an hour.
       a task that failed usually stopped early, so its time says nothing and
       a short bar would hide the failure: it fills the strip.  the bars keep
       their pitch while the archive fills, with the newest build at the right
       edge, as in history_bars()'''
    barw = width // TREND_RUNS
    first = TREND_RUNS - len(builds)
    top = max(max(nightlydata.seconds(build, task) for build in builds), 1)
    svg = (f'<svg class="trend" width="100%" height="{strip}" '
           f'viewBox="0 0 {width} {strip}" preserveAspectRatio="none" role="img" '
           f'aria-label="{esc(label)}, outcome and time of the last {len(builds)} builds">')
    for i, build in enumerate(builds):
        if task not in (build.get('tasks') or {}):
            continue
        seconds = nightlydata.seconds(build, task)
        passed = nightlydata.passed(build, task)
        barh = max(seconds / top * (strip - 1), 1) if passed else strip - 1
        svg += (f'<g><title>{esc(build.get("folder", ""))}: {esc(label)}'
                f' {"passed" if passed else "failed"} after {duration_text(seconds)}'
                f'</title><rect class="st-{"passed" if passed else "failed"}"'
                f' x="{(first + i) * barw}" y="{strip - 1 - barh:.2f}"'
                f' width="{barw - 2}" height="{barh:.2f}"/></g>')
    return svg + f'<line x1="0" y1="{strip - 0.5}" x2="{width}" y2="{strip - 0.5}"/></svg>'

def nightly_card(builds, overdue):
    '''dashboard card with the nightly package builds: how the newest one went,
       and each of its tasks over the last TREND_RUNS builds.  a night without
       a build has nothing to show, since develop did not change, and is not
       in the archive at all'''
    latest = builds[-1]
    url = latest.get('url', NIGHTLY_URL)
    tasks = latest.get('tasks') or {}
    failed = sum(1 for task in tasks if not nightlydata.passed(latest, task))
    out = '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
    out += (f'<h3 class="h6 card-title"><a href="{esc(url)}">Nightly package builds</a>'
            f'{overdue_mark(overdue, NIGHTLY_SUITE)}</h3>')
    out += '<div class="d-flex flex-wrap gap-3 my-2">'
    for label, num, cls in (('Tasks', len(tasks), ''),
                            ('Passed', len(tasks) - failed, 'st-passed'),
                            ('Failed', failed, 'st-failed'),
                            ('Time', duration_text(nightlydata.total_seconds(latest)), '')):
        out += (f'<div class="tile {cls}"><div class="num">{esc(num)}</div>'
                f'<div class="lbl">{label}</div></div>')
    out += '</div><div class="perf">'
    labels = {key: (label, detail) for key, label, detail in nightlydata.TASKS}
    for task in nightlydata.task_order([latest]):
        label, detail = labels.get(task, (task, ''))
        out += f'<div class="lbl" title="{esc(detail)}">{esc(label)}</div>'
        out += nightly_strip(builds, task, label)
        seconds = nightlydata.seconds(latest, task)
        status = 'passed' if nightlydata.passed(latest, task) else 'failed'
        out += (f'<div class="lbl n" title="{esc(LABELS[status])}, {seconds} s">'
                f'{duration_text(seconds)} <span class="status st-{status}">'
                f'<span class="ico">{ICONS[status]}</span></span></div>')
    out += '</div>'
    out += (f'<div class="text-body-secondary small mt-1">time per task, each to its'
            f' longest, last {len(builds)} build(s)</div>')
    folder = latest.get('folder', '')
    out += (f'<div class="mt-2 small"><a href="{esc(url)}{esc(folder)}/">'
            f'Packages of {esc(folder)}</a></div>')
    out += (f'<div title="LAMMPS version: {esc(latest.get("version", ""))}">'
            + card_footer(latest.get('branch', ''), latest.get('commit', ''),
                          utc_stamp(latest.get('date', '')),
                          overdue['suites'].get(NIGHTLY_SUITE, ''))
            + '</div>')
    return out + '</div></div></div>'

SPELLING_LIMIT = 1000

def spelling_source(entry, item):
    '''link to the flagged line in the documentation source on GitHub; the
       paths the checker prints are relative to the doc directory'''
    if not item['file']:
        return ''
    where = f'{item["file"]}:{item["line"]}'
    ref = entry.get('commit') or entry.get('branch') or CI_BRANCH
    url = (f'https://github.com/{CI_REPO}/blob/{esc(str(ref))}/doc/'
           f'{esc(item["file"])}#L{item["line"]}')
    return f'<a href="{url}"><code>{esc(where)}</code></a>'

def mark_word(context, word):
    '''the context with the flagged word picked out.  both sides are escaped
       before the substitution, so the markup cannot come from the data; the
       word is matched on its own, or a short one lights up half the line
       (the "es" of "address(es)")'''
    text = esc(context)
    target = esc(word)
    if not target:
        return text
    return re.sub(r'(?<![\w-])' + re.escape(target) + r'(?![\w-])',
                  f'<mark>{target}</mark>', text)

def build_spelling_page(outdir, docs):
    '''page listing the words the spellchecker flagged in the documentation
       sources, one section per manual variant that runs it (in practice only
       the development version).  returns the number of words per branch, or
       an empty dict when no manual reported any'''
    entries = [entry for entry in docs.get('branches', [])
               if docsdata.spelling_lines(entry)]
    if not entries:
        return {}

    body = ('<p>The automated manual build runs the spellchecker over the'
            ' documentation sources and records every word it does not know.'
            ' Not all of them are misspellings: technical terms, author names,'
            ' and syntax the checker cannot recognize are collected in'
            f' <a href="https://github.com/{CI_REPO}/blob/{CI_BRANCH}/doc/utils/'
            'sphinx-config/false_positives.txt"><code>doc/utils/sphinx-config/'
            'false_positives.txt</code></a> and belong there rather than in the'
            ' text. A genuine typo is fixed in the <code>.rst</code> source'
            ' itself. Both are reproduced locally with <code>make spelling</code>'
            ' in the <code>doc</code> directory.</p>')

    counts = {}
    for entry in entries:
        branch = entry.get('branch', '?')
        items = docsdata.spelling_items(entry)
        counts[branch] = docsdata.spelling_count(entry)

        ident = ' &middot; '.join(f'<code>{esc(part)}</code>'
                                  for part in docsdata.documents(entry))
        body += (f'<h2 class="h5 mt-4"><a href="{esc(entry.get("url", DOCS_URL))}">'
                 f'{esc(branch)}</a> manual</h2>')
        if ident or entry.get('built'):
            built = f' &middot; built {time_tag(entry["built"])}' if entry.get('built') else ''
            body += f'<div class="lbl mb-2">{ident}{built}</div>'

        words = {}
        for item in items:
            words[item['word']] = words.get(item['word'], 0) + 1
        files = {item['file'] for item in items if item['file']}
        for label, num in (('Flagged words', counts[branch]),
                           ('Distinct words', len(words)),
                           ('Files', len(files))):
            body += ('<div class="tile d-inline-block me-4">'
                     f'<div class="num">{num}</div>'
                     f'<div class="lbl">{esc(label)}</div></div>')

        # a word flagged over and over is either a habit worth correcting
        # everywhere at once or a false positive worth declaring as one
        repeats = sorted(((num, word) for word, num in words.items() if num > 1),
                         key=lambda pair: (-pair[0], pair[1].lower()))
        if repeats:
            body += ('<div class="mt-3">Flagged more than once: '
                     + ', '.join(f'<code>{esc(word)}</code>&nbsp;&times;{num}'
                                 for num, word in repeats) + '</div>')

        body += ('<div class="table-responsive mt-3"><table class="table table-sm '
                 'table-striped align-middle spell"><thead><tr><th>Word</th>'
                 '<th>Source</th><th>Context</th></tr></thead><tbody>')
        for item in sorted(items, key=lambda i: (i['file'], i['line']))[:SPELLING_LIMIT]:
            body += (f'<tr><td><code>{esc(item["word"])}</code></td>'
                     f'<td class="src">{spelling_source(entry, item)}</td>'
                     f'<td class="ctx">{mark_word(item["context"], item["word"])}</td></tr>')
        body += '</tbody></table></div>'
        if len(items) > SPELLING_LIMIT:
            body += (f'<p class="text-body-secondary small">... and'
                     f' {len(items) - SPELLING_LIMIT} more</p>')

    with open(os.path.join(outdir, 'spelling.html'), 'w') as f:
        f.write(page('Documentation spellchecker', body))
    return counts

# the counts tools/fetch_team.py collects, in the order they are shown, with
# the wording the GitHub interface uses for each of them
TEAM_METRICS = (
    ('commits', 'commits'),
    ('prs', 'PRs opened'),
    ('issues', 'issues opened'),
    ('reviews', 'reviews'),
    ('approvals', 'approvals'),
    ('merges', 'PRs merged'),
    ('comments', 'comments'),
)

def spark_line(values, months, label):
    '''one small line chart of a monthly count.  every chart is scaled to its
       own peak: the counts range from a handful of issues to hundreds of
       commits, and on a shared scale everything but the commits would be a
       flat line along the bottom.  what the shapes therefore say is how a
       number moved, not how it compares to the one beside it - the sum and
       the peak are printed next to the chart to carry that'''
    width, height, pad = 152, 40, 5
    base = height - pad
    top = max(max(values), 1)
    step = (width - 2 * pad) / max(len(values) - 1, 1)
    # half the spacing, so that neighbouring targets meet but never overlap,
    # and never so large that a chart of few months becomes one wide target
    hit = min(step / 2, 6.0)
    points = [(pad + i * step, base - (value / top) * (height - 2 * pad))
              for i, value in enumerate(values)]
    svg = (f'<svg class="spark" width="100%" height="{height}" '
           f'viewBox="0 0 {width} {height}" role="img" '
           f'aria-label="{esc(label)} per month">')
    svg += f'<line class="base" x1="0" y1="{base}" x2="{width}" y2="{base}"/>'
    svg += ('<polyline class="ln" points="'
            + ' '.join(f'{x:.1f},{y:.1f}' for x, y in points) + '"/>')
    for i, (x, y) in enumerate(points):
        # the last month has not finished, so its point is left open
        opened = ' class="open"' if i == len(points) - 1 else ''
        svg += f'<circle{opened} cx="{x:.1f}" cy="{y:.1f}" r="2.2"/>'
    # the tooltip hangs off an invisible disc around each point rather than
    # off the point itself: a dot big enough to be an easy target with the
    # mouse would be a chart of dots rather than a line.  drawn last, so they
    # sit on top of the line and take the hover wherever they overlap it, and
    # kept just inside half the spacing so that two never compete for it
    for (x, y), value, month in zip(points, values, months):
        svg += (f'<circle class="hit" cx="{x:.1f}" cy="{y:.1f}" r="{hit:.1f}">'
                f'<title>{esc(month)}: {value} {esc(label)}</title></circle>')
    return svg + '</svg>'

def build_team_page(outdir, team):
    '''page with the monthly GitHub activity of the core developers: a table
       of the sums over the last twelve completed months, and below it one
       chart per member and count.  returns the number of members reported'''
    months = team.get('months', [])
    members = team.get('members', [])
    if not months or not members:
        return 0

    # the month the site is built in has not finished, so it is drawn but
    # left out of the sums; a partial month next to twelve whole ones would
    # read as a drop in activity that has not happened
    whole = len(months) - 1
    if whole < 1:
        return 0
    span = f'{months[0]} to {months[whole - 1]}'

    def series(counts, key):
        '''one count of one member, as one value per month.  a file written by
           another version of the collector can carry a series that does not
           line up with the months; it is padded and trimmed to fit rather
           than refused, so that one odd entry cannot take the page down'''
        values = [int(value) for value in (counts.get(key) or [])][:len(months)]
        return values + [0] * (len(months) - len(values))

    def total(counts, key):
        '''the sum over the completed months, which is what the table reports'''
        return sum(series(counts, key)[:whole])

    repo = team.get('repo', f'{CI_REPO}')
    body = ('<p>This page shows the GitHub activity of the members of the LAMMPS '
            f'<a href="{esc(team.get("url", ""))}"><code>{esc(team.get("team", "core"))}</code>'
            f'</a> developer team in <a href="https://github.com/{esc(repo)}">{esc(repo)}</a>, by'
            ' calendar month.</p>')
    body += ('<ul class="small text-body-secondary"><li><b>commits</b> is counting'
             f' commits in the <code>{esc(team.get("branch", "develop"))}</code>'
             ' branch and count for whoever <b>wrote</b> them, not for whoever merged'
             ' them.</li>'
             '<li><b>PRs merged</b> is the opposite: it counts the pull requests'
             ' a member <b>merged</b>, whoever wrote them.</li>'
             '<li><b>reviews</b> counts every review submitted.</li>'
             '<li><b>approvals</b> counts reviews that approved a pull request.</li>'
             '<li><b>comments</b> counts conversation comments on issues and pull'
             ' requests together with inline comments on a diff.</li>'
             '</ul>')

    order = sorted(members, key=lambda m: (-total(m.get('counts', {}), 'commits'),
                                           m.get('login', '').lower()))

    body += f'<h2 class="h5 mt-4">Twelve month summary &middot; {esc(span)}</h2>'
    body += ('<div class="table-responsive"><table class="table table-sm '
             'table-striped table-hover align-middle team"><thead><tr>'
             '<th>Member</th>')
    for _, label in TEAM_METRICS:
        body += f'<th class="n">{esc(label)}</th>'
    body += '</tr></thead><tbody>'
    for member in order:
        counts = member.get('counts', {})
        name = member.get('name', '')
        body += (f'<tr><td><a href="{esc(member.get("url", ""))}">'
                 f'{esc(member.get("login", "?"))}</a>'
                 + (f' <span class="text-body-secondary">{esc(name)}</span>'
                    if name else '') + '</td>')
        for key, _ in TEAM_METRICS:
            body += f'<td class="n">{total(counts, key)}</td>'
        body += '</tr>'
    body += '</tbody><tfoot><tr><td>Core team</td>'
    for key, _ in TEAM_METRICS:
        body += (f'<td class="n">'
                 f'{sum(total(m.get("counts", {}), key) for m in members)}</td>')
    body += '</tr><tr><td>Repository, all contributors</td>'
    for key, _ in TEAM_METRICS:
        # the reviews are collected one member at a time, from the
        # contributions of that member, so there is no repository-wide number
        # to put beside them; a blank says so rather than a misleading zero
        body += (f'<td class="n">{total(team.get("totals", {}), key)}</td>'
                 if team.get('totals', {}).get(key)
                 else '<td class="n">&mdash;</td>')
    body += '</tr></tfoot></table></div>'

    body += '<h2 class="h5 mt-4">Monthly activity</h2>'
    body += (f'<p class="text-body-secondary small">{esc(months[0])} to'
             f' {esc(months[-1])}, oldest on the left. Every chart is scaled to'
             ' its own peak; the last point is the month still running and is'
             ' drawn hollow. Hover a point for its month and value.</p>')
    for member in order:
        counts = member.get('counts', {})
        name = member.get('name', '')
        body += '<div class="card mb-3"><div class="card-body">'
        body += '<div class="team-head d-flex align-items-center gap-2 mb-3">'
        if member.get('avatar'):
            # the avatars are served at 460 px unless a size is asked for
            avatar = member['avatar']
            avatar += ('&' if '?' in avatar else '?') + 's=64'
            body += (f'<img src="{esc(avatar)}" width="32" height="32" alt=""'
                     ' loading="lazy">')
        body += (f'<div><a href="{esc(member.get("url", ""))}"><b>'
                 f'{esc(member.get("login", "?"))}</b></a>'
                 + (f' <span class="text-body-secondary">{esc(name)}</span>'
                    if name else '') + '</div></div>')
        body += '<div class="teamgrid">'
        for key, label in TEAM_METRICS:
            values = series(counts, key)
            # the peak is looked for in the completed months only, so that a
            # month still filling up cannot be reported as one
            peak = max(values[:whole])
            when = months[values.index(peak)] if peak else ''
            body += (f'<div><div class="num">{total(counts, key)}</div>'
                     f'<div class="lbl">{esc(label)}</div>'
                     + spark_line(values, months, label)
                     + '<div class="lbl">'
                     + (f'peak {peak} in {esc(when)}' if peak else 'none')
                     + '</div></div>')
        body += '</div></div></div>'

    collected = time_tag(team.get('fetched', ''))
    if collected:
        body += (f'<p class="text-body-secondary small">Collected {collected}'
                 ' from the GitHub API.</p>')

    with open(os.path.join(outdir, 'team.html'), 'w') as f:
        f.write(page('Core developer activity', body))
    return len(members)

# ------------------------------------------------- interpreting a result

def listing_html(items, limit=50):
    '''a capped list of test names, each with a line of detail; the groups
       run to the hundreds and the point is to read the kind, not every
       member of it'''
    out = '<ul class="listing">'
    for key, detail in items[:limit]:
        out += f'<li><code>{esc(key)}</code>'
        if detail:
            out += f'<div class="lbl">{esc(detail)}</div>'
        out += '</li>'
    if len(items) > limit:
        out += f'<li class="text-body-secondary">... and {len(items) - limit} more</li>'
    return out + '</ul>'

def attention_section(run):
    '''the work list against the examples tree: what a developer has to fix
       in the inputs themselves, grouped by kind'''
    groups = rundata.attention_groups(run)
    if not groups:
        return ''
    total = len({key for keys in groups.values() for key in keys})
    body = (f'<h2 class="h5 mt-4">Needs a fix in the examples tree ({total})</h2>'
            '<p class="text-body-secondary small">Problems with the input scripts'
            ' rather than with the code. These stay until somebody edits the example,'
            ' and they are reported independently of the verdict, so a test that'
            ' passes can carry one.</p>')
    for kind, keys in groups.items():
        items = [(key, run['tests'][key].get('attention', '')) for key in keys]
        body += (f'<details class="mb-2"><summary>{esc(kind)} ({len(keys)})</summary>'
                 f'{listing_html(items)}</details>')
    return body

def divergence_detail(entry):
    '''how a failing test deviates from its reference log, in words'''
    if entry.get('diverged_row') == 0:
        return 'differs in the very first thermo output'
    at, row = entry.get('diverged_at'), entry.get('diverged_row')
    if at is None:
        return f'differs at output row {row}; no step column to say when'
    text = f'differs from step {at} on (output row {row})'
    if rundata.sparse_thermo(entry):
        text += ', but the thermo output is too sparse to tell when it started'
    return text

# the divergence classes, in the order they are worth reading, with the
# heading each gets and whether it starts folded away
DIVERGENCE_SECTIONS = (
    ('setup', 'Differs before the trajectory can diverge', False),
    ('early', 'Differs within the first 200 steps', False),
    ('late', 'Differs after 200 to 1000 steps', True),
    ('chaotic', 'Differs only after 1000 steps, consistent with chaos', True),
    ('nosteps', 'No step column in the thermo output', True),
)

def divergence_sections(run):
    '''the failures a developer should look at, sorted by how early the run
       deviates from its reference log.  tests that carry an "attention"
       field are left out: the input cannot match its reference there, which
       explains an early deviation on its own'''
    buckets = {}
    for key, entry in run.get('tests', {}).items():
        if rundata.status_of(entry) not in rundata.BAD or entry.get('attention'):
            continue
        kind = rundata.divergence(entry)
        if kind:
            buckets.setdefault(kind, []).append(key)
    if not buckets:
        return ''
    urgent = len(buckets.get('setup', [])) + len(buckets.get('early', []))
    body = (f'<h2 class="h5 mt-4">Worth investigating ({urgent})</h2>'
            '<p class="text-body-secondary small">A classical MD trajectory is chaotic,'
            ' so a difference that appears late says nothing about the code, while one'
            ' that is there in the first thermo output cannot be rounding. Inputs that'
            ' cannot match their reference log file are listed above instead.</p>')
    for kind, heading, folded in DIVERGENCE_SECTIONS:
        keys = sorted(buckets.get(kind, []))
        if not keys:
            continue
        items = [(key, divergence_detail(run['tests'][key])) for key in keys]
        summary = f'{heading} ({len(keys)})'
        if folded:
            body += (f'<details class="mb-2"><summary>{esc(summary)}</summary>'
                     f'{listing_html(items)}</details>')
        else:
            body += f'<h3 class="h6 mt-3">{esc(summary)}</h3>{listing_html(items)}'
    return body

# what each group of the "not really tested" section holds, by status
NOT_TESTED_HEADINGS = {
    'runtest': 'Ran to completion, but nothing could be checked',
    'skipped': 'Not run at all',
    'error': 'Could not run for a reason outside the code',
}

def not_tested_section(run):
    '''the statuses that are not verdicts, counted per kind and grouped by
       what the harness made of them: each kind means a different piece of
       work, and folding them all into "skipped" hides that.  the runs that
       completed without a check come first - they are the bulk of it, and
       the ones a reference log file would turn into verdicts'''
    groups = rundata.not_tested_groups(run)
    if not groups:
        return ''
    total = sum(sum(group.values()) for group in groups.values())
    body = f'<h2 class="h5 mt-4">Not really tested ({total})</h2>'
    if 'runtest' in groups:
        body += f'<p class="text-body-secondary small">{esc(RUNTEST_NOTE)}</p>'
    for status, group in groups.items():
        heading = NOT_TESTED_HEADINGS.get(status, status)
        body += (f'<h3 class="h6 mt-3">{status_chip(status)} &ndash; {esc(heading)}'
                 f' ({sum(group.values())})</h3>'
                 '<table class="table table-sm w-auto"><tbody>')
        for kind, num in group.items():
            body += f'<tr><td class="n pe-3">{num}</td><td>{esc(kind)}</td></tr>'
        body += '</tbody></table>'
    return body

# ---------------------------------------------------------------- pages

def build_run_page(datadir, outdir, suite, runs, runid, compare_sha=''):
    run = rundata.load_run(datadir, suite, runid)
    meta = run['metadata']
    counts = rundata.counts(run)
    tests = run['tests']

    # what this configuration runs, and where the same inputs in the other
    # configurations are: the dashboard cards have room for neither.  the
    # comparison covers one commit ("compare_sha"), so only the runs of that
    # commit link to it - it says nothing about an older run
    overview = []
    detail = rundata.config_detail(suite)
    if detail:
        overview.append(f'Configuration: {esc(detail)}')
    if compare_sha and meta.get('sha') == compare_sha:
        overview.append('<a href="../../compare.html">compared with the other'
                        ' configurations at this commit</a>')
    body = (f'<p class="text-body-secondary">{" &middot; ".join(overview)}</p>'
            if overview else '')
    body += tiles_html(counts)
    if counts.get('timeout'):
        body += (f'<p class="text-body-secondary small">{counts["timeout"]} test(s)'
                 f' hit the time limit of the test harness'
                 f' ({esc(limits_note(rundata.time_limits(run)))}) and are counted'
                 f' apart from the errors: whether they expire depends on the'
                 f' limit in force and on the load of the machine.</p>')
    if counts.get('runtest'):
        body += (f'<p class="text-body-secondary small">{counts["runtest"]} test(s)'
                 f' are runtests. {esc(RUNTEST_NOTE)} What each of them lacks is'
                 f' counted under <em>not really tested</em> below.</p>')

    # metadata table
    body += '<table class="table table-sm table-borderless w-auto small text-body-secondary mb-4"><tbody>'
    for key in ('title', 'sha', 'branch', 'version', 'generated',
                'run_url', 'source_url'):
        if meta.get(key):
            value = esc(meta[key])
            if key.endswith('url'):
                value = f'<a href="{value}">{value}</a>'
            body += f'<tr><td class="pe-3">{esc(key)}</td><td>{value}</td></tr>'
    for key, value in meta.get('properties', {}).items():
        body += f'<tr><td class="pe-3">{esc(key)}</td><td>{esc(value)}</td></tr>'
    body += '</tbody></table>'

    # comparison with the previous run
    idx = runs.index(runid)
    if idx > 0:
        previous = rundata.load_run(datadir, suite, runs[idx - 1])
        # older runs, newest first, read only as far as the comparison needs
        # them to find a verdict for the tests that timed out in "previous"
        earlier = (rundata.load_run(datadir, suite, older)
                   for older in reversed(runs[:idx - 1]))
        diff = rundata.compare_runs(previous, run, earlier)
        body += f'<h2 class="h5 mt-4">Changes vs {esc(runs[idx - 1])}</h2>'
        body += f'<p>{diff_summary_html(diff)}</p>'
        for key, label in (('new_failures', 'New failures'), ('fixed', 'Fixed'),
                           ('new_timeouts', 'Newly out of time'),
                           ('new_tests', 'New tests'), ('removed_tests', 'Removed tests')):
            if diff[key]:
                items = ''.join(f'<li><code>{esc(t)}</code></li>' for t in diff[key][:50])
                more = (f'<li>... and {len(diff[key]) - 50} more</li>'
                        if len(diff[key]) > 50 else '')
                body += (f'<h3 class="h6">{label} ({len(diff[key])})</h3>'
                         f'<ul>{items}{more}</ul>')

    # what the results mean: the work list against the examples tree first,
    # since an input that cannot match its reference explains its own failure
    body += attention_section(run)
    body += divergence_sections(run)
    body += not_tested_section(run)

    # last-ok information for currently broken tests
    broken = sorted(k for k, v in tests.items()
                    if rundata.status_of(v) in rundata.BAD)
    lastok = {}
    if broken and idx > 0:
        for test in broken:
            lastok[test] = rundata.last_ok_run(datadir, suite, runs[:idx + 1], test)

    # the full result table with filters
    body += '<h2 class="h5 mt-4">All tests</h2>'
    body += '''<div class="d-flex flex-wrap gap-2 align-items-center my-3">
<div class="btn-group btn-group-sm" role="group" aria-label="Status filter">
<button type="button" class="btn btn-outline-primary active" data-filter="all">All</button>
<button type="button" class="btn btn-outline-primary" data-filter="failed">Failed</button>
<button type="button" class="btn btn-outline-primary" data-filter="error">Errors</button>
<button type="button" class="btn btn-outline-primary" data-filter="timeout">Timeouts</button>
<button type="button" class="btn btn-outline-primary" data-filter="runtest">Runtest</button>
<button type="button" class="btn btn-outline-primary" data-filter="skipped">Skipped</button>
<button type="button" class="btn btn-outline-primary" data-filter="passed">Passed</button>
</div>
<input type="search" id="q" class="form-control form-control-sm w-auto"
       placeholder="filter by name ...">
</div>'''
    body += ('<div class="table-responsive"><table id="results" '
             'class="table table-striped table-hover align-middle">'
             '<thead><tr><th>Status</th><th>Test</th>'
             '<th class="n">Time (s)</th><th>Details</th></tr></thead><tbody>')
    for key in sorted(tests):
        entry = tests[key]
        status = rundata.status_of(entry)
        details = esc(entry['message'])
        if status in rundata.BAD and rundata.divergence(entry):
            details += (f'<div class="lbl">{esc(divergence_detail(entry))}</div>')
        if entry.get('attention'):
            details += f'<div class="attn">{esc(entry["attention"])}</div>'
        if key in lastok and lastok[key]:
            details += (f' <span class="text-body-secondary">'
                        f'(last OK: {esc(lastok[key])})</span>')
        body += (f'<tr data-status="{esc(status)}">'
                 f'<td>{status_chip(status)}</td>'
                 f'<td><code>{esc(key)}</code></td>'
                 f'<td class="n">{entry["time"]:.1f}</td>'
                 f'<td><div class="msg">{details}</div></td></tr>')
    body += '</tbody></table></div>'
    body += '''<script>
(function() {
  var current = 'all';
  var buttons = document.querySelectorAll('[data-filter]');
  var query = document.getElementById('q');
  function apply() {
    var text = query.value.toLowerCase();
    document.querySelectorAll('#results tbody tr').forEach(function(row) {
      var okStatus = (current === 'all') || (row.dataset.status === current);
      var okText = !text || row.textContent.toLowerCase().indexOf(text) >= 0;
      row.classList.toggle('hidden', !(okStatus && okText));
    });
  }
  buttons.forEach(function(btn) {
    btn.addEventListener('click', function() {
      buttons.forEach(function(other) { other.classList.remove('active'); });
      btn.classList.add('active');
      current = btn.dataset.filter;
      apply();
    });
  });
  query.addEventListener('input', apply);
})();
</script>'''

    outfile = os.path.join(outdir, 'runs', suite_slug(suite), runid + '.html')
    os.makedirs(os.path.dirname(outfile), exist_ok=True)
    emdash = '\u2014'
    with open(outfile, 'w') as f:
        f.write(page(f'{suite_title(suite)} {emdash} {runid}', body, root='../../'))

def run_link(suite, runid):
    return f'runs/{suite_slug(suite)}/{runid}.html'

def same_commit(latest):
    '''the largest set of configurations whose latest run is of one commit
       ("latest" maps a configuration to its (runid, run)); comparing runs of
       different commits would report the changes between them as
       disagreements. ties go to the newest set'''
    by_sha = {}
    for name, (runid, run) in latest.items():
        by_sha.setdefault(run['metadata'].get('sha', ''), {})[name] = (runid, run)
    if not by_sha:
        return '', {}
    sha = max(by_sha, key=lambda s: (len(by_sha[s]),
                                     max(runid for runid, _ in by_sha[s].values())))
    return sha, by_sha[sha]

def build_compare_page(outdir, sha, configs):
    '''compare the configurations of the full regression suite at one commit;
       returns what the dashboard needs to link to the page'''
    names = sorted(configs, key=rundata.config_sort_key)
    runs = {name: configs[name][1] for name in names}
    tests = {name: runs[name].get('tests', {}) for name in names}
    comparable, differing = rundata.compare_configs(runs)

    body = ('<p>The same input decks, run in different configurations at commit '
            f'<code>{esc(sha[:10])}</code>. A test counts here only where every'
            ' configuration reaches a verdict on it: an input that needs a fix in the'
            ' examples tree cannot match its reference log file for a reason of its'
            ' own - most of them because that log was written with a different number'
            ' of MPI processes - and an input that ran out of time has no verdict at'
            ' all. Both are left out, or they bury everything else.</p>')
    for label, num in (('Configurations', len(names)), ('Comparable', len(comparable)),
                       ('Disagreeing', len(differing))):
        body += ('<div class="tile d-inline-block me-4">'
                 f'<div class="num">{num}</div><div class="lbl">{esc(label)}</div></div>')

    # what each configuration brings, and how much of it cannot be compared
    body += ('<table class="table table-sm w-auto mt-3"><thead><tr>'
             '<th>Configuration</th><th>Runs on</th>'
             '<th class="n">Tests</th><th class="n">Needs a fix</th>'
             '<th class="n">Timeouts</th><th>Run</th></tr></thead><tbody>')
    for name in names:
        runid, run = configs[name]
        counts = rundata.counts(run)
        attention = sum(1 for entry in tests[name].values() if entry.get('attention'))
        body += (f'<tr><td><a href="{run_link("full-regression/" + name, runid)}">'
                 f'{esc(name)}</a></td>'
                 f'<td>{esc(rundata.config_detail("full-regression/" + name))}</td>'
                 f'<td class="n">{counts["tests"]}</td>'
                 f'<td class="n">{attention}</td>'
                 f'<td class="n">{counts["timeout"]}</td>'
                 f'<td class="lbl">{esc(runid)}</td></tr>')
    body += '</tbody></table>'

    if len(names) > 2:
        body += '<h2 class="h5 mt-4">How the configurations differ pairwise</h2>'
        body += ('<table class="table table-sm w-auto"><tbody>')
        for i, first in enumerate(names):
            for second in names[i + 1:]:
                num = sum(1 for key in comparable
                          if rundata.status_of(tests[first][key])
                          != rundata.status_of(tests[second][key]))
                body += (f'<tr><td class="n pe-3">{num}</td>'
                         f'<td>{esc(first)} vs {esc(second)}</td></tr>')
        body += '</tbody></table>'

    body += f'<h2 class="h5 mt-4">Tests that do not agree ({len(differing)})</h2>'
    if differing:
        body += ('<div class="table-responsive"><table class="table table-sm '
                 'table-striped align-middle"><thead><tr><th>Test</th>'
                 + ''.join(f'<th>{esc(name)}</th>' for name in names)
                 + '</tr></thead><tbody>')
        for key in differing[:300]:
            body += f'<tr><td><code>{esc(key)}</code></td>'
            for name in names:
                body += f'<td>{status_chip(rundata.status_of(tests[name][key]))}</td>'
            body += '</tr>'
        body += '</tbody></table></div>'
        if len(differing) > 300:
            body += (f'<p class="text-body-secondary small">... and'
                     f' {len(differing) - 300} more</p>')
    else:
        body += '<p>None: every comparable test agrees across the configurations.</p>'

    with open(os.path.join(outdir, 'compare.html'), 'w') as f:
        f.write(page('Configuration comparison', body))
    return {'sha': sha, 'comparable': len(comparable), 'differing': len(differing),
            'configs': names}

# the time ranges the trends page offers, as (key, button wording, days);
# 0 days means the whole archive.  the suites publish at most one run a
# day, so the days of a range are also the bar slots its chart reserves,
# which keeps the bar pitch steady while the archive fills into it
TREND_RANGES = (('2w', '2 weeks', 14), ('3m', '3 months', 91),
                ('1y', '1 year', 365), ('all', 'all data', 0))

# the trends charts are drawn in the browser from the counts embedded in
# the page: the range switch then needs no rebuild and no copy of the
# markup per range, and the page keeps its whole history even after the
# per-run archive is pruned down to these counts one day.  the drawing
# mirrors history_bars(); the placeholders are filled in from the same
# constants that function reads, so the two cannot drift apart
TRENDS_JS = '''
(function () {
  var data = JSON.parse(document.getElementById('trend-data').textContent);
  var ranges = __RANGES__;      // range key -> days, 0 = whole archive
  var segments = __SEGMENTS__;  // (status, wording), stacked bottom up
  var minslots = __MINSLOTS__;  // pitch of "all data" while the archive is short
  var current = '3m';
  try { current = localStorage.getItem('trend-range') || current; } catch (e) {}
  if (!(current in ranges)) current = '3m';
  var SVG = 'http://www.w3.org/2000/svg';

  function el(name, attrs, parent) {
    var node = document.createElementNS(SVG, name);
    for (var key in attrs) node.setAttribute(key, attrs[key]);
    parent.appendChild(node);
    return node;
  }

  function cutoff(range) {
    var days = ranges[range];
    if (!days) return '';
    // the run stamps are "YYYY-MM-DD hh:mm" in UTC, so the cutoff can be
    // written the same way and compared as text
    return new Date(Date.now() - days * 86400000)
      .toISOString().slice(0, 16).replace('T', ' ');
  }

  function total(run) {
    var sum = 0;
    for (var i = 0; i < segments.length; i++) sum += run[2 + i];
    return sum;
  }

  function detail(run) {
    var parts = [];
    for (var i = 0; i < segments.length; i++)
      if (run[2 + i]) parts.push(run[2 + i] + ' ' + segments[i][1]);
    return parts.join(', ');
  }

  function draw(box, runs) {
    box.textContent = '';
    if (!runs.length) return;
    // drawn at the width the page gives the chart, and redrawn when that
    // changes: stretching a fixed drawing would distort the date labels
    var width = Math.max(box.clientWidth, 300);
    var height = 150, base = height - 18;
    var slots = Math.max(runs.length, ranges[current] || minslots);
    var pitch = width / slots;
    var barw = Math.max(pitch * 0.8, 0.5);
    var top = 1;
    runs.forEach(function (run) { top = Math.max(top, total(run)); });

    var svg = el('svg', {class: 'trend d-block', width: width, height: height,
                         role: 'img',
                         'aria-label': 'test outcomes over the selected range'},
                 box);
    runs.forEach(function (run, i) {
      // the newest run sits at the right edge, like on the dashboard cards
      var x = width - (runs.length - i) * pitch;
      var g = el('g', {}, svg);
      var title = document.createElementNS(SVG, 'title');
      title.textContent = run[0] + ' ' + run[1] + ': ' + total(run) +
                          ' tests (' + detail(run) + ')';
      g.appendChild(title);
      var y = base - 1;
      for (var s = 0; s < segments.length; s++) {
        var num = run[2 + s];
        if (!num) continue;
        // a handful of tests out of a thousand would vanish; a sliver stays
        var barh = Math.max(num / top * (base - 2), 0.75);
        y -= barh;
        el('rect', {class: 'st-' + segments[s][0], x: x.toFixed(2),
                    y: y.toFixed(2), width: barw.toFixed(2),
                    height: barh.toFixed(2)}, g);
      }
    });
    el('line', {x1: 0, y1: base - 0.5, x2: width, y2: base - 0.5}, svg);

    // a few dates along the bottom for orientation, spread over the bars
    // that exist; the tooltips carry the full timestamp of every run
    var span = runs.length * pitch;
    var ticks = Math.min(Math.max(Math.floor(span / 180), 1), runs.length);
    var lastx = -1000;
    for (var t = 0; t < ticks; t++) {
      var i = ticks === 1 ? runs.length - 1
                          : Math.round(t * (runs.length - 1) / (ticks - 1));
      var x = width - (runs.length - i) * pitch + barw / 2;
      if (x - lastx < 70) continue;
      lastx = x;
      var anchor = 'middle';
      if (x > width - 40) anchor = 'end';
      else if (x < 40) anchor = 'start';
      var text = el('text', {x: x.toFixed(1), y: height - 4,
                             'text-anchor': anchor}, svg);
      text.textContent = runs[i][0].slice(0, 10);
    }
  }

  function render() {
    var cut = cutoff(current);
    document.querySelectorAll('[data-trend]').forEach(function (box) {
      var runs = data[box.dataset.trend].filter(function (run) {
        return run[0] >= cut;
      });
      draw(box.querySelector('.chart'), runs);
      box.querySelector('.caption').textContent = runs.length
        ? 'test outcomes, ' + runs.length + ' run(s)'
        : 'no runs in this range';
    });
  }

  document.querySelectorAll('[data-range]').forEach(function (btn) {
    btn.classList.toggle('active', btn.dataset.range === current);
    btn.addEventListener('click', function () {
      document.querySelectorAll('[data-range]').forEach(function (other) {
        other.classList.remove('active');
      });
      btn.classList.add('active');
      current = btn.dataset.range;
      try { localStorage.setItem('trend-range', current); } catch (e) {}
      render();
    });
  });

  var timer = null;
  addEventListener('resize', function () {
    clearTimeout(timer);
    timer = setTimeout(render, 150);
  });
  render();
})();
'''

def build_trends_page(outdir, summary):
    '''page with the outcome history of every suite over a selectable time
       range.  the dashboard cards stop at TREND_RUNS runs; this page draws
       the whole archive, in the browser, from the counts embedded in it.
       returns the number of suites plotted'''
    matrix = [s for s in summary['suites'] if s['suite'].startswith('unit-tests/')]
    regression = [s for s in summary['suites']
                  if not s['suite'].startswith('unit-tests/')]

    body = ('<p>Every archived run of every suite, as the stacked bars of the'
            ' dashboard cards: one bar per run with the newest at the right'
            ' edge, the height of a bar the number of tests of that run, and'
            ' the colors the outcomes. Hover a bar for the run and its counts;'
            ' the name above a chart leads to the latest run of that suite.'
            ' Every chart is scaled to its own largest run.</p>')
    body += ('<div class="btn-group btn-group-sm my-2" role="group" '
             'aria-label="Time range">'
             + ''.join(f'<button type="button" class="btn btn-outline-primary" '
                       f'data-range="{key}">{esc(label)}</button>'
                       for key, label, _ in TREND_RANGES)
             + '</div>')
    body += ('<noscript><p class="text-body-secondary">The charts are drawn in'
             ' the browser and need JavaScript; the dashboard cards show the'
             ' most recent runs without it.</p></noscript>')

    data = []
    for heading, entries, unit in (('Unit tests', matrix, True),
                                   ('Regression tests', regression, False)):
        if not entries:
            continue
        body += f'<h2 class="h5 mt-4">{esc(heading)}</h2>'
        for entry in entries:
            runs = []
            for runid, counts in entry['history']:
                stamp, sha = runid_parts(runid)
                runs.append([stamp, sha]
                            + [counts.get(key, 0) for key, _ in BAR_SEGMENTS])
            name = entry['suite'].split('/', 1)[1] if unit \
                else suite_title(entry['suite'])
            body += (f'<div class="mb-4" data-trend="{len(data)}">'
                     f'<h3 class="h6 mb-1">'
                     f'<a href="{run_link(entry["suite"], entry["latest"])}">'
                     f'{esc(name)}</a></h3>'
                     '<div class="chart"></div>'
                     '<div class="caption text-body-secondary small"></div>'
                     '</div>')
            data.append(runs)

    # "</" must not appear inside a script element, not even inside JSON
    blob = json.dumps(data, separators=(',', ':')).replace('</', '<\\/')
    body += f'<script type="application/json" id="trend-data">{blob}</script>'
    js = (TRENDS_JS
          .replace('__RANGES__',
                   json.dumps({key: days for key, _, days in TREND_RANGES}))
          .replace('__SEGMENTS__', json.dumps(BAR_SEGMENTS))
          .replace('__MINSLOTS__', str(TREND_RUNS)))
    body += f'<script>{js}</script>'

    with open(os.path.join(outdir, 'trends.html'), 'w') as f:
        f.write(page('Test outcome trends', body))
    return len(data)

# ------------------------------------------------------------- performance

# the strips of the performance chart show how far a category is from its
# references within this many percent either way; a larger deviation is
# drawn to the edge of its strip and capped.  a category is the mean of some
# 25 to 70 benchmarks, which moves by 0.05-0.2% from one night to the next,
# and by about 0.3% when one benchmark in 30 changes by 10%
PERF_SCALE = 1.0
# the same for the strips of the single benchmarks on performance.html, whose
# results move by up to a few percent from one night to the next
PERF_ENTRY_SCALE = 10
PERF_API = {'cuda': 'CUDA', 'opencl': 'OpenCL'}
# clicking the head of a column of the tables of performance.html sorts them
# by it, the next click the other way around, and "Benchmark" restores the
# order of the page.  a cell without a number (a failed run) counts as the
# lowest, so that sorting by "% of ref." has what is worth a look first
PERF_SORT_JS = '''
<script>
document.querySelectorAll('.perf-table').forEach(function (table) {
  var body = table.tBodies[0], rows = Array.from(body.rows);
  var heads = Array.from(table.tHead.rows[0].cells);
  heads.forEach(function (head, column) {
    var button = head.querySelector('button');
    if (!button) return;
    button.addEventListener('click', function () {
      var down = head.getAttribute('aria-sort') === 'ascending';
      heads.forEach(function (other) { other.removeAttribute('aria-sort'); });
      var order = rows.slice();
      if (column > 0) {
        var value = function (row) {
          var number = parseFloat(row.cells[column].textContent);
          return isNaN(number) ? -Infinity : number;
        };
        order.sort(function (a, b) {
          var x = value(a), y = value(b);
          return x === y ? 0 : (x < y) === down ? 1 : -1;
        });
        head.setAttribute('aria-sort', down ? 'descending' : 'ascending');
      }
      table.classList.toggle('grouped', column === 0);
      order.forEach(function (row) { body.appendChild(row); });
    });
  });
});
</script>'''

def perf_percent(percent):
    return '&mdash;' if percent is None else f'{percent:.1f}%'

def perf_tooltip(day, scores):
    '''what a stacked bar is made of, for its tooltip'''
    parts = []
    for key, short, _, _ in perfdata.CATEGORIES:
        score = scores.get(key)
        if score and score['percent'] is not None:
            carried = '' if score['fresh'] else ' (no new run)'
            parts.append(f'{short} {score["percent"]:.1f}%{carried}')
    resets = sorted({score['release'] for score in scores.values() if score['reset']},
                    key=perfdata.release_date)
    reset = f'; references reset for LAMMPS {", ".join(resets)}' if resets else ''
    return f'{day}: ' + ', '.join(parts) + reset

def perf_releases(history):
    '''the versions of LAMMPS whose references the nights of "history" are
       measured against, oldest first'''
    return sorted({score['release'] for _, _, scores in history
                   for score in scores.values() if score['release']},
                  key=perfdata.release_date)

def perf_reset_mark(x, barw, height, title):
    '''the night a strip's references were taken anew for a release: its
       results are 100% of them by definition, so instead of a bar it gets a
       dashed line over the height of the strip, which lines up with those
       of the strips below and above it'''
    mid = x + barw / 2
    return (f'<g><title>{esc(title)}</title>'
            f'<rect class="hit" x="{x}" y="0" width="{barw}" height="{height}"/>'
            f'<line class="reset" x1="{mid:.2f}" y1="0" x2="{mid:.2f}" y2="{height}"/></g>')

def perf_chart(history, width=234, stack=60, strip=14):
    '''the performance of the categories over the nights of "history"
       (perfdata.nightly()), as two charts on the same columns.

       above, one stacked bar per night with one segment per category, each
       as tall as the percentage of its references it reached: the height of
       a bar is the performance of all benchmarks together, and how it moves
       over the weeks is the overall trend.  a bar stands on zero, which is
       what makes the heights comparable at all, so it cannot show a change
       of a few percent in one category: that is what the strips below are
       for, one per category, with a bar up from the line of its references
       for a night it ran faster and down for one it ran slower, PERF_SCALE
       percent to the edge.  the strips carry the colors of the segments
       and their names, which makes them the legend of the bars above.

       a machine runs only when the branch it tests has changed, and on the
       other nights the results of its last run stand.  those are drawn faded,
       so that they do not read as a confirmation; a night in which no
       machine ran is not in "history" at all.  the night a category's
       references were reset for a new release has a dashed line in its
       strip instead of a bar.  the bars keep their pitch while the archive
       fills, with the newest night at the right edge, as in
       history_bars()'''
    keys = [key for key, _, _, _ in perfdata.CATEGORIES
            if any(scores.get(key, {}).get('percent') is not None
                   for _, _, scores in history)]
    if not keys:
        return ''
    barw = width // TREND_RUNS
    first = TREND_RUNS - len(history)
    totals = [sum(scores[key]['percent'] for key in keys
                  if scores.get(key, {}).get('percent') is not None)
              for _, _, scores in history]
    top = max(max(totals), 1)
    svg = (f'<svg width="100%" height="{stack}" viewBox="0 0 {width} {stack}" '
           f'preserveAspectRatio="none" role="img" '
           f'aria-label="performance of all categories over the last '
           f'{len(history)} nightly runs">')
    for i, (day, _, scores) in enumerate(history):
        if not totals[i]:
            continue
        svg += f'<g><title>{esc(perf_tooltip(day, scores))}</title>'
        y = stack - 1
        for key in keys:
            score = scores.get(key)
            if not score or score['percent'] is None:
                continue
            barh = score['percent'] / top * (stack - 2)
            y -= barh
            faded = '' if score['fresh'] else ' old'
            svg += (f'<rect class="cat-{key}{faded}" x="{(first + i) * barw}" y="{y:.2f}" '
                    f'width="{barw - 2}" height="{barh:.2f}"/>')
        svg += '</g>'
    svg += f'<line x1="0" y1="{stack - 0.5}" x2="{width}" y2="{stack - 0.5}"/></svg>'
    latest = history[-1][2]
    shown = [latest[key]['percent'] for key in keys
             if latest.get(key, {}).get('percent') is not None]
    # the mean of the categories, which is what the height of the last bar
    # stands for: the geometric mean, as within a category
    overall = perfdata.geometric_mean(shown) if shown else None
    out = (f'<div class="perf"><div class="lbl">all</div>{svg}'
           f'<div class="lbl n">{perf_percent(overall)}</div>')

    mid = strip / 2
    for key, short, title, detail in perfdata.CATEGORIES:
        if key not in keys:
            continue
        svg = (f'<svg width="100%" height="{strip}" viewBox="0 0 {width} {strip}" '
               f'preserveAspectRatio="none" role="img" '
               f'aria-label="{esc(title)}, percent of the references per night">')
        svg += f'<line x1="0" y1="{mid}" x2="{width}" y2="{mid}"/>'
        for i, (day, _, scores) in enumerate(history):
            score = scores.get(key)
            if not score or score['percent'] is None:
                continue
            failed = (f', {score["failed"]} failed' if score['failed'] else '')
            if score['reset']:
                svg += perf_reset_mark(
                    (first + i) * barw, barw - 2, strip,
                    f'{day}: {title} {score["percent"]:.2f}% of the references, reset'
                    f' for LAMMPS {score["release"]} ({score["entries"]} benchmarks{failed})')
                continue
            dev = score['percent'] - 100
            # a night that hit its references exactly would not show at all,
            # which is not the same as not having run
            barh = max(min(abs(dev), PERF_SCALE) / PERF_SCALE * (mid - 0.5), 0.6)
            y = mid - barh if dev > 0 else mid
            faded = '' if score['fresh'] else ' old'
            svg += (f'<g><title>{esc(day)}: {esc(title)} {score["percent"]:.2f}% of'
                    f' the references ({score["entries"]} benchmarks{failed})'
                    f'{"" if score["fresh"] else ", no new run"}</title>'
                    f'<rect class="cat-{key}{faded}" x="{(first + i) * barw}" y="{y:.2f}" '
                    f'width="{barw - 2}" height="{barh:.2f}"/>')
            if abs(dev) > PERF_SCALE:
                cap = 0 if dev > 0 else strip - 1
                svg += (f'<rect class="cap" x="{(first + i) * barw}" y="{cap}" '
                        f'width="{barw - 2}" height="1"/>')
            svg += '</g>'
        svg += '</svg>'
        score = latest.get(key, {})
        out += (f'<div class="lbl" title="{esc(title)}: {esc(detail)}">'
                f'<span class="sw cat-{key}"></span>{esc(short)}</div>{svg}'
                f'<div class="lbl n">{perf_percent(score.get("percent"))}</div>')
    return out + '</div>'

def perf_failures(scores):
    '''the benchmarks that failed in the newest results, per category'''
    parts = [f'{short} {scores[key]["failed"]}' for key, short, _, _ in perfdata.CATEGORIES
             if scores.get(key, {}).get('failed')]
    if not parts:
        return ''
    total = sum(scores[key]['failed'] for key in perfdata.CATEGORY_KEYS
                if key in scores)
    return (f'<div class="small mt-1"><span class="delta-bad">{total} failed</span>'
            f' <span class="text-body-secondary">({esc(", ".join(parts))})</span></div>')

def performance_card(history, machines):
    '''dashboard card with the performance benchmarks of the last TREND_RUNS
       nights; the detail is on performance.html'''
    out = '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
    out += '<h3 class="h6 card-title"><a href="performance.html">Performance</a></h3>'
    out += perf_chart(history)
    # the versions the references were taken for, of which there are two
    # in the nights shown for some weeks after a release: the strips change
    # from one to the next at their dashed line
    releases = ' &rarr; '.join(esc(release) for release in perf_releases(history))
    out += (f'<div class="text-body-secondary small mt-1">percent of reference'
            f'{" " + releases if releases else ""};<br>last {len(history)} nights with'
            f' new runs; strips &plusmn;{PERF_SCALE}%</div>')
    out += perf_failures(history[-1][2])
    # one line for the machines: which commit each last ran, with
    # the branch and the day as the tooltip
    parts = []
    for machine, meta in machines.items():
        ident = f'{meta.get("branch", "")} @ {meta.get("sha", "")[:10]}'
        parts.append(f'<span title="{esc(ident)}, {esc(meta["day"])}">'
                     f'{esc(machine)} {esc(meta.get("sha", "")[:10])}</span>')
    if parts:
        out += (f'<div class="text-body-secondary small mt-2">'
                f'{" &middot; ".join(parts)}</div>')
    return out + '</div></div></div>'

def perf_layout(entry):
    '''how a benchmark was run, e.g. "4x2", "1x8, 1 GPU", or with the nodes
       of the cluster machine, "2x64x1" (ranks per node)'''
    # KOKKOS is built for the GPU with its serial backend for the CPU, so it
    # runs one thread, on some of the cores that are set aside for the run
    threads = 1 if entry.get('package') == 'kokkos' else entry.get('threads', '?')
    text = f'{entry.get("ranks", "?")}x{threads}'
    nodes = entry.get('nodes')
    if nodes and isinstance(entry.get('ranks'), int):
        text = f'{nodes}x{entry["ranks"] // nodes}x{threads}'
    gpus = entry.get('gpus') or 0
    if gpus:
        text += f', {gpus} GPU' + ('s' if gpus > 1 else '')
    return text

def perf_examples(rows):
    '''a command line for every package (and API) of a category, for the
       benchmarks (name, entry) in "rows": one that uses both MPI and threads
       where there is one, and otherwise the kind that most of them are'''
    groups = {}
    for name, entry in rows:
        groups.setdefault((entry.get('package'), entry.get('api')), []).append(entry)
    out = ''
    for (_, api), entries in groups.items():
        kinds = [(perf_layout(entry), entry.get('flags')) for entry in entries]
        example, kind = max(zip(entries, kinds), key=lambda pair: (
            pair[0].get('ranks', 1) > 1 and pair[0].get('threads', 1) > 1,
            kinds.count(pair[1])))
        command = perfdata.command_line(example)
        if command:
            api = f' ({PERF_API[api]})' if api in PERF_API else ''
            out += (f'<tr><td>{esc(kind[0])}{api}</td>'
                    f'<td><code>{esc(command)}</code></td></tr>')
    if not out:
        return ''
    return ('<table class="perf-cmd small mb-2"><thead><tr><th>Layout</th>'
            f'<th>Example command line</th></tr></thead><tbody>{out}</tbody></table>')

def perf_rate(value):
    '''atom-steps per second, as millions'''
    return '&mdash;' if not value else f'{value / 1e6:.4g}'

def perf_efficiency(entries, name):
    '''table cell with the parallel efficiency of a benchmark on two nodes,
       with the run on one node it is measured against as the tooltip'''
    value = perfdata.efficiency(entries, name)
    if value is None:
        return '<td class="n">&mdash;</td>'
    entry = entries[name]
    kind = ('same system' if entry.get('natoms') == entries[entry['pair']].get('natoms')
            else 'same atoms per core')
    return (f'<td class="n" title="{kind} as {esc(entry["pair"])}">'
            f'{100 * value:.1f}%</td>')

def perf_entry_strip(values, width=125, height=16):
    '''the history of one benchmark, as a strip of the card: one bar per
       night, up for faster than its reference and down for slower, and a
       dashed line for the night of a release its reference was reset for
       (the release named by "reset"), on the columns of perf_chart()'''
    barw = width // TREND_RUNS
    first = TREND_RUNS - len(values)
    mid = height / 2
    svg = (f'<svg class="perf-strip" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" role="img" '
           f'aria-label="percent of the reference per night">')
    svg += f'<line x1="0" y1="{mid}" x2="{width}" y2="{mid}"/>'
    for i, (day, percent, fresh, key, reset) in enumerate(values):
        if percent is None:
            continue
        if reset:
            svg += perf_reset_mark((first + i) * barw, barw - 1, height,
                                   f'{day}: {percent:.2f}%, new reference for'
                                   f' LAMMPS {reset}')
            continue
        dev = percent - 100
        barh = max(min(abs(dev), PERF_ENTRY_SCALE) / PERF_ENTRY_SCALE * (mid - 0.5), 0.6)
        y = mid - barh if dev > 0 else mid
        faded = '' if fresh else ' old'
        svg += (f'<rect class="cat-{key}{faded}" x="{(first + i) * barw}" y="{y:.2f}" '
                f'width="{barw - 1}" height="{barh:.2f}">'
                f'<title>{esc(day)}: {percent:.2f}%</title></rect>')
    return svg + '</svg>'

def build_performance_page(datadir, outdir, history, refs):
    '''page with the performance benchmarks: the chart of the card at a size
       where it can be read, the machines and what they last ran, and every
       benchmark of every category with its latest result, its reference, and
       its own history'''
    newest = history[-1][1]
    body = ('<p>Performance benchmarks run nightly on four machines,'
            ' whenever the branch they test has changed. Every benchmark is'
            ' measured in atom-steps per second and compared with a reference: the'
            ' result of its first run, taken anew from the first run of every'
            ' feature release of LAMMPS, and in between whenever a lasting change'
            ' of the code, the compilers, or the machine is acknowledged with a new'
            ' one. Of the'
            ' copies the GPU machine runs side by side on its four GPUs, the best'
            ' one counts. A category is the geometric mean of the percentages of'
            ' its benchmarks, on whichever machines run them; a machine without a'
            ' new run in a night keeps its last results, drawn faded, and a night'
            ' without any new run is left out.</p>')
    body += perf_chart(history, stack=120, strip=24)
    releases = ', then '.join(esc(release) for release in perf_releases(history))
    versions = f' for LAMMPS {releases}' if releases else ''
    body += (f'<p class="text-body-secondary small mt-1">Percent of the references'
             f'{versions}, last {len(history)} nights with new runs (UTC days), oldest on'
             f' the left. The stacked bars are all categories together; the strips'
             f' below them show each category within &plusmn;{PERF_SCALE}% of its'
             f' references, up for faster, and those of the single benchmarks in the'
             f' tables within &plusmn;{PERF_ENTRY_SCALE}%. The night the references'
             f' were reset for a release, where every result is 100% by definition,'
             f' has a dashed line instead of a bar. Hover a bar for its numbers.</p>')

    # the latest run of every machine
    body += '<h2 class="h5 mt-4">Machines</h2>'
    body += ('<div class="table-responsive"><table class="table table-sm table-striped '
             'align-middle"><thead><tr><th>Machine</th><th>Latest run (UTC)</th>'
             '<th>Branch @ commit</th><th class="n">Benchmarks</th>'
             '<th class="n">Failed</th><th>Build</th><th>Hardware</th>'
             '</tr></thead><tbody>')
    for machine, (runid, _, _) in newest.items():
        run = perfdata.load_run(datadir, machine, runid)
        meta, props = run['metadata'], run['metadata'].get('properties', {})
        entries = run['entries']
        failed = sum(1 for entry in entries.values() if entry.get('status') != 'ok')
        when, _ = runid_parts(runid)
        build = [props.get(key, '') for key in ('compiler', 'mpi', 'cpu_compiler', 'cpu_mpi')]
        hardware = [props.get(key, '') for key in ('cpu', 'gpus', 'network')]
        body += (f'<tr><td title="{esc(perfdata.MACHINE_DETAILS.get(machine, ""))}">'
                 f'{esc(machine)}</td><td>{esc(when)}</td>'
                 f'<td>{esc(meta.get("branch", ""))} @ <code>{esc(meta.get("sha", "")[:10])}'
                 f'</code></td><td class="n">{len(entries)}</td>'
                 f'<td class="n">{failed}</td>'
                 f'<td class="small">{"<br>".join(esc(part) for part in build if part)}</td>'
                 f'<td class="small">{"<br>".join(esc(part) for part in hardware if part)}</td>'
                 '</tr>')
    body += '</tbody></table></div>'

    # every benchmark, with what each night's results made of it.  the ratios
    # of a run are worked out once, however many nights it stands for
    cache = {}
    def ratios_of(machine, runid):
        if (machine, runid) not in cache:
            cache[machine, runid] = {
                name: (entry, value, ratio) for name, entry, value, ratio
                in perfdata.ratios(datadir, refs, machine, runid)}
        return cache[machine, runid]

    rows = {}
    for machine, (runid, _, _) in newest.items():
        runs = perfdata.list_runs(datadir, machine)
        before = runs[runs.index(runid) - 1] if runs.index(runid) else None
        for name, (entry, value, ratio) in ratios_of(machine, runid).items():
            previous = ratios_of(machine, before).get(name) if before else None
            change = (value / previous[1]) if value and previous and previous[1] else None
            series = []
            key = entry.get('category')
            for day, current, scores in history:
                found = current.get(machine)
                got = ratios_of(machine, found[0]).get(name) if found else None
                reset = scores.get(key, {}).get('release') if found and found[2] else None
                series.append((day, 100 * got[2] if got and got[2] else None,
                               found[1] if found else False, key, reset))
            rows.setdefault(entry.get('category'), []).append(
                (machine, name, entry, value, ratio, change, series,
                 perfdata.reference(refs, machine, name, runid)))

    body += ('<p class="mt-4">In the tables below, the layout 4x2 means 4 MPI processes'
             ' with 2 threads each, and 2x64x1 means 2 nodes with 64 processes each and'
             ' 1 thread per process. The name of a benchmark starts with that of its'
             ' input. The example command lines are without the options that bind the'
             ' processes to cores and those that set the size of the system and the'
             ' number of steps; hover a layout for the command line of its benchmark.'
             ' Click the head of a column to sort by it, e.g. "% of ref." for the'
             ' slowest first, and "Benchmark" for the original order.</p>')

    def head(label, number=True):
        '''a column to sort by'''
        cls = ' class="n"' if number else ''
        return f'<th{cls}><button type="button">{label}</button></th>'

    for key, _, title, detail in perfdata.CATEGORIES:
        if key not in rows:
            continue
        score = history[-1][2].get(key, {})
        failed = (f' &middot; <span class="delta-bad">{score["failed"]} failed</span>'
                  if score.get('failed') else '')
        body += (f'<h2 class="h5 mt-4" id="{esc(key)}"><span class="sw cat-{key}"></span>'
                 f'{esc(title)} &middot; {perf_percent(score.get("percent"))}{failed}</h2>')
        # only the runs on two nodes have one on one node to compare with
        paired = any(row[2].get('pair') for row in rows[key])
        body += f'<p class="text-body-secondary small">{esc(detail)}.'
        if paired:
            body += (' The efficiency is the rate per node relative to that of the run'
                     ' on one node of the same night, with the same system or the same'
                     ' atoms per core: hover it for which.')
        body += '</p>'
        # the benchmarks of one input together, from its smallest system to its
        # largest.  what is worth a look, the failures and the slowest against
        # their references, comes first after a click (PERF_SORT_JS)
        ordered = sorted(rows[key], key=lambda row: (perfdata.deck(row[2]),
                                                     row[2].get('natoms', 0), row[1]))
        body += perf_examples([(row[1], row[2]) for row in ordered])
        body += ('<div class="table-responsive"><table class="table table-sm '
                 'table-hover align-middle perf-table grouped"><thead><tr>'
                 + head('Benchmark', False) + '<th>Machine</th><th>Layout</th>'
                 + head('Atoms') + head('Matom-step/s')
                 + (head('Efficiency') if paired else '') + head('Reference')
                 + head('% of ref.') + head('vs. previous') +
                 '<th>Last nights</th></tr></thead><tbody>')
        before = None
        for machine, name, entry, value, ratio, change, series, ref in ordered:
            percent = (f'{100 * ratio:.1f}%' if ratio
                       else status_chip('failed') if value is None else '&mdash;')
            moved = f'{100 * (change - 1):+.1f}%' if change else '&mdash;'
            scaling = ''
            if paired:
                run = perfdata.load_run(datadir, machine, newest[machine][0])
                scaling = perf_efficiency(run['entries'], name)
            first = ' class="first"' if perfdata.deck(entry) != before else ''
            before = perfdata.deck(entry)
            body += (f'<tr{first}><td><code>{esc(name)}</code></td><td>{esc(machine)}</td>'
                     f'<td title="{esc(perfdata.command_line(entry))}">'
                     f'{esc(perf_layout(entry))}</td>'
                     f'<td class="n">{entry.get("natoms", "&mdash;")}</td>'
                     f'<td class="n">{perf_rate(value)}</td>{scaling}'
                     f'<td class="n">{perf_rate(ref)}</td>'
                     f'<td class="n">{percent}</td><td class="n">{moved}</td>'
                     f'<td>{perf_entry_strip(series)}</td></tr>')
        body += '</tbody></table></div>'
    body += PERF_SORT_JS

    with open(os.path.join(outdir, 'performance.html'), 'w') as f:
        f.write(page('Performance benchmarks', body))

TRAFFIC_STALE_DAYS = 14
TRAFFIC_SITES = (('www', 'Homepage', 'www.lammps.org'),
                 ('docs', 'Manual', 'docs.lammps.org'),
                 ('download', 'Downloads', 'download.lammps.org'))
# the types of visitor (GROUPS in tools/fetch_traffic.py) from the bottom of a
# bar to its top: people first, since only the lowest part of all bars starts
# at the same height
TRAFFIC_GROUPS = (
    ('people', 'people', 'browsers that also loaded the style sheets of a page;'
     ' for the downloads, which have no such pages, all browsers'),
    ('search', 'search engines', 'Google, Bing, Baidu, ...'),
    ('ai', 'AI crawlers', 'the crawlers of AI companies'),
    ('other', 'other bots', 'all other programs that say what they are, and'
     ' searches for security holes'),
    ('tools', 'scripts, tools', 'curl, wget, Python, Spack, LAMMPS-GUI, ...'),
    ('unclear', 'unclear', 'programs that do not say what they are, mostly bots'
     ' that pretend to be a browser, and some returning visitors'),
)

def short_number(value, base='', digits=3):
    '''a number in the few digits a card has room for'''
    if value is None:
        return '&ndash;'
    for unit, factor in (('T', 1e12), ('G', 1e9), ('M', 1e6), ('k', 1e3)):
        if value >= factor:
            return f'{value / factor:.{digits}g} {unit}{base}'
    return f'{value}{" " + base if base else ""}'

def traffic_card(traffic, now=None, width=234, height=60):
    '''dashboard card with the traffic of the web server in the last complete
       week, per site, and below it one bar per week with the requests to all
       of these sites, stacked by type of visitor (tools/fetch_traffic.py).
       the names below the bars are their legend and have the share of
       each type in the last week'''
    now = now or datetime.datetime.now(datetime.timezone.utc)
    weeks = traffic['weeks']
    latest = weeks[-1]
    columns = traffic['columns']

    everybody = [key for key, _, _ in TRAFFIC_GROUPS]

    def number(site, *names):
        '''a sum over all types of visitor, None if one of them is unknown'''
        found = [values[columns.index(name)] for name in names
                 for values in latest['sites'].get(site, {}).values()]
        return None if None in found else sum(found)

    monday = datetime.date.fromisoformat(latest['week'])
    out = '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
    out += ('<table class="table table-sm table-borderless small mb-1 traffic"><thead><tr>'
            '<th class="h6 card-title">Web traffic</th>')
    for _, label, host in TRAFFIC_SITES:
        out += f'<th class="n"><a href="https://{host}/">{label}</a></th>'
    out += '</tr></thead><tbody>'
    rows = (
        ('visitors', 'different pairs of address and browser or program', '', 'visitors'),
        ('files', 'pages and other files, without images and style sheets', '', 'pages', 'files'),
        ('requests', 'all requests', '', 'requests'),
        ('data', 'data sent', 'B', 'bytes'),
    )
    for label, tip, unit, *names in rows:
        out += f'<tr><td title="{esc(tip)}">{esc(label)}</td>'
        out += ''.join(f'<td class="n">{short_number(number(site, *names), unit)}</td>'
                       for site, _, _ in TRAFFIC_SITES)
        out += '</tr>'
    out += '</tbody></table>'

    # requests per week and type of visitor, all sites together
    column = columns.index('requests')
    totals = [{key: sum(site.get(key, [0] * len(columns))[column]
                        for site in week['sites'].values())
               for key in everybody} for week in weeks]
    sums = [sum(total.values()) for total in totals]
    top = max(max(sums), 1)
    pitch = 26
    barw = width // pitch
    left = pitch - len(weeks)
    svg = (f'<svg class="traffic" width="100%" height="{height}" viewBox="0 0 {width} {height}" '
           f'preserveAspectRatio="none" role="img" aria-label="requests per week of the'
           f' last {len(weeks)} weeks by type of visitor">')
    for i, total in enumerate(totals):
        detail = ', '.join(f'{label} {total[key]:,}' for key, label, _ in TRAFFIC_GROUPS)
        svg += (f'<g><title>week of {esc(weeks[i]["week"])}: {sums[i]:,} requests'
                f' ({esc(detail)})</title>')
        y = height - 1
        for key in everybody:
            barh = total[key] / top * (height - 2)
            y -= barh
            svg += (f'<rect class="visit-{key}" x="{(left + i) * barw}" y="{y:.2f}" '
                    f'width="{barw - 2}" height="{barh:.2f}"/>')
        svg += '</g>'
    svg += (f'<line x1="0" y1="{height - 0.5}" x2="{width}" y2="{height - 0.5}"/></svg>')
    out += svg + '<div class="visitors">'
    for key, label, detail in TRAFFIC_GROUPS:
        share = 100 * totals[-1][key] / max(sums[-1], 1)
        out += (f'<span title="{esc(detail)}"><span class="sw visit-{key}"></span>'
                f'{esc(label)} {share:.0f}%</span>')
    out += '</div>'
    out += (f'<div class="text-body-secondary small mt-1">requests per week, last'
            f' {len(weeks)} weeks, by type of visitor</div>')
    stale = ''
    if (now.date() - monday).days - 7 > TRAFFIC_STALE_DAYS:
        stale = f'no new week of the traffic since that of {latest["week"]}'
    out += card_footer('', '', f'week of {latest["week"]}', stale)
    return out + '</div></div></div>'

def build_index(datadir, outdir, summary):
    body = '<hr class="my-4">'
    stale = stale_chain_parts(summary)
    overdue = overdue_state(summary)
    # what is out of date is said before anything else: a reader who takes a
    # verdict off this dashboard needs to know that it is old first
    body += overdue_banner(overdue)
    body += '<h2 class="h5 mt-2">Live build status (post-merge, develop branch)</h2>'
    body += ci_badges_github_html()
    body += ci_badges_buildbot_html()

    # regression suites as cards
    regression = [s for s in summary['suites'] if not s['suite'].startswith('unit-tests/')]
    if regression:
        body += '<hr class="my-4">'
        body += '<div class="row g-3">'
        for entry in regression:
            counts = entry['counts']
            body += '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
            body += (f'<h3 class="h6 card-title">'
                     f'<a href="{run_link(entry["suite"], entry["latest"])}">'
                     f'{esc(suite_title(entry["suite"]))}</a>'
                     f'{overdue_mark(overdue, entry["suite"])}</h3>')
            body += tiles_html(counts)
            body += history_bars(entry['history'])
            if entry.get('diff'):
                body += delta_html(entry['diff'])
            when, run_sha = runid_parts(entry['latest'])
            body += card_footer(entry.get('branch', ''),
                                entry.get('sha', '') or run_sha, f'{when} UTC',
                                overdue['suites'].get(entry['suite'], ''))
            body += '</div></div></div>'
        if summary.get('performance'):
            body += performance_card(summary['performance'],
                                     summary['performance_machines'])
        if summary.get('codesize'):
            body += code_size_card(summary['codesize'])
        if summary.get('nightly'):
            body += nightly_card(summary['nightly'], overdue)
    else:
        body += '<div class="row g-3">'

    external = summary.get('external', {})
    if 'traffic' in external:
        body += traffic_card(external['traffic'])
    # external report summaries (coverage, static analysis)
    body += '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
    body += ('<h3 class="h6 card-title"><a href="https://download.lammps.org/coverage/">'
             'Code coverage</a></h3>')
    if 'coverage' in external:
        cov = external['coverage']
        body += '<div class="d-flex flex-wrap gap-4 my-2">'
        for label in ('line_percent', 'function_percent', 'branch_percent'):
            if label in cov:
                body += (f'<div class="tile"><div class="num">{esc(cov[label])}%</div>'
                         f'<div class="lbl">{esc(label.split("_")[0])}</div></div>')
        body += '</div>' + card_footer(cov.get('branch', ''), cov.get('commit', ''),
                                       utc_stamp(cov.get('date', '')),
                                       STALE_NOTE if 'coverage' in stale else '')
    else:
        body += ('<div class="text-body-secondary small">summary not ingested yet;'
                 ' see download.lammps.org/coverage</div>')
    body += '</div></div></div>'
    body += '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
    body += ('<h3 class="h6 card-title"><a href="https://download.lammps.org/analysis/">'
             'Static analysis</a></h3>')
    if 'analysis' in external:
        ana = external['analysis']
        body += '<div class="d-flex flex-wrap gap-4 my-2">'
        for label, num in ana.get('counts', {}).items():
            body += (f'<div class="tile"><div class="num">{num}</div>'
                     f'<div class="lbl">{esc(label)}</div></div>')
        body += '</div>' + card_footer(ana.get('branch', ''), ana.get('commit', ''),
                                       utc_stamp(ana.get('date', '')),
                                       STALE_NOTE if 'analysis' in stale else '')
    else:
        body += ('<div class="text-body-secondary small">summary not ingested yet;'
                 ' see download.lammps.org/analysis</div>')
    body += '</div></div></div>'
    body += '<div class="col-md-6 col-xl-4"><div class="card h-100"><div class="card-body">'
    body += ('<h3 class="h6 card-title">'
             '<a href="https://scan.coverity.com/projects/lammps-lammps">'
             'Coverity Scan</a> '
             '<a href="https://scan.coverity.com/projects/lammps-lammps">'
             '<img alt="Coverity Scan Build Status" height="18" loading="lazy" '
             'src="https://scan.coverity.com/projects/33115/badge.svg"></a></h3>')
    if 'coverity' in external:
        body += coverity_body(external['coverity'])
    else:
        body += ('<div class="text-body-secondary small">summary not collected yet;'
                 ' see scan.coverity.com</div>')
    body += '</div></div></div>'
    # how the repository is doing, and the builds of the manual
    if 'activity' in external:
        body += activity_card(external['activity'], summary.get('team_page'))
    if 'docs' in external:
        body += docs_card(external['docs'])
    # what the buildbot did, and with what
    if summary.get('buildbot') or 'buildbot' in external:
        body += buildbot_card(summary.get('buildbot', []), external.get('buildbot'))
    body += '</div>'

    # unit test matrix as a table
    matrix = [s for s in summary['suites'] if s['suite'].startswith('unit-tests/')]
    if matrix:
        body += '<hr class="my-4">'
        body += '<h2 class="h5">Unit tests (per platform / configuration)</h2>'
        body += ('<div class="table-responsive"><table class="table table-striped '
                 'table-hover align-middle">'
                 '<thead><tr><th>Configuration</th><th>Status</th>'
                 '<th class="n">Tests</th><th class="n">Passed</th><th class="n">Failed</th>'
                 '<th class="n">Errors</th><th class="n">Skipped</th>'
                 '<th>Commit</th><th>Latest run (UTC)</th>'
                 '<th>Last all-OK (UTC)</th></tr></thead><tbody>')
        for entry in matrix:
            counts = entry['counts']
            status = status_chip('passed' if rundata.broken(counts) == 0 else 'failed')
            config = entry['suite'].split('/', 1)[1]
            sha = esc(entry.get('sha', '')[:10]) if entry.get('sha') else '&mdash;'
            # the commit hash embedded in the latest run id already has its
            # own column, so only the timestamp is shown here
            latest = esc(runid_parts(entry['latest'])[0])
            if entry.get('last_all_ok'):
                when, ok_sha = runid_parts(entry['last_all_ok'])
                all_ok = esc(f'{when} / {ok_sha}') if ok_sha else esc(when)
            else:
                all_ok = '&mdash;'
            # this run is a part of the analysis/coverage cron job: where it
            # fell behind the static analysis, its commit and timestamp turn
            # red (stale_chain_parts), and so do those of an overdue result
            if entry['suite'] in overdue['suites']:
                behind = (f' class="stale"'
                          f' title="{esc(overdue["suites"][entry["suite"]])}"')
            elif entry['suite'] == CHAIN_SUITE and 'unittest' in stale:
                behind = f' class="stale" title="{esc(STALE_NOTE)}"'
            else:
                behind = ''
            body += (f'<tr><td><a href="{run_link(entry["suite"], entry["latest"])}">'
                     f'{esc(config)}</a>{overdue_mark(overdue, entry["suite"])}</td>'
                     f'<td>{status}</td>'
                     f'<td class="n">{counts["tests"]}</td>'
                     f'<td class="n">{counts["passed"]}</td>'
                     f'<td class="n">{counts["failed"]}</td>'
                     f'<td class="n">{counts["error"]}</td>'
                     f'<td class="n">{counts["skipped"]}</td>'
                     f'<td{behind}>{sha}</td>'
                     f'<td{behind}>{latest}</td>'
                     f'<td>{all_ok}</td></tr>')
        body += '</tbody></table></div>'

    with open(os.path.join(outdir, 'index.html'), 'w') as f:
        f.write(page('Dashboard', body))

# ---------------------------------------------------------------- main

if __name__ == "__main__":
    parser = ArgumentParser(description="Generate the LAMMPS test status website")
    parser.add_argument("--datadir", default="data", help="Input data directory")
    parser.add_argument("--outdir", default="_site", help="Output directory")
    args = parser.parse_args()

    summary = {'generated': datetime.datetime.now().isoformat(timespec='seconds'),
               'suites': []}

    # latest run per configuration of the full regression suite, for the
    # comparison between them.  which commit that comparison covers has to be
    # known before the run pages are written: the run pages of that commit are
    # what links to it, the dashboard does not
    regression = {}
    for suite in rundata.list_suites(args.datadir):
        if suite.startswith('full-regression/'):
            runs = rundata.list_runs(args.datadir, suite)
            regression[suite.split('/', 1)[1]] = (
                runs[-1], rundata.load_run(args.datadir, suite, runs[-1]))
    compare_sha, compare_group = same_commit(regression)
    if len(compare_group) < 2:
        compare_sha = ''

    for suite in rundata.list_suites(args.datadir):
        runs = rundata.list_runs(args.datadir, suite)
        # the counts of every archived run, for the trend bars of a card
        history = []
        last_all_ok = None
        for runid in runs:
            run = rundata.load_run(args.datadir, suite, runid)
            counts = rundata.counts(run)
            history.append((runid, counts))
            if rundata.broken(counts) == 0:
                last_all_ok = runid
            build_run_page(args.datadir, args.outdir, suite, runs, runid,
                           compare_sha)
        latest = rundata.load_run(args.datadir, suite, runs[-1])
        entry = {
            'suite': suite,
            'latest': runs[-1],
            'counts': rundata.counts(latest),
            'sha': latest['metadata'].get('sha', ''),
            'branch': latest['metadata'].get('branch', ''),
            # collected from a test machine rather than from GitHub Actions,
            # and judged for being overdue (overdue_state)
            'published': 'source_url' in latest['metadata'],
            'label': rundata.config_label(suite, latest['metadata'].get('title', '')),
            'time_limits': rundata.time_limits(latest),
            'attention': sum(1 for entry in latest.get('tests', {}).values()
                             if entry.get('attention')),
            'history': history,
            'last_all_ok': last_all_ok,
        }
        if len(runs) > 1:
            previous = rundata.load_run(args.datadir, suite, runs[-2])
            earlier = (rundata.load_run(args.datadir, suite, older)
                       for older in reversed(runs[:-2]))
            entry['diff'] = rundata.compare_runs(previous, latest, earlier)
        summary['suites'].append(entry)

    # optional external report summaries
    summary['external'] = {}
    extdir = os.path.join(args.datadir, 'external')
    if os.path.isdir(extdir):
        for name in sorted(os.listdir(extdir)):
            if name.endswith('.json'):
                with open(os.path.join(extdir, name)) as f:
                    summary['external'][name[:-5]] = json.load(f)

    # copy the static assets (vendored Bootstrap, brand CSS, logo)
    staticdir = os.path.join(TOPDIR, 'static')
    if os.path.isdir(staticdir):
        shutil.copytree(staticdir, os.path.join(args.outdir, 'static'),
                        dirs_exist_ok=True)

    os.makedirs(os.path.join(args.outdir, 'api'), exist_ok=True)
    if compare_sha:
        summary['compare'] = build_compare_page(args.outdir, compare_sha,
                                                compare_group)
    spelling = {}
    if 'docs' in summary['external']:
        spelling = build_spelling_page(args.outdir, summary['external']['docs'])
    team = 0
    if 'team' in summary['external']:
        team = build_team_page(args.outdir, summary['external']['team'])
    # the dashboard only links the page when there is one to link
    summary['team_page'] = bool(team)
    # the performance benchmarks of the nights the cards cover; the history
    # of the dashboard and of the page is the same, so it is worked out once
    refs = perfdata.load_references(args.datadir)
    summary['performance'] = perfdata.nightly(args.datadir, refs, TREND_RUNS)
    summary['performance_machines'] = {}
    if summary['performance']:
        for machine, (runid, _, _) in summary['performance'][-1][1].items():
            meta = perfdata.load_run(args.datadir, machine, runid)['metadata']
            summary['performance_machines'][machine] = {
                'runid': runid, 'branch': meta.get('branch', ''),
                'sha': meta.get('sha', ''), 'day': str(perfdata.night_of(runid))}
        build_performance_page(args.datadir, args.outdir, summary['performance'], refs)
    summary['nightly'] = nightlydata.load_builds(args.datadir, TREND_RUNS)
    summary['codesize'] = codesizedata.load_weeks(args.datadir, CODE_WEEKS + 1)
    summary['buildbot'] = buildbotdata.load_days(args.datadir)
    build_trends_page(args.outdir, summary)
    build_index(args.datadir, args.outdir, summary)
    # machine readable snapshot (also used for gating nightly runs upstream)
    # the trend bars of the dashboard read every archived run; the snapshot
    # reports the latest one, and keeps the history out of it
    api = {'generated': summary['generated'],
           'suites': [{k: v for k, v in s.items() if k != 'history'}
                      for s in summary['suites']]}
    if summary.get('compare'):
        api['compare'] = summary['compare']
    api['overdue'] = overdue_state(summary)['suites']
    # the newest night of the performance benchmarks: per category the
    # percentage of its references, and what each machine last ran
    if summary['performance']:
        day, _, scores = summary['performance'][-1]
        api['performance'] = {
            'night': str(day),
            'categories': {key: {k: v for k, v in score.items() if k != 'machines'}
                           for key, score in scores.items()},
            'machines': summary['performance_machines']}
    # the newest of the nightly package builds, as it was published
    if summary['nightly']:
        api['nightly'] = summary['nightly'][-1]
    for entry in api['suites']:
        if 'diff' in entry:
            entry['diff'] = {k: len(v) for k, v in entry['diff'].items()}
    with open(os.path.join(args.outdir, 'api', 'summary.json'), 'w') as f:
        json.dump(api, f, indent=2)
        f.write('\n')

    nsuites = len(summary['suites'])
    print(f"Generated site for {nsuites} suite(s) in {args.outdir}/")
    if summary['performance']:
        print("Performance: " + ', '.join(sorted(summary['performance_machines'])))
    if summary['nightly']:
        print(f"Nightly package builds: {len(summary['nightly'])}")
    if summary['codesize']:
        print(f"Weeks of code size: {len(summary['codesize'])}")
    if spelling:
        print("Spellchecker: " + ', '.join(f"{branch} {count} word(s)"
                                           for branch, count in spelling.items()))
    if team:
        months = summary['external']['team'].get('months', [])
        print(f"Core developer activity: {team} member(s), {len(months)} months")
