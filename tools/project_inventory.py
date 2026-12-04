"""Generate the Phase 0 application inventory from the npm lock and installed wheels."""

import json
import re
from importlib import metadata
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]


def inventory():
    lock = json.loads((ROOT / 'frontend/package-lock.json').read_text(encoding='utf-8'))
    for path, row in lock['packages'].items():
        if path:
            yield 'npm', path.rsplit('node_modules/', 1)[1], row['version'], row.get('license')
    for name, version in re.findall(r'^([\w.-]+)==([\w.+-]+)',
                                    (ROOT / 'backend/requirements.txt').read_text(), re.M):
        dist = metadata.distribution(name)
        if dist.version != version:
            raise ValueError(f'{name}: install the locked environment first')
        yield 'pypi', name, version, dist.metadata.get('License-Expression') or dist.metadata.get('License')


def main():
    components = []
    for ecosystem, name, version, license_id in sorted(set(inventory())):
        purl = f'pkg:{ecosystem}/{quote(name, safe="/")}@{version}'
        component = {'type': 'library', 'name': name, 'version': version, 'purl': purl, 'bom-ref': purl}
        if license_id:
            component['licenses'] = [{'expression': license_id}]
        components.append(component)
    bom = {'bomFormat': 'CycloneDX', 'specVersion': '1.5', 'version': 1, 'components': components}
    (ROOT / 'docs/phase0.cdx.json').write_text(json.dumps(bom, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
