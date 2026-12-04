"""Offline lockfile comparison against a local github/advisory-database Git snapshot.

Run under the backend test environment. Pass the repo and npm's semver module path.
No package names, project metadata, or lockfiles are sent to a network service.
"""
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

root = Path(__file__).resolve().parents[1]
repo, semver = sys.argv[1:]
locked = {}
for name, version in re.findall(r'^([\w.-]+)==([^\s;]+)', (root / 'backend/requirements-test.txt').read_text(), re.M):
    locked['PyPI', canonicalize_name(name)] = version
for path, item in json.loads((root / 'frontend/package-lock.json').read_text())['packages'].items():
    if path:
        locked['npm', path.rsplit('node_modules/', 1)[1]] = item['version']

def python_match(version, events):
    inside = False
    for event in events:
        key, val = next(iter(event.items()))
        if key == 'introduced' and (val == '0' or Version(version) >= Version(val)):
            inside = True
        elif key in {'fixed', 'limit'} and Version(version) >= Version(val):
            inside = False
        elif key == 'last_affected' and Version(version) > Version(val):
            inside = False
    return inside


todo, findings, unresolved = [], set(), set()
commit = subprocess.check_output(['git', '-C', repo, 'rev-parse', 'HEAD'], text=True).strip()
proc = subprocess.Popen(['git', '-C', repo, 'archive', commit, 'advisories/github-reviewed'], stdout=subprocess.PIPE)
with tarfile.open(fileobj=proc.stdout, mode='r|') as archive:
    for entry in archive:
        if not entry.name.endswith('.json'):
            continue
        advisory = json.load(archive.extractfile(entry))
        if advisory.get('withdrawn'):
            continue
        for item in advisory.get('affected', []):
            pkg = item['package']; eco, name = pkg['ecosystem'], pkg['name']
            version = locked.get((eco, canonicalize_name(name) if eco == 'PyPI' else name))
            if not version:
                continue
            label = f'{eco}:{name}@{version} {advisory["id"]}'
            if version in item.get('versions', []):
                findings.add(label)
            for r in item.get('ranges', []):
                if r['type'] not in ('ECOSYSTEM', 'SEMVER'):
                    unresolved.add(label)
                elif eco == 'npm':
                    todo.append([version, r['events'], label])
                else:
                    try:
                        if python_match(version, r['events']):
                            findings.add(label)
                    except InvalidVersion:
                        unresolved.add(label)
if proc.wait():
    sys.exit('Incomplete advisory archive')
js = '''const s=require(process.argv[1]);const result=[];for(const [v,events,label] of JSON.parse(require("fs").readFileSync(0,"utf8"))){let hit=false;for(const e of events){if(e.introduced&&(e.introduced==="0"||s.gte(v,e.introduced)))hit=true;if(e.fixed&&s.gte(v,e.fixed)||e.last_affected&&s.gt(v,e.last_affected)||e.limit&&s.gte(v,e.limit))hit=false;}if(hit)result.push(label);}console.log(JSON.stringify(result));'''
findings.update(json.loads(subprocess.check_output(['node', '-e', js, semver], input=json.dumps(todo), text=True)))
print(json.dumps(dict(commit=commit, packages=len(locked), findings=sorted(findings), unresolved=sorted(unresolved)), indent=2))
sys.exit(bool(findings or unresolved))
