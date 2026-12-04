"""Read effective Compose JSON on stdin. Never print interpolated secrets."""
import json
import re
import stat
import sys
from pathlib import Path


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def main():
    services = json.load(sys.stdin)['services']
    env = services['maintenance']['environment']
    keys = [env.get(k, '') for k in ('APP_SECRET_KEY', 'BT_BACKUP_KEY')]
    passwords = [services[s]['environment']['POSTGRES_PASSWORD'] for s in ('db', 'drill-db')]
    require(all(re.fullmatch(r'[0-9a-fA-F]{64}', k) for k in keys), 'Expected two independently generated 32-byte hex keys')
    require(all(re.fullmatch(r'[A-Za-z0-9_-]{24,}', p) and 'REPLACE' not in p for p in passwords), 'Set separate strong URL-safe database passwords')
    require(len({s.lower() for s in [*keys, *passwords]}) == 4, 'Do not reuse secrets')
    require(not services['app']['environment'].get('AI_ALLOWED_BASE_URLS'), 'Expected Mock-only configuration (empty provider allowlist)')
    vault = Path(next(v['source'] for v in services['maintenance']['volumes'] if v['target'] == '/data/backups'))
    require(vault.is_absolute() and vault.resolve() == vault and vault != Path('/'), 'Unsafe backup root')
    for path, mode, kind in ((vault, 0o700, stat.S_ISDIR), (vault/'audit.jsonl', 0o600, stat.S_ISREG)):
        try:
            s = path.lstat()
        except OSError:
            raise SystemExit('Cannot inspect private backup directory or audit file; check permissions') from None
        require(kind(s.st_mode) and stat.S_IMODE(s.st_mode) == mode and (s.st_uid, s.st_gid) == (10001, 10001), 'Backup directory/file owner or mode mismatch')
        require(kind == stat.S_ISDIR or s.st_nlink == 1, 'Linked audit file refused')
    print('Mock configuration and private backup mounts OK')


if __name__ == '__main__':
    main()
