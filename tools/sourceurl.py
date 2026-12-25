'''
Where the collectors read published data from.

The collectors name everything by its public address, e.g.
https://ci.lammps.org/api/v2 or https://download.lammps.org/analysis/, and
that is also what they record in the archived runs and print in warnings.  On
the machine that serves these addresses the same data can be read without the
way through the web server.  The environment variable DASHBOARD_DATA_URLS says
where: pairs of <public prefix>=<prefix to read from instead>, separated by white
space, e.g.

    DASHBOARD_DATA_URLS="https://ci.lammps.org/api/=http://127.0.0.1:8010/api/
                         https://download.lammps.org/=file:///home/build/download/"

The longest prefix that matches an address is replaced; all other addresses,
and all of them without the variable, are read as they are.  End both prefixes
with a slash.  A file:// address has the Last-Modified time of its file, as over
http; one that does not exist is an error like any other, which the collectors
report and skip.
'''

import os

VARIABLE = 'DASHBOARD_DATA_URLS'

def prefixes():
    '''the pairs of DASHBOARD_DATA_URLS as a dict'''
    pairs = {}
    for pair in os.environ.get(VARIABLE, '').split():
        public, _, local = pair.partition('=')
        if not (public.endswith('/') and local.endswith('/')):
            raise SystemExit(f"{VARIABLE}: expected <public prefix>/=<prefix>/, not {pair}")
        pairs[public] = local
    return pairs

def read_from(url):
    '''the address to read a public address from'''
    pairs = prefixes()
    for public in sorted(pairs, key=len, reverse=True):
        if url.startswith(public):
            return pairs[public] + url[len(public):]
    return url
