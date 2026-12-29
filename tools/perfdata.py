#!/usr/bin/env python3
'''
Shared helpers for the archived performance benchmark results: the data
layout written by tools/fetch_performance.py and tools/perf_reference.py,
and the way the website reads it.  The counterpart of tools/rundata.py for
the test runs.

The layout is:

    data/performance/<machine>/<runid>/run.json
    data/performance/references.json

<machine> is the prefix the benchmark machine publishes its files under on
download.lammps.org/performance/ ("gpu", "cpu", "intel", "cluster"; MACHINES), and
<runid> is "<ISO timestamp>_<short sha>" as for the test runs, so that it
sorts chronologically.  A run.json holds a "metadata" object (title,
generated, branch, version, sha, source_url, and the description of the
machine and the build as "properties") and an "entries" object keyed by the
name of the benchmark:

    {"category": <CATEGORIES key>, "input": <deck>, "size": ..., "precision":
     ..., "package": ..., "api": ..., "flags": ..., "ranks": <MPI ranks>,
     "threads": <threads per rank>, "gpus": <GPUs>, "natoms": <atoms>,
     "steps": <MD steps>, "samples": [<atom-steps/s of each copy>, ...],
     "status": "ok" | "failed", "other_cpu": <cores used by other processes>}

The GPU machine runs every benchmark once per GPU at the same time, so its
entries carry several samples; the CPU machines run each once.  The entries of
the cluster machine also have "nodes", the nodes of the run, and those on two
nodes "pair", the name of the run on one node they are compared with
(efficiency()).

references.json records, per machine and benchmark, what a result is
measured against, as a list of the references it had over time:

    {"<machine>": {"<name>": [{"run": <runid>, "value": <atom-steps/s>,
                               "note": <why it was set>}, ...]}}

A reference holds from the run it names on, until the next one in the list:
a code change that makes a benchmark permanently faster or slower is
acknowledged by a new reference, without rewriting how the runs before it
compared to the one they were measured against.  The references are taken
anew with every feature release of LAMMPS: the runs of a machine fall into
release cycles (cycles()), and a benchmark is given a reference
automatically from its first successful run in each of them
(tools/fetch_performance.py).  Within a cycle, further ones are set by hand
(tools/perf_reference.py).
'''

import datetime
import functools
import json
import math
import os
import re

PERFDIR = 'performance'
REFERENCES = 'references.json'

# the machines, by the prefix of the files they publish, in the order the
# website lists them.  the prefixes are names of roles rather than of hosts:
# the machine behind one can change
MACHINES = ('gpu', 'cpu', 'intel', 'cluster')
MACHINE_DETAILS = {
    'gpu': 'the machine with NVIDIA V100 GPUs: the GPU and KOKKOS packages'
           ' through CUDA, and the GPU package through OpenCL',
    'cpu': 'one AMD EPYC 9474F: benchmarks of the plain, OPENMP, OPT, and'
           ' KOKKOS/OpenMP styles, eight at a time on six cores each, with GCC'
           ' and MPICH',
    'intel': 'two Intel Xeon Silver 4214: the INTEL package with the Intel oneAPI'
             ' compilers, two benchmarks at a time on the twelve cores of one'
             ' socket each',
    'cluster': 'two machines with two AMD EPYC 7543 each, connected by'
               ' InfiniBand: the plain, OPENMP, and KOKKOS/OpenMP styles on'
               ' every core of one node and of both, with GCC and Open MPI',
}

# the categories a benchmark is reported in, as (key, short label, title,
# description), in the order the website stacks and lists them.  the key is
# the "category" field of the published results.  a category is measured on
# whichever machines run benchmarks of it, so the CPU/MPI and KOKKOS/OpenMP
# numbers merge the CPU machine and the runs of the cluster machine on one
# node; its runs on two nodes are a category of their own
CATEGORIES = (
    ('gpu', 'GPU', 'GPU package',
     'GPU package through CUDA and OpenCL, in all precisions'),
    ('kokkos-cuda', 'KK/CUDA', 'KOKKOS/CUDA',
     'KOKKOS package on its CUDA backend, one GPU per run'),
    ('kokkos-omp', 'KK/OpenMP', 'KOKKOS/OpenMP',
     'KOKKOS package on its OpenMP backend'),
    ('cpu-mpi', 'CPU/MPI', 'CPU/MPI',
     'plain, OPENMP, and OPT styles with MPI and OpenMP threads, from one core'
     ' to a full node'),
    ('cpu-only', 'CPU only', 'CPU only',
     'the benchmark decks of styles only the CPU machines run, any package'),
    ('intel', 'INTEL', 'INTEL package',
     'INTEL package with the Intel oneAPI compilers, mixed and double precision'),
    ('two-node', '2 nodes', 'Two nodes',
     'plain, OPENMP, and KOKKOS/OpenMP styles on every core of two nodes, over'
     ' InfiniBand'),
)
CATEGORY_KEYS = tuple(key for key, _, _, _ in CATEGORIES)

