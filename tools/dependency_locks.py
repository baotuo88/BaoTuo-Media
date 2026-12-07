"""Read all Python release/test/build pins for advisory matching, offline."""
import re

from packaging.utils import canonicalize_name


LOCKS = ('requirements.txt', 'requirements-test.txt', 'requirements-build.txt')


def python_pins(root):
    pins = {}
    for filename in LOCKS:
        text = (root / 'backend' / filename).read_text(encoding='utf-8')
        for name, version in re.findall(r'^([\w.-]+)==([^\s;]+)', text, re.M):
            key = canonicalize_name(name)
            if key in pins and pins[key] != version:
                raise ValueError(f'Conflicting Python pins for {key} in {filename}')
            pins[key] = version
    return pins
