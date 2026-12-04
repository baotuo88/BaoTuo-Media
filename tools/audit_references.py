"""Scan pinned Git trees, not installed/executed candidate code. Requires PyYAML 6."""

import argparse
import concurrent.futures
import functools
import json
import re
import subprocess
from pathlib import Path, PurePosixPath
from urllib.parse import quote
from urllib.request import urlopen

import yaml


# Samples from each lock, including leaf dependencies. --all expands registry checks.
REFERENCES = {
    'mguozhen/multi-platform-publisher': ('2b2b676764fa19732dfd599c8714740297ba0747', ()),
    'gitcoffee-os/postbot': ('e14c576c43fb456e8bbc421a6fc63c70fa06b07b', ('vue', 'entities', '@gitcoffee-os/api')),
    'gitroomhq/postiz-app': ('12e34e52bc0dde0bbdcc0f352c06ed6bee49f137', ('react', 'scheduler', '@ai-sdk/openai')),
    'doocs/md': ('dcd3b0b12269c3c3a2657193940dc4e2893f1326', ('vue', 'crelt', 'pnpm')),
    'caol64/wenyan': ('13e4f915890015496fb5f353668c37f6aef1bf1f', ('@wenyan-md/core', '@codemirror/view', 'crelt')),
    'koffuxu/md-publisher': ('d1849c09e1647bcae080fb67c5b1ac67409775de', ()),
}


@functools.cache
def registry(item):
    ecosystem, name, version = item
    url = (f'https://registry.npmjs.org/{quote(name, safe="")}/{version}' if ecosystem == 'npm'
           else f'https://pypi.org/pypi/{name}/{version}/json')
    try:
        with urlopen(url, timeout=15) as response:
            data = json.load(response)
        if ecosystem == 'npm':
            license_id = data.get('license')
        else:
            info = data['info']
            license_id = info.get('license_expression') or [
                x for x in info.get('classifiers', []) if x.startswith('License ::')
            ] or info.get('license')
        return {'url': url, 'declared_license': license_id or 'NOASSERTION'}
    except (OSError, ValueError, KeyError) as err:
        return {'url': url, 'declared_license': 'NOASSERTION', 'error': str(err)}


def scan(root, repo, sha, selection, complete):
    def git(*args):
        return subprocess.check_output(['git', '-C', str(root / repo), *args]).decode('utf-8')

    paths = git('ls-tree', '-r', '--name-only', sha).splitlines()
    def read(path):
        return git('show', f'{sha}:{path}')

    notices = [p for p in paths if re.fullmatch(r'(licen[sc]e|notice|copying)([.-].*)?',
                                                PurePosixPath(p).name, re.I)]
    manifests = [p for p in paths if PurePosixPath(p).name in ('package.json', 'requirements.txt')]
    report = {'commit': sha, 'license_notice_files': notices, 'manifests': manifests}
    items = set()
    if 'pnpm-lock.yaml' in paths:
        packages = set()
        for doc in yaml.load_all(read('pnpm-lock.yaml'), Loader=getattr(yaml, 'CSafeLoader', yaml.SafeLoader)):
            packages.update(doc.get('packages', {}))
        chosen = set()
        for key in packages:
            name, _, version = key.rpartition('@')
            if (complete or name in selection) and re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][\w.-]+)?', version):
                chosen.add(key)
                items.add(('npm', name, version))
        report['lock_entries'] = len(packages)
        report['entries_without_registry_lookup'] = len(packages - chosen)
    else:
        requirements = sorted({line.strip() for path in manifests if path.endswith('.txt')
                               for line in read(path).splitlines() if line.strip() and not line.startswith('#')})
        report['unlocked_requirements'] = requirements
        for line in requirements:
            lower = re.match(r'([\w.-]+)>=(\d+(?:\.\d+)+)', line)
            if lower:
                items.add(('pypi', *lower.groups()))  # Lower-bound sample, NOT a resolved environment.
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        report['registry_evidence'] = list(pool.map(registry, sorted(items)))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('clones', type=Path, help='directory containing owner/repo bare or working clones')
    parser.add_argument('output', type=Path)
    parser.add_argument('--all', action='store_true', help='look up all registry semver entries, not just samples')
    args = parser.parse_args()
    results = {r: scan(args.clones, r, s, names, args.all) for r, (s, names) in REFERENCES.items()}
    args.output.write_text(json.dumps(results, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