# the "version" of a run is what "git describe" printed for the commit it
# ran: the tag of a feature release, "patch_13Nov2026", for the release
# itself, and with the distance and the commit appended,
# "patch_13Nov2026-12-g0123456789", for one after it
RELEASE = re.compile(r'patch_(\d{1,2}[A-Z][a-z]{2}\d{4})(?:-\d+-g[0-9a-f]+)?')

def perfdir(datadir):
    return os.path.join(datadir, PERFDIR)

def list_machines(datadir):
    '''the machines with at least one archived run, in the order of MACHINES
       (any other one after them, alphabetically)'''
    base = perfdir(datadir)
    if not os.path.isdir(base):
        return []
    found = [name for name in os.listdir(base)
             if os.path.isdir(os.path.join(base, name)) and list_runs(datadir, name)]
    return sorted(found, key=lambda name: (MACHINES.index(name)
                                           if name in MACHINES else len(MACHINES), name))

def list_runs(datadir, machine):
    '''the run ids of a machine, oldest first'''
    path = os.path.join(perfdir(datadir), machine)
    if not os.path.isdir(path):
        return []
    return sorted(entry for entry in os.listdir(path)
                  if os.path.isfile(os.path.join(path, entry, 'run.json')))

@functools.lru_cache(maxsize=64)
def load_run(datadir, machine, runid):
    with open(os.path.join(perfdir(datadir), machine, runid, 'run.json')) as f:
        return json.load(f)

def load_references(datadir):
    path = os.path.join(perfdir(datadir), REFERENCES)
    if not os.path.isfile(path):
        return {}
    with open(path) as f:
        return json.load(f)

def save_references(datadir, refs):
    path = os.path.join(perfdir(datadir), REFERENCES)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(refs, f, indent=2, sort_keys=True)
        f.write('\n')

def entry_value(entry):
    '''the atom-steps/s a benchmark is judged by, or None for one that failed.

       of several samples, the best: the copies on the four GPUs run side by
       side, and what sets one of them apart is what disturbed it - over the
       clean nights of the calibration runs the best copy moved by 0.7% at
       most from night to night, the median by up to 2.2%'''
    if entry.get('status') != 'ok':
        return None
    samples = [value for value in entry.get('samples', []) if value]
    return max(samples) if samples else None

def deck(entry):
    '''the name of the input deck of a benchmark, without "in." and the folder
       it is in: the same for all sizes, precisions, packages, and layouts'''
    return entry.get('input', '').rpartition('/')[2]

def command_line(entry):
    '''the command line of LAMMPS for a benchmark, with the options that
       run.py of the benchmarks (master/benchmarks/ in lammps/devops) sets for
       its package and layout.  left out are those that bind the processes to
       cores, name the log file, and set the size of the system and the number
       of steps (-var).  empty for a package that is not in the table below'''
    ranks, threads = entry.get('ranks'), entry.get('threads')
    gpus, flags = entry.get('gpus', 0), entry.get('flags', '')
    package_kokkos = f' -pk kokkos {flags}' if flags else ''
    package_intel = f'-sf intel -pk intel 0 mode {entry.get("precision")} omp {threads}'
    options = {
        'none': '',
        'opt': '-sf opt',
        'omp': f'-sf omp -pk omp {threads} {flags}',
        'kokkos-omp': f'-k on t {threads} -sf kk{package_kokkos}',
        'kokkos': f'-k on g {gpus} -sf kk{package_kokkos}',
        'gpu': f'-sf gpu -pk gpu {gpus} omp {threads} {flags}',
        'intel': package_intel,
        'intel-lrt': f'{package_intel} lrt yes',
    }.get(entry.get('package'))
    if options is None or not ranks or not threads:
        return ''
    nodes, mpirun = entry.get('nodes', 1), ''
    if nodes > 1:
        each = ranks // nodes
        hosts = ','.join(f'node{i + 1}:{each * threads}' for i in range(nodes))
        mpirun = (f'mpirun --host {hosts} -np {ranks} --map-by'
                  f' ppr:{each}:node:PE={threads}')
    elif ranks > 1:
        mpirun = f'mpirun -np {ranks}'
    return ' '.join(f'{mpirun} lmp {options} -in in.{deck(entry)}'.split())

def efficiency(entries, name):
    '''the parallel efficiency of a benchmark on several nodes: its
       atom-steps/s per node over those of its "pair" in the same run, the
       benchmark on one node with the same system (strong scaling) or the
       same atoms per core (weak scaling).  None without a pair, or when one
       of the two failed'''
    entry = entries[name]
    pair = entries.get(entry.get('pair') or '', {})
    value, single = entry_value(entry), entry_value(pair)
    if not value or not single or not entry.get('nodes') or not pair.get('nodes'):
        return None
    return (value / entry['nodes']) / (single / pair['nodes'])

def reference(refs, machine, name, runid):
    '''the reference value a benchmark of this run is measured against: the
       last one set at or before this run, or None'''
    found = None
    for ref in refs.get(machine, {}).get(name, []):
        if ref['run'] <= runid:
            found = ref
    return found['value'] if found else None

def release_of(version):
    '''the feature release a "git describe" string names, e.g. "13Nov2026",
       or None'''
    found = RELEASE.fullmatch(version or '')
    return found.group(1) if found else None

def release_date(release):
    '''the day of a release as release_of() names it, for comparing them;
       None is older than any release'''
    if not release:
        return datetime.date.min
    return datetime.datetime.strptime(release, '%d%b%Y').date()

def cycles(datadir, machine):
    '''the release cycles of the runs of a machine, as a list of (runid,
       release, start) from the oldest run to the newest.

       a new cycle starts with the first run whose version names a newer
       feature release than any run before it: the release itself, unless
       the machine did not get to run it.  "start" marks those runs, where
       the references are taken anew, which makes every result of the run
       100% by definition.  the first cycle starts with the first run of the
       archive, whose references are the first ones, and is not marked.  a
       run whose version names no feature release, or an older one (a
       branch that has not merged the release yet), stays in the cycle it
       falls in'''
    out = []
    current = None
    for runid in list_runs(datadir, machine):
        release = release_of(load_run(datadir, machine, runid)['metadata'].get('version'))
        start = False
        if release and release_date(release) > release_date(current):
            start = current is not None
            current = release
        out.append((runid, current, start))
    return out

def night_of(runid):
    '''the UTC day a run belongs to.  the machines run in the night between
       04:00 and 10:00 UTC, one after the other, so the runs of one night
       share their day'''
    try:
        return datetime.datetime.strptime(runid.split('_')[0],
                                          '%Y-%m-%dT%H-%M-%SZ').date()
    except ValueError:
        return None

def geometric_mean(values):
    return math.exp(sum(math.log(value) for value in values) / len(values))

def ratios(datadir, refs, machine, runid):
    '''every benchmark of a run as (name, entry, value, ratio to its
       reference); value and ratio are None where the run failed or has no
       reference to be measured against yet'''
    out = []
    for name, entry in sorted(load_run(datadir, machine, runid)['entries'].items()):
        value = entry_value(entry)
        ref = reference(refs, machine, name, runid)
        ratio = value / ref if value and ref else None
        out.append((name, entry, value, ratio))
    return out

def nightly(datadir, refs, nights):
    '''the performance of every category over the last "nights" nights in
       which any machine ran, as a list of (day, {machine: (runid, fresh,
       reset)}, {category: score}) from the oldest night to the newest.

       a machine runs only when the branch it tests has changed, so on a
       night without a run of its own the results of its last run stand: the
       code did not change.  a category therefore always merges the newest
       results of every machine that runs benchmarks of it, and "fresh"
       tells a run of that very night from one carried over.  "reset" tells
       a night in which the machine started a new release cycle (cycles()).
       a night in which no machine ran would only repeat the one before, and
       is left out.  a score is

           {"percent": <geometric mean of the ratios to the references>,
            "entries": <benchmarks measured>, "failed": <benchmarks that
            failed>, "fresh": <any of those runs is of that night>,
            "reset": <any of those machines started a release cycle that
            night>, "release": <the newest release cycle of those runs>,
            "machines": {machine: runid}}

       the geometric mean, since the numbers are ratios: a benchmark that
       runs twice as fast and one that runs half as fast cancel out'''
    runs = {machine: [(night_of(runid), runid) for runid in list_runs(datadir, machine)]
            for machine in list_machines(datadir)}
    cycle = {machine: {runid: (release, start) for runid, release, start
                       in cycles(datadir, machine)} for machine in runs}
    days = sorted({day for listed in runs.values() for day, _ in listed if day})
    out = []
    for day in days[-nights:]:
        current = {}
        for machine, listed in runs.items():
            older = [(when, runid) for when, runid in listed if when and when <= day]
            if older:
                reset = any(cycle[machine][runid][1] for when, runid in older if when == day)
                current[machine] = (older[-1][1], older[-1][0] == day, reset)
        scores = {}
        for machine, (runid, fresh, reset) in current.items():
            release = cycle[machine][runid][0]
            for _, entry, value, ratio in ratios(datadir, refs, machine, runid):
                score = scores.setdefault(entry.get('category', ''), {
                    'ratios': [], 'failed': 0, 'fresh': False, 'reset': False,
                    'release': None, 'machines': {}})
                score['machines'][machine] = runid
                score['fresh'] = score['fresh'] or fresh
                score['reset'] = score['reset'] or reset
                score['release'] = max(score['release'], release, key=release_date)
                if value is None:
                    score['failed'] += 1
                elif ratio is not None:
                    score['ratios'].append(ratio)
        for score in scores.values():
            found = score.pop('ratios')
            score['entries'] = len(found)
            score['percent'] = 100 * geometric_mean(found) if found else None
        out.append((day, current, scores))
    return out
